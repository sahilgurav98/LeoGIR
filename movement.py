"""All angles are in degrees. Times are seconds of active footage."""
from collections import Counter
from math import atan2, degrees, hypot

# Landmarks on the left. MediaPipe's right-side equivalents are one index higher.
KNEE = (23, 25, 27)
ELBOW = (11, 13, 15)
HIP = (11, 23, 25)
SHOULDER = (23, 11, 13)

# Two points measure tilt from vertical. Three measure a joint angle.
TORSO = (11, 23)
THIGH = (23, 25)
FOREARM = (13, 15)
UPPER_ARM = (11, 13)
EXERCISES = {}
GROUPS = {}
VIEWS = {}
CHECKS = {}
CUES = {
    "Fast rep": "Check your tempo on the return.",
    "Short range": "Short rep. Check your range.",
    "Hip alignment": "Check the line through your shoulders, hips and knees.",
    "Hip motion": "Knees bent without enough visible hip movement. Check the side view.",
    "Torso tilt": "Check your torso angle and camera position.",
    "Thigh motion": "Check the position of your thigh.",
    "Knee bend": "Check how much your knee is bending.",
    "Arm drift": "Check your upper arm position.",
    "Elbow bend": "Check how much your elbow is bending.",
    "Forearm tilt": "Check the angle of your forearm.",
    "Arm travel": "Check your upper arm movement relative to your torso.",
    "Hip angle": "Check your hip position.",
}


def add(group, joint, start, target, names, check, view="Side", seconds=0.8):
    # Check = landmarks, lower and upper bounds, cue, optional fraction of travel.
    # These are camera-view heuristics. Equipment variations can share motion rules.
    secondary, low, high, warning, *gate = check
    for name in names.split("|"):
        EXERCISES[name] = (joint, start, target, secondary)
        GROUPS.setdefault(group, []).append(name)
        VIEWS[name] = view
        CHECKS[name] = dict(low=low, high=high, warning=warning,
                            after=gate[0] if gate else 0, seconds=seconds)


add("Legs", KNEE, 160, 100,
    "Squat|Goblet squat|Front squat|Back squat|Dumbbell squat|Kettlebell front squat|"
    "Smith machine squat|Hack squat|Belt squat|Landmine squat|Zercher squat",
    (HIP, 0, 140, "Hip motion", .65))

add("Legs", KNEE, 160, 100,
    "Overhead squat",
    (SHOULDER, 125, 180, "Arm drift"))

add("Legs", KNEE, 155, 110,
    "Box squat|Chair squat|Assisted squat|TRX squat|Heel-elevated squat|Staggered squat",
    (HIP, 0, 145, "Hip motion", .65))

add("Legs", KNEE, 155, 110,
    "Wall squat",
    (TORSO, 0, 30, "Torso tilt"))

add("Legs", KNEE, 155, 105,
    "Reverse lunge|Forward lunge|Split squat|Bulgarian split squat|Dumbbell split squat|"
    "Smith machine split squat|Front-foot elevated split squat",
    (TORSO, 0, 55, "Torso tilt"))

add("Legs", KNEE, 155, 105,
    "Single-leg squat to box",
    (HIP, 0, 140, "Hip motion", .65))

add("Legs", KNEE, 155, 90,
    "Pistol squat|Assisted pistol squat",
    (HIP, 0, 125, "Hip motion", .65))

add("Legs", KNEE, 155, 95,
    "Single-leg press|Leg press",
    (HIP, 0, 125, "Hip motion", .65))

add("Legs", KNEE, 100, 155,
    "Leg extension|Single-leg extension|Banded leg extension",
    (THIGH, 55, 90, "Thigh motion"))

add("Legs", KNEE, 100, 155,
    "Sit-to-stand",
    (HIP, 130, 180, "Hip angle", .8))

add("Legs", KNEE, 155, 95,
    "Seated leg curl",
    (THIGH, 55, 90, "Thigh motion"))

add("Legs", KNEE, 155, 95,
    "Standing leg curl",
    (THIGH, 0, 35, "Thigh motion"))

add("Legs", KNEE, 155, 95,
    "Lying leg curl|Banded hamstring curl",
    (HIP, 135, 180, "Hip angle"))

add("Glutes & hips", HIP, 135, 165,
    "Glute bridge|Single-leg bridge|Weighted glute bridge|Feet-elevated bridge",
    (KNEE, 50, 145, "Knee bend", .5))

