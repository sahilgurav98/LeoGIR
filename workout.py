"""One background worker per active workout. No Streamlit calls in the worker."""
import math
import sys
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import av
import cv2

from movement import CounterState, VISIBILITY, MIN_ALIGNMENT, MAX_GAP, angle, statistics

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
        if not joint:
            continue
        indices = [i + int(side == "Right") for i in joint]
        if any(i not in points for i in indices):
            return None, False
        a, b, c = [points[i] for i in indices]
        if frame is not None:
            for end in (a, c):
                cv2.line(frame, b, end, (240, 215, 30), 4, cv2.LINE_AA)
            for point in (a, b, c):
                cv2.circle(frame, point, 6, (255, 255, 255), -1)
        value = angle(a, b, c)
        if value is None:
            return None, False
        values.append(value)
    return values[0], len(values) == 1 or values[1] >= MIN_ALIGNMENT


class Workout:
    def __init__(self, exercise, side, goal, upload=None, camera=0, eco=True, browser=False, facing="user"):
        self.browser = browser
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
        self.status = "Loading pose model"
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

    def run(self):
        capture = output = None
        try:
            with model_lock:
                mp, options = load_model()
            if self.stop:
                return
            self.status = "Opening camera" if self.live else "Reading video"
            capture = cv2.VideoCapture(self.source)
            if not capture.isOpened():
                raise RuntimeError("Check camera access, index and other camera apps." if self.live
                                   else "Cannot open video. Try an H.264 MP4.")
            if self.live and self.eco:
                capture.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                capture.set(cv2.CAP_PROP_FPS, ECO_FPS)
            if not self.live:
                output = av.open(str(self.output), "w")
            # Each workout needs independent tracking history and timestamps.
            with mp.tasks.vision.PoseLandmarker.create_from_options(options) as detector:
                self.process(capture, output, detector)
        except Exception as error:
            self.error = str(error) or "Analysis failed"
        finally:
            if capture is not None:
                capture.release()
            if not self.live:
                try:
                    Path(self.source).unlink(missing_ok=True)
                except OSError:
                    pass  # TemporaryDirectory retries cleanup after playback.
            if output is not None:
                try:
                    output.close()
                except Exception as error:
                    self.error = str(error)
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
            self.elapsed = self.elapsed + now - self.previous if self.live else now
            self.frames += 1
            self.tracked += int(value is not None)
            self.status = self.counter.update(value, aligned, self.elapsed)
            self.warning = self.counter.warning
            if self.warning and frame is not None:
                red = (52, 36, 244)  # OpenCV uses blue, green, red order.
                joint = self.counter.alignment if self.warning=="Hip alignment" else self.counter.joint
                a, b, c = [points[i + int(side=="Right")] for i in joint]
                for end in (a,c):
                    cv2.line(frame, b, end, red, 6, cv2.LINE_AA)
                for point in (a,b,c):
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

    def process(self, capture, output, detector):
        fps = capture.get(cv2.CAP_PROP_FPS)
        if not self.live and not 0 < fps <= 240:
            raise ValueError("Invalid video frame rate. Export a constant-rate MP4.")
        total = capture.get(cv2.CAP_PROP_FRAME_COUNT)
        stride = max(1, round(fps / ECO_FPS)) if self.eco and not self.live else 1
        source_frames = 0
        max_edge = ECO_SIZE if self.eco else 960
        last_ms = -1
        next_frame = 0
        stream = None
        while not self.stop:
            now = time.monotonic()
            if now - self.heartbeat > DISCONNECT_TIMEOUT:
                raise RuntimeError("Session disconnected. Processing stopped.")
            if self.paused:
                if self.live:
                    self.counter.reset_motion()
                    self.reset_countdown()
                    capture.grab()
                time.sleep(0.05)
                continue
            # Drain faster cameras without converting every captured frame.
            if self.live and self.eco and now < next_frame:
                if not capture.grab():
                    raise RuntimeError("Camera disconnected. Check camera access.")
                continue
            if not self.live and source_frames % stride:
                if capture.grab():
                    source_frames += 1
                    self.elapsed = source_frames / fps
                    continue
            ok, frame = capture.read()
            if not ok:
                if self.live:
                    raise RuntimeError("Camera disconnected. Check permissions and reconnect.")
                if not self.frames or source_frames + 2 < total:
                    raise RuntimeError("Video ended unexpectedly. Try re-exporting it.")
                break
            height, width = frame.shape[:2]
            source_frames += 1
            scale = min(1, max_edge/max(width, height))
            size = (int(width*scale)//2*2, int(height*scale)//2*2)
            if size != (width, height):
                frame = cv2.resize(frame, size)
            timestamp = now if self.live else (source_frames-1)/fps
            last_ms = max(last_ms + 1, round(timestamp * 1000))
            next_frame = timestamp + 1/ECO_FPS
            points = landmarks(frame, detector, last_ms)
            self.track(points, now if self.live else source_frames/fps, frame)
            value = self.angle
            degrees = f"{value:.0f} deg" if value is not None else "--"
            label = f"{len(self.counter.reps)} reps   {degrees}   {self.warning or self.status}".replace("·", "-")
            font_scale = min(0.7, size[0]/650)
            banner = (36, 20, 186) if self.warning else (26, 22, 19)
            cv2.rectangle(frame, (0, 0), (size[0], 36), banner, -1)
            cv2.putText(frame, label, (8, 25), cv2.FONT_HERSHEY_SIMPLEX,
                        font_scale, (255, 255, 255), 1, cv2.LINE_AA)
            self.frame = frame
            if self.live:
                if len(self.counter.reps) >= self.goal:
                    break
                continue
            if stream is None:
                stream = output.add_stream("libx264", rate=Fraction(fps/stride).limit_denominator(1001))
                stream.width, stream.height = size
                stream.pix_fmt = "yuv420p"
                stream.options = {"preset": "ultrafast" if self.eco else "veryfast"}
            output.mux(stream.encode(av.VideoFrame.from_ndarray(frame, format="bgr24")))
            if total > 0:
                self.progress = min(1., source_frames/total)
        if stream:
            output.mux(stream.encode())
