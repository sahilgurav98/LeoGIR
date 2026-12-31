"""One background worker per active workout. No Streamlit calls in the worker."""
import base64
import math
import sys
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo
from fractions import Fraction
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import av
import cv2
import numpy as np

from movement import CounterState, VISIBILITY, MAX_GAP, angle, statistics

MODEL = Path(__file__).parent / "static" / "pose.task"
model_lock = threading.Lock()
COUNTDOWN = 3
DISCONNECT_TIMEOUT = 60
ECO_FPS = 10
ECO_SIZE = 480
JOINTS = {11: "shoulder", 13: "elbow", 15: "wrist", 23: "hip", 25: "knee", 27: "ankle"}
BODY_LINKS = [(11, 12), (23, 24), (11, 23), (12, 24)]
for offset in (0, 1):
    for a, b in [(11, 13), (13, 15), (15, 19), (15, 17), (23, 25),
                 (25, 27), (27, 29), (29, 31), (27, 31)]:
        BODY_LINKS.append((a + offset, b + offset))


@lru_cache(maxsize=1)
def load_model():
    if not MODEL.is_file():
        raise RuntimeError("Missing static/pose.task. Include the model in your deployment.")
    # MediaPipe optionally imports TensorFlow just for documentation decorators.
    # Skip that helper during startup and restore the import table immediately.
    docs = "tensorflow.tools.docs"
    skip_docs = docs not in sys.modules
    if skip_docs:
        sys.modules[docs] = None
    try:
        import mediapipe as mp
    finally:
        if skip_docs:
            sys.modules.pop(docs, None)
    return mp, mp.tasks.vision.PoseLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_buffer=MODEL.read_bytes()),
        running_mode=mp.tasks.vision.RunningMode.VIDEO)


def landmarks(frame, detector, timestamp_ms):
    mp, _ = load_model()
    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    result = detector.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb),
                                       timestamp_ms)
    if not result.pose_landmarks:
        return {}
    height, width = frame.shape[:2]
    return {i: (round(p.x*width), round(p.y*height))
            for i, p in enumerate(result.pose_landmarks[0])
            if p.visibility >= VISIBILITY and 0 <= p.x < 1 and 0 <= p.y < 1}


def draw_pose(frame, points):
    # Show visible limbs even before all required exercise joints are present.
    for a, b in BODY_LINKS:
        if a in points and b in points:
            cv2.line(frame, points[a], points[b], (32, 30, 24), 4, cv2.LINE_AA)
            cv2.line(frame, points[a], points[b], (80, 240, 150), 2, cv2.LINE_AA)
    for index, point in points.items():
        if index < 11 and index not in (0, 7, 8):
            continue
        cv2.circle(frame, point, 4, (32, 30, 24), -1)
        cv2.circle(frame, point, 3, (80, 240, 150), -1)


def missing_joints(points, counter, side):
    required = dict.fromkeys(counter.joint + (counter.alignment or ()))
    offset = int(side == "Right")
    return [JOINTS[i] for i in required if i + offset not in points]


def measure(frame, points, counter, side):
    values = []
    for joint in (counter.joint, counter.alignment):
        indices = [i + int(side == "Right") for i in joint]
        if any(i not in points for i in indices):
            return None, False
        a, b = points[indices[0]], points[indices[1]]
        # Fold a segment's angle to the vertical into 0..90 for either camera side.
        if len(indices) == 2:
            value = angle(a, b, (b[0], b[1]-100))
            if value is None:
                return None, False
            values.append(min(value, 180-value))
            continue
        c = points[indices[2]]
        if frame is not None:
            for end in (a, c):
                cv2.line(frame, b, end, (240, 215, 30), 4, cv2.LINE_AA)
            for point in (a, b, c):
                cv2.circle(frame, point, 6, (255, 255, 255), -1)
        value = angle(a, b, c)
        if value is None:
            return None, False
        values.append(value)
    return values[0], counter.posture_ok(values[0], values[1])