add("Glutes & hips", HIP, 115, 165,
    "Hip thrust|Barbell hip thrust|Single-leg hip thrust|Smith machine hip thrust|"
    "Machine hip thrust",
    (KNEE, 55, 130, "Knee bend", .6))

add("Glutes & hips", HIP, 160, 110,
    "Romanian deadlift|Dumbbell Romanian deadlift|Single-leg Romanian deadlift|B-stance deadlift|"
    "Good morning|Cable pull-through|Hip hinge|Banded good morning",
    (KNEE, 120, 180, "Knee bend"), seconds=1)

add("Glutes & hips", HIP, 110, 160,
    "Deadlift|Trap bar deadlift|Kettlebell deadlift",
    (KNEE, 140, 180, "Knee bend", .8), seconds=1)

add("Glutes & hips", HIP, 115, 160,
    "Back extension",
    (KNEE, 135, 180, "Knee bend"))

add("Glutes & hips", HIP, 95, 150,
    "Donkey kick|Banded donkey kick",
    (KNEE, 50, 135, "Knee bend"))

add("Glutes & hips", HIP, 95, 150,
    "Quadruped hip extension",
    (TORSO, 55, 90, "Torso tilt"))

add("Glutes & hips", HIP, 165, 135,
    "Standing hip abduction|Cable hip abduction",
    (TORSO, 0, 25, "Torso tilt"), "Front")

add("Glutes & hips", HIP, 165, 135,
    "Side-lying leg lift",
    (KNEE, 145, 180, "Knee bend"), "Front")

add("Chest", ELBOW, 155, 95,
    "Push-up|Incline push-up|Decline push-up|Diamond push-up|Wall push-up|Close-grip push-up|"
    "Wide push-up|Deficit push-up|Ring push-up|Weighted push-up",
    (HIP, 150, 180, "Hip alignment"))

add("Chest", ELBOW, 155, 100,
    "Knee push-up|Incline knee push-up",
    (HIP, 145, 180, "Hip alignment"))

add("Chest", ELBOW, 155, 95,
    "Bench press|Dumbbell bench press|Incline bench press|Decline bench press|"
    "Incline dumbbell press|Smith machine bench press|Close-grip bench press",
    (FOREARM, 0, 40, "Forearm tilt"), "Foot end")

add("Chest", ELBOW, 155, 105,
    "Floor press|Dumbbell floor press",
    (FOREARM, 0, 40, "Forearm tilt"), "Foot end")

add("Chest", ELBOW, 155, 95,
    "Machine chest press|Cable chest press",
    (SHOULDER, 0, 65, "Arm travel", .7), "Side / oblique")

add("Back", ELBOW, 150, 80,
    "Bent-over row|One-arm dumbbell row|Barbell row|Chest-supported row|T-bar row|Landmine row|"
    "Pendlay row|Kettlebell row",
    (TORSO, 25, 90, "Torso tilt"))

add("Back", ELBOW, 150, 80,
    "Seated cable row|Machine row|Banded row",
    (SHOULDER, 0, 55, "Arm travel", .65))

add("Back", ELBOW, 150, 80,
    "Inverted row|TRX row",
    (HIP, 145, 180, "Hip alignment"))

add("Back", ELBOW, 150, 80,
    "Pull-up|Chin-up|Neutral-grip pull-up|Assisted pull-up",
    (SHOULDER, 0, 100, "Arm travel", .75), "Front / oblique")

add("Back", ELBOW, 150, 85,
    "Lat pulldown|Close-grip pulldown|Single-arm pulldown|Banded pulldown",
    (SHOULDER, 0, 90, "Arm travel", .75), "Front / oblique")

add("Back", SHOULDER, 125, 30,
    "Straight-arm pulldown|Banded straight-arm pulldown|Cable pullover",
    (ELBOW, 135, 180, "Elbow bend"))

add("Shoulders", ELBOW, 90, 155,
    "Shoulder press|Dumbbell shoulder press|Military press|Arnold press|Machine shoulder press|"
    "Seated overhead press|Single-arm kettlebell press|Banded overhead press",
    (SHOULDER, 115, 180, "Arm travel", .75), "Front")

add("Shoulders", ELBOW, 90, 155,
    "Push press",
    (SHOULDER, 115, 180, "Arm travel", .75), "Front", seconds=0.55)

