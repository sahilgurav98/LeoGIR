"""All angles are in degrees. Times are seconds of active footage."""
from collections import Counter
from math import atan2, degrees, hypot

# Landmarks on the left. MediaPipe's right-side equivalents are one index higher.
KNEE = (23, 25, 27)
ELBOW = (11, 13, 15)
HIP = (11, 23, 25)
SHOULDER = (23, 11, 13)

# Each family shares a measured movement. Equipment and grip are user-selected.
EXERCISES = {}
GROUPS = {}
VIEWS = {}


def add(group, joint, start, target, names, view="Side", alignment=None):
    for name in names.split("|"):
        EXERCISES[name] = (joint, start, target, alignment)
        GROUPS.setdefault(group, []).append(name)
        VIEWS[name] = view


add("Legs", KNEE, 160, 100,
    "Squat|Goblet squat|Front squat|Back squat|Dumbbell squat|Kettlebell front squat|"
    "Smith machine squat|Hack squat|Belt squat|Landmine squat|Zercher squat|Overhead squat")
add("Legs", KNEE, 155, 110,
    "Box squat|Chair squat|Wall squat|Assisted squat|TRX squat|Heel-elevated squat|Staggered squat")
add("Legs", KNEE, 155, 105,
    "Reverse lunge|Forward lunge|Split squat|Bulgarian split squat|Dumbbell split squat|"
    "Smith machine split squat|Front-foot elevated split squat|Single-leg squat to box")
add("Legs", KNEE, 155, 90, "Pistol squat|Assisted pistol squat|Single-leg press|Leg press")
add("Legs", KNEE, 100, 155, "Leg extension|Single-leg extension|Banded leg extension|Sit-to-stand")
add("Legs", KNEE, 155, 95, "Seated leg curl|Standing leg curl|Lying leg curl|Banded hamstring curl")
add("Glutes & hips", HIP, 130, 165,
    "Glute bridge|Single-leg bridge|Weighted glute bridge|Feet-elevated bridge|"
    "Hip thrust|Barbell hip thrust|Single-leg hip thrust|Smith machine hip thrust|Machine hip thrust")
add("Glutes & hips", HIP, 160, 110,
    "Romanian deadlift|Dumbbell Romanian deadlift|Single-leg Romanian deadlift|"
    "B-stance deadlift|Good morning|Cable pull-through|Hip hinge|Banded good morning")
add("Glutes & hips", HIP, 100, 160, "Deadlift|Trap bar deadlift|Kettlebell deadlift|Back extension")
add("Glutes & hips", HIP, 95, 150, "Donkey kick|Quadruped hip extension|Banded donkey kick")
add("Glutes & hips", HIP, 165, 135, "Standing hip abduction|Side-lying leg lift|Cable hip abduction", "Front")
add("Chest", ELBOW, 155, 95,
    "Push-up|Incline push-up|Decline push-up|Diamond push-up|Wall push-up|"
    "Close-grip push-up|Wide push-up|Deficit push-up|Ring push-up|Weighted push-up", alignment=HIP)
add("Chest", ELBOW, 155, 100, "Knee push-up|Incline knee push-up")
add("Chest", ELBOW, 155, 95,
    "Bench press|Dumbbell bench press|Incline bench press|Decline bench press|"
    "Incline dumbbell press|Floor press|Dumbbell floor press|Machine chest press|"
    "Cable chest press|Smith machine bench press|Close-grip bench press", "Front / oblique")
add("Back", ELBOW, 150, 80,
    "Bent-over row|One-arm dumbbell row|Barbell row|Chest-supported row|Seated cable row|"
    "Machine row|T-bar row|Landmine row|Pendlay row|Inverted row|TRX row|Banded row|Kettlebell row")
add("Back", ELBOW, 150, 80,
    "Pull-up|Chin-up|Neutral-grip pull-up|Assisted pull-up|Lat pulldown|"
    "Close-grip pulldown|Single-arm pulldown|Banded pulldown", "Front / oblique")
add("Back", SHOULDER, 125, 30, "Straight-arm pulldown|Banded straight-arm pulldown|Cable pullover")
add("Shoulders", ELBOW, 90, 155,
    "Shoulder press|Dumbbell shoulder press|Military press|Arnold press|Machine shoulder press|"
    "Seated overhead press|Single-arm kettlebell press|Banded overhead press|Push press", "Front")
add("Shoulders", SHOULDER, 20, 80,
    "Lateral raise|Seated lateral raise|Cable lateral raise|Banded lateral raise|Machine lateral raise", "Front")
add("Shoulders", SHOULDER, 20, 80,
    "Front raise|Plate front raise|Cable front raise|Banded front raise|Barbell front raise")
add("Shoulders", ELBOW, 155, 95, "Pike push-up|Elevated pike push-up")
add("Biceps", ELBOW, 150, 60,
    "Biceps curl|Hammer curl|Barbell curl|EZ-bar curl|Preacher curl|Incline dumbbell curl|"
    "Concentration curl|Cable curl|Reverse curl|Spider curl|Banded curl|Seated dumbbell curl|"
    "Bayesian curl|Machine curl|Zottman curl")
add("Triceps", ELBOW, 155, 90,
    "Triceps dip|Bench dip|Assisted dip|Skull crusher|Dumbbell skull crusher|"
    "Overhead triceps extension|Cable overhead extension|Bodyweight triceps extension")
add("Triceps", ELBOW, 95, 155,
    "Triceps pushdown|Rope pushdown|Single-arm pushdown|Triceps kickback|Cable kickback|Banded pushdown")
add("Core", HIP, 155, 95,
    "Lying leg raise|Hanging knee raise|Hanging leg raise|Captain’s chair knee raise|"
    "Standing knee drive|Mountain climber|Reverse crunch|V-up|Straight-leg sit-up")
add("Core", HIP, 115, 65, "Seated knee tuck|Bench knee tuck|Bent-knee sit-up")
add("Mobility", SHOULDER, 20, 145, "Standing arm sweep|Wall slide|Overhead reach", "Front")
add("Mobility", HIP, 160, 110, "Standing leg swing|Supine knee to chest|Supine straight-leg raise")
add("Mobility", KNEE, 150, 100, "Heel slide|Standing heel curl")
VISIBILITY = 0.6
MIN_ALIGNMENT = 150
MIN_SECONDS = 0.8
MAX_GAP = 0.45
MIN_TRAVEL = 0.35
SMOOTHING = 0.55
ALIGNMENT_SECONDS = 0.2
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
        self.bent_since = None

    def update(self, value, aligned, now):
        gap = 0 if self.last_seen is None else now - self.last_seen
        if gap > MAX_GAP:
            self.reset_motion()
            self.warning = ""
        if value is None:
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
        if now >= self.warning_until:
            self.warning = ""
        if self.phase == "Find start":
            if travel > tolerance:
                return f"Return to start ({self.start} deg)"
            self.phase = "Ready"
        if self.phase == "Ready":
            # Separate entry and return thresholds prevent flicker around the start.
            if travel <= 2*tolerance:
                return "Ready"
            self.warning = ""
            self.started = now - min(gap, 0.1)
            self.phase = "Moving"

        self.peak = max(self.peak, travel)
        if aligned:
            self.bent_since = None
        elif self.bent_since is None:
            self.bent_since = now
        elif now - self.bent_since >= ALIGNMENT_SECONDS - 1e-6:
            self.bad_line = True
            self.warning = "Hip alignment"
            self.warning_until = now + 0.3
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
            if duration + 1e-6 < MIN_SECONDS:
                issues.append("Fast rep")
            if self.bad_line:
                issues.append("Hip alignment")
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