def video_info(container):
    if not container.streams.video:
        raise ValueError("No video track found. Choose a recording with a visible picture.")
    stream = container.streams.video[0]
    stream.thread_count = 2
    rate = stream.average_rate or stream.guessed_rate or 30
    fps = float(rate)
    if not 1 <= fps <= 240:
        fps = 30
    duration = float(stream.duration * stream.time_base) if stream.duration else 0
    if duration <= 0 and container.duration:
        duration = container.duration / av.time_base
    return stream, fps, duration


def video_frame(decoded, edge):
    # Phone clips often store a landscape frame with a portrait rotation tag.
    scale = min(1, edge / max(decoded.width, decoded.height))
    w = max(2, int(decoded.width * scale) // 2 * 2)
    h = max(2, int(decoded.height * scale) // 2 * 2)
    image = decoded.reformat(width=w, height=h, format="bgr24").to_ndarray()
    turns = round(decoded.rotation / 90)
    if turns:
        image = np.rot90(image, turns)
    return np.ascontiguousarray(image)


def clip_preview(upload):
    # Read a single frame. The browser may not be able to play the original codec.
    with av.open(BytesIO(upload)) as container:
        stream, fps, duration = video_info(container)
        first = next(container.decode(stream), None)
        if first is None:
            raise ValueError("This video has no readable frames.")
        frame = video_frame(first, ECO_SIZE)
        return frame, fps, duration


class Workout:
    def __init__(self, exercise, side, goal, upload=None, camera=0, eco=True,
                 browser=False, facing="user", server_tracking=False):
        self.browser = browser
        self.server_tracking = server_tracking
        self.send_model = self.model_sent = False
        self.server_points = {}
        self.detector = None
        self.facing = facing
        self.last_sample = None
        self.resume_id = 0
        self.reset_countdown()
        self.eco = eco
        self.exercise, self.side, self.goal = exercise, side, goal
        self.samples = self.visible = 0
        self.warning = ""
        self.angle = None
        self.camera = camera
        self.live = upload is None
        self.folder = TemporaryDirectory(ignore_cleanup_errors=True)
        self.output = Path(self.folder.name) / "annotated.mp4"
        self.source = camera
        if not self.live:
            self.source = str(Path(self.folder.name) / "input.mp4")
            Path(self.source).write_bytes(upload)
        self.counter = CounterState(exercise)
        self.id = uuid4().hex
        self.date = datetime.now(ZoneInfo("Asia/Kolkata")).isoformat(timespec="seconds")
        self.status = "Camera setup" if browser else "Loading pose model"
        self.error = None
        self.frame = None
        self.progress = self.elapsed = self.frames = self.tracked = 0
        self.paused = self.stop = self.done = False
        self.heartbeat = time.monotonic()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def summary(self):
        reps = self.counter.reps.copy()
        return dict(id=self.id, date=self.date, exercise=self.exercise, side=self.side,
                    mode="Live" if self.live else "Video", seconds=round(self.elapsed, 1),
                    tracking=round(100*self.tracked/max(1, self.frames)),
                    reps=reps, **statistics(reps))

    def open_detector(self):
        with model_lock:
            mp, options = load_model()
        return mp.tasks.vision.PoseLandmarker.create_from_options(options)

    def close_detector(self):
        if self.detector is not None:
            self.detector.close()
            self.detector = None

    def server_sample(self, jpeg, stamp):
        # This mode is opt-in. Keep only the current small camera frame in memory.
        if len(jpeg) > 250000:
            raise ValueError("Camera sample too large.")
        raw = base64.b64decode(jpeg, validate=True)
        frame = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        if frame is None or max(frame.shape) > 640:
            raise ValueError("Invalid camera sample.")
        if self.detector is None:
            self.detector = self.open_detector()
        points = landmarks(frame, self.detector, stamp)
        h, w = frame.shape[:2]
        self.server_points = {str(i): [x/w, y/h] for i, (x,y) in points.items()}
        self.track(points, stamp/1000)

    def run(self):
        try:
            with self.open_detector() as detector:
                if self.stop:
                    return
                if self.live:
                    self.run_camera(detector)
                else:
                    self.run_video(detector)
        except Exception as error:
            self.error = str(error) or "Analysis failed. Retry with a shorter clip."
        finally:
            if not self.live:
                try:
                    Path(self.source).unlink(missing_ok=True)
                except OSError:
                    pass  # TemporaryDirectory retries cleanup after playback.
            self.done = True

    def reset_countdown(self):
        self.warning = ""
        self.ready_since = self.last_valid = self.previous = None
        self.active = False

    def track(self, points, now, frame=None):
        """Shared by browser landmarks, local webcam and uploaded clips."""
        self.samples += 1
        self.visible = len(points)
        if frame is not None:
            draw_pose(frame, points)
        # Choose once, so one repetition cannot combine two different limbs.
        side = self.side
        if side == "Auto":
            side = min(("Left", "Right"),
                       key=lambda candidate: len(missing_joints(points, self.counter, candidate)))
        value, aligned = measure(frame, points, self.counter, side)
        self.angle = value
        if self.live and not self.active:
            if value is None:
                if self.last_valid is None or now - self.last_valid > MAX_GAP:
                    self.ready_since = None
            else:
                self.last_valid = now
                self.ready_since = self.ready_since or now
                remaining = math.ceil(COUNTDOWN - (now-self.ready_since))
                self.status = f"Starting in {remaining}" if remaining > 0 else "Ready"
                self.active = remaining <= 0
                if self.active:
                    self.side = side
        else:
            if value is not None:
                self.side = side
            self.elapsed = self.elapsed + (now - self.previous) if self.live else now
            self.frames += 1
            self.tracked += int(value is not None)
            self.status = self.counter.update(value, aligned, self.elapsed)
            self.warning = self.counter.warning
            if self.warning and frame is not None:
                red = (52, 36, 244)  # OpenCV uses blue, green, red order.
                posture = self.warning == self.counter.check["warning"]
                joint = self.counter.alignment if posture else self.counter.joint
                marked = [points[i + int(side=="Right")] for i in joint]
                for a, b in zip(marked, marked[1:]):
                    cv2.line(frame, a, b, red, 6, cv2.LINE_AA)
                for point in marked:
                    cv2.circle(frame, point, 7, red, -1)
                cv2.rectangle(frame, (0,0), (frame.shape[1]-1,frame.shape[0]-1), red, 8)
        if value is None:
            missing = missing_joints(points, self.counter, side)
            if not points:
                self.status = "No pose - step back into view"
            elif missing:
                self.status = f"Show {side.lower()} " + ", ".join(missing)
            else:
                self.status = "Turn sideways to separate joints"
        self.previous = now

    def check_session(self):
        if time.monotonic() - self.heartbeat > DISCONNECT_TIMEOUT:
            raise RuntimeError("Session disconnected. Processing stopped.")

    def annotate(self, frame, detector, now):
        points = landmarks(frame, detector, round(now*1000))
        self.track(points, now, frame)
        degrees = f"{self.angle:.0f} deg" if self.angle is not None else "--"
        label = f"{len(self.counter.reps)} reps   {degrees}   {self.warning or self.status}"
        width = frame.shape[1]
        banner = (36, 20, 186) if self.warning else (26, 22, 19)
        cv2.rectangle(frame, (0,0), (width,36), banner, -1)
        cv2.putText(frame, label, (8,25), cv2.FONT_HERSHEY_SIMPLEX, min(0.7,width/650),
                    (255,255,255), 1, cv2.LINE_AA)
        if self.warning:
            # Draw last so the text banner cannot cover the upper border.
            cv2.rectangle(frame, (0,0), (width-1,frame.shape[0]-1), (52,36,244), 8)
        self.frame = frame

    def run_camera(self, detector):
        self.status = "Opening camera"
        capture = cv2.VideoCapture(self.camera)
        try:
            if not capture.isOpened() and sys.platform == "win32":
                capture.release()
                capture = cv2.VideoCapture(self.camera, cv2.CAP_DSHOW)
            if not capture.isOpened():
                raise RuntimeError("Check desktop camera access and camera index, or choose Browser camera.")
            if self.eco:
                capture.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            next_frame = 0
            while not self.stop:
                now = time.monotonic()
                if now-self.heartbeat > DISCONNECT_TIMEOUT:
                    raise RuntimeError("Session disconnected. Camera stopped.")
                if self.paused:
                    self.counter.reset_motion()
                    self.reset_countdown()
                    capture.grab()
                    time.sleep(.05)
                    continue
                if self.eco and now < next_frame:
                    if not capture.grab():
                        raise RuntimeError("Camera disconnected. Retry or use Browser camera.")
                    continue
                ok, frame = capture.read()
                if not ok:
                    raise RuntimeError("Camera disconnected. Retry or use Browser camera.")
                h,w = frame.shape[:2]
                scale = min(1, (ECO_SIZE if self.eco else 960)/max(h,w))
                if scale < 1:
                    frame = cv2.resize(frame, (int(w*scale), int(h*scale)))
                self.annotate(frame, detector, now)
                next_frame = now + 1/ECO_FPS
                if len(self.counter.reps) >= self.goal:
                    break
        finally:
            capture.release()

    def run_video(self, detector):
        self.status = "Reading video"
        try:
            with av.open(self.source) as source:
                video, fps, duration = video_info(source)
                # Use presentation times for phone recordings with variable frame rates.
                rate = min(fps, ECO_FPS if self.eco else 60)
                with av.open(str(self.output), "w", options={"movflags":"+faststart"}) as output:
                    stream = output.add_stream("libx264", rate=Fraction(rate).limit_denominator(1001))
                    stream.pix_fmt = "yuv420p"
                    stream.thread_count = 2
                    stream.options = {"preset":"ultrafast" if self.eco else "veryfast", "crf":"24"}
                    time_base = Fraction(1, 90000)
                    stream.codec_context.time_base = time_base
                    first_time = None
                    next_time = 0
                    previous = -1
                    for index, decoded in enumerate(source.decode(video)):
                        self.check_session()
                        while self.paused and not self.stop:
                            self.check_session()
                            time.sleep(.05)
                        if self.stop:
                            break
                        stamp = decoded.time
                        if first_time is None and stamp is not None:
                            first_time = stamp
                        now = stamp-first_time if stamp is not None else index/fps
                        if now <= previous:
                            now = previous + 1/fps
                        previous = now
                        end_time = now + (float(decoded.duration * decoded.time_base) if decoded.duration else 1/fps)
                        if duration:
                            self.progress = min(1., end_time/duration)
                        if now + .0005 < next_time:
                            self.elapsed = end_time
                            continue
                        next_time = max(next_time+1/rate,now) if rate < fps else now
                        frame = video_frame(decoded, ECO_SIZE if self.eco else 960)
                        if not self.frames:
                            stream.height, stream.width = frame.shape[:2]
                        elif frame.shape[:2] != (stream.height,stream.width):
                            frame = cv2.resize(frame,(stream.width,stream.height))
                        self.annotate(frame, detector, now)
                        self.elapsed = end_time
                        encoded = av.VideoFrame.from_ndarray(frame, format="bgr24")
                        encoded.pts = round(now/time_base)
                        encoded.time_base = time_base
                        output.mux(stream.encode(encoded))
                    if self.frames:
                        output.mux(stream.encode())
                    elif not self.stop:
                        raise ValueError("No frames decoded. Try a different recording.")
        except av.error.FFmpegError as exc:
            raise RuntimeError(f"Video processing failed ({type(exc).__name__}). Try an H.264 MP4.") from exc