add("Shoulders", SHOULDER, 20, 80,
    "Lateral raise|Seated lateral raise|Cable lateral raise|Banded lateral raise|"
    "Machine lateral raise",
    (ELBOW, 120, 180, "Elbow bend"), "Front")

add("Shoulders", SHOULDER, 20, 80,
    "Front raise|Plate front raise|Cable front raise|Banded front raise|Barbell front raise",
    (ELBOW, 125, 180, "Elbow bend"))

add("Shoulders", ELBOW, 155, 95,
    "Pike push-up|Elevated pike push-up",
    (HIP, 25, 130, "Hip angle"))

add("Biceps", ELBOW, 150, 60,
    "Biceps curl|Hammer curl|Barbell curl|EZ-bar curl|Cable curl|Banded curl|Seated dumbbell curl|"
    "Zottman curl",
    (SHOULDER, 0, 35, "Arm drift"))

add("Biceps", ELBOW, 145, 65,
    "Preacher curl|Concentration curl|Spider curl|Machine curl",
    (UPPER_ARM, 0, 70, "Arm drift"))

add("Biceps", ELBOW, 150, 60,
    "Incline dumbbell curl|Bayesian curl",
    (SHOULDER, 0, 60, "Arm drift"))

add("Biceps", ELBOW, 150, 65,
    "Reverse curl",
    (SHOULDER, 0, 35, "Arm drift"))

add("Triceps", ELBOW, 155, 90,
    "Triceps dip|Bench dip|Assisted dip",
    (SHOULDER, 0, 90, "Arm drift"))

add("Triceps", ELBOW, 155, 90,
    "Skull crusher|Dumbbell skull crusher",
    (UPPER_ARM, 0, 45, "Arm drift"))

add("Triceps", ELBOW, 155, 90,
    "Overhead triceps extension|Cable overhead extension",
    (SHOULDER, 115, 180, "Arm drift"))

add("Triceps", ELBOW, 155, 90,
    "Bodyweight triceps extension",
    (HIP, 145, 180, "Hip alignment"))

add("Triceps", ELBOW, 95, 155,
    "Triceps pushdown|Rope pushdown|Single-arm pushdown",
    (SHOULDER, 0, 35, "Arm drift"))

add("Triceps", ELBOW, 95, 155,
    "Triceps kickback|Cable kickback|Banded pushdown",
    (SHOULDER, 0, 45, "Arm drift"))

add("Core", HIP, 155, 95,
    "Lying leg raise|Hanging leg raise|V-up|Straight-leg sit-up",
    (KNEE, 140, 180, "Knee bend"))

add("Core", HIP, 155, 95,
    "Hanging knee raise|Captain’s chair knee raise|Standing knee drive",
    (KNEE, 0, 135, "Knee bend", .7))

add("Core", HIP, 155, 95,
    "Mountain climber",
    (KNEE, 0, 135, "Knee bend", .7), seconds=0.45)

add("Core", HIP, 110, 65,
    "Reverse crunch|Seated knee tuck|Bench knee tuck",
    (KNEE, 0, 135, "Knee bend"))

add("Core", HIP, 145, 85,
    "Bent-knee sit-up",
    (KNEE, 0, 135, "Knee bend"))

add("Mobility", SHOULDER, 20, 145,
    "Standing arm sweep|Overhead reach",
    (ELBOW, 135, 180, "Elbow bend"), "Front")

add("Mobility", SHOULDER, 80, 145,
    "Wall slide",
    (TORSO, 0, 25, "Torso tilt"), "Front")

add("Mobility", HIP, 160, 110,
    "Standing leg swing|Supine straight-leg raise",
    (KNEE, 140, 180, "Knee bend"))

add("Mobility", HIP, 160, 85,
    "Supine knee to chest",
    (KNEE, 0, 125, "Knee bend", .6))

add("Mobility", KNEE, 150, 100,
    "Heel slide",
    (TORSO, 55, 90, "Torso tilt"))

add("Mobility", KNEE, 150, 100,
    "Standing heel curl",
    (THIGH, 0, 35, "Thigh motion"))

VISIBILITY = 0.6
MAX_GAP = 0.45
MIN_TRAVEL = 0.35
SMOOTHING = 0.55
ALIGNMENT_SECONDS = 0.1  # Require at least two observations.
TARGET_TOLERANCE = 2  # smoothing can approach the target without crossing it
RETURN_TOLERANCE = 3  # degrees of tracking noise near the starting position
WARNING_SECONDS = 1.3


def angle(a, b, c):
    # The dot product gives cosine times the lengths, the cross product gives
    # sine times the same lengths. atan2 cancels that scale and handles 90°.
    x, y = a[0] - b[0], a[1] - b[1]
    u, v = c[0] - b[0], c[1] - b[1]
    if min(hypot(x, y), hypot(u, v)) < 5:
        return None
    return degrees(atan2(abs(x*v - y*u), x*u + y*v))


class CounterState:
    def __init__(self, exercise):
        self.joint, self.start, self.target, self.alignment = EXERCISES[exercise]
        self.check = CHECKS[exercise]
        self.reps = []
        self.last_seen = None
        self.warning = ""
        self.warning_until = 0
        self.reset_motion()

    def reset_motion(self):
        self.phase = "Find start"
        self.value = None
        self.bad_line = False
        self.peak = 0
        self.previous_travel = 0
        self.bent_since = None

    def posture_ok(self, primary, secondary):
        travel = (primary - self.start) / (self.target - self.start)
        if self.check["after"] and travel < self.check["after"]:
            return True
        return self.check["low"] <= secondary <= self.check["high"]

    def update(self, value, aligned, now):
        gap = 0 if self.last_seen is None else now - self.last_seen
        if gap > MAX_GAP:
            self.reset_motion()
            self.warning = ""
        if value is None:
            self.previous_travel = 0
            self.bent_since = None
            self.warning = ""
            return "Tracking lost"
        self.last_seen = now
        if self.value is None:
            self.value = value
        else:
            # Keep the same smoothing time at 10 FPS, 30 FPS or irregular browser intervals.
            weight = 1 - (1 - SMOOTHING)**(max(0, gap) / 0.1)
            self.value += weight * (value - self.value)

        span = self.target - self.start
        travel = (self.value - self.start) / span
        tolerance = RETURN_TOLERANCE / abs(span)
        target_reached = 1 - TARGET_TOLERANCE / abs(span)
        if now + 1e-6 >= self.warning_until:
            self.warning = ""
        if aligned:
            self.bent_since = None
        elif self.bent_since is None:
            self.bent_since = now
        posture_fault = self.bent_since is not None and now-self.bent_since >= ALIGNMENT_SECONDS-1e-6
        if posture_fault:
            self.warning = self.check["warning"]
            self.warning_until = now + 0.3

        if self.phase == "Find start":
            if travel > tolerance:
                return f"Return to start ({self.start} deg)"
            self.phase = "Ready"
        if self.phase == "Ready":
            # Separate entry and return thresholds prevent flicker around the start.
            if travel <= 2*tolerance:
                return "Ready"
            if not posture_fault:
                self.warning = ""
            self.started = now - min(gap, 0.1)
            self.phase = "Moving"

        # Use the smaller of two consecutive measurements for depth. This ignores
        # a one-frame spike without letting smoothing erase a brief turnaround.
        raw_travel = (value-self.start) / span
        self.peak = max(self.peak, min(raw_travel, self.previous_travel))
        self.previous_travel = raw_travel
        if posture_fault:
            self.bad_line = True
        if travel > tolerance:
            if self.peak >= target_reached:
                self.phase = "Return"
            return self.phase

        # A return completes one attempt. Ignore small shifts around the start.
        duration = now - self.started
        if self.peak >= MIN_TRAVEL:
            issues = []
            if self.peak < target_reached:
                issues.append("Short range")
            if duration + 1e-6 < self.check["seconds"]:
                issues.append("Fast rep")
            if self.bad_line:
                issues.append(self.check["warning"])
            # Depth and speed can only be judged once the attempt is complete.
            self.warning = issues[0] if issues else ""
            self.warning_until = now + WARNING_SECONDS
            self.reps.append(dict(seconds=round(duration, 2),
                                  range_pct=round(self.peak * 100, 1), issues=issues))
        self.reset_motion()
        self.phase = "Ready"
        return "Ready"


def statistics(reps):
    counts = Counter(issue for rep in reps for issue in rep["issues"])
    correct = sum(not rep["issues"] for rep in reps)
    return dict(total=len(reps), correct=correct, flagged=len(reps)-correct,
                score=round(100 * correct / len(reps)) if reps else None,
                issues=dict(counts.most_common()))
