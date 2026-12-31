"""Run with python -m streamlit run app.py."""
import accounts
import base64
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
from dotenv import load_dotenv
import json
import os
import sys
from pathlib import Path
from urllib.parse import urlparse
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import cv2
import streamlit as st

from coach import CUES, advice, answer, history, local_plans, speak, speech_text
from journal import daily_stats, by_day, manual_set, day_report, progress
from movement import CHECKS, EXERCISES, GROUPS, VIEWS, KNEE, HIP, ELBOW
from workout import JOINTS, Workout, clip_preview
from browser import login_storage, install_metadata, preview, speak_browser, stop_browser

ROOT = Path(__file__).parent
st.set_page_config(page_title="LeoGIR", page_icon=str(ROOT/"static/axis-192.png"), layout="wide")
# A hosted visitor must never open the server webcam or read its local database.
host = urlparse("//" + st.context.headers.get("Host", "localhost")).hostname
REMOTE = os.getenv("AXIS_BROWSER") == "1" or sys.platform != "win32" or host not in {"localhost", "127.0.0.1", "::1"}
# Use the existing browser headers so mobile recommendations need no extra rerun.
agent = st.context.headers.get("User-Agent", "").lower()
MOBILE = st.context.headers.get("Sec-CH-UA-Mobile") == "?1" or any(
    token in agent for token in ("android", "iphone", "ipad", "ipod", "mobile")
)
PREFERRED = "Video analysis" if MOBILE else "Live workout"
load_dotenv(ROOT/".env", override=False)
TODAY = datetime.now(ZoneInfo("Asia/Kolkata")).date()
CONFIGURED = all(os.getenv(k) for k in accounts.SETTINGS)
s = st.session_state
s.setdefault("account", None)
s.setdefault("plans", {})
s.setdefault("saved", [])
s.setdefault("loaded", False)
s.setdefault("page", "Home")
s.setdefault("job", None)
s.setdefault("recent", {})
s.setdefault("chat", {})
s.setdefault("speech", None)
s.setdefault("pending", None)
s.setdefault("setup", None)
s.setdefault("voice", False)
s.setdefault("spoken", 0)


@st.cache_resource
def workers():
    return ThreadPoolExecutor(max_workers=3)


def go(page):
    # A new workout shortcut opens setup, while the previous result stays recoverable.
    if page in ("Live workout", "Video analysis") and s.job and s.job.done:
        if s.job.live == (page == "Live workout"):
            s.review, s.review_setup = s.job, s.setup
            s.setup = s.job = None
    s.page = page


def save_result(row):
    try:
        if s.account:
            accounts.save_set(s.account, row)
        else:
            history(row)
    except accounts.AccountError as error:
        st.error(str(error))
        return False
    s.saved = [row] + [r for r in s.saved if r["id"] != row["id"]]
    s.saved.sort(key=lambda r:r["date"], reverse=True)
    s.recent[row["id"]] = row
    return True


def update_plan(day, items):
    try:
        if s.account:
            accounts.save_plan(s.account, day, items)
        else:
            local_plans(day, items)
    except accounts.AccountError as error:
        st.error(str(error))
        return
    s.plans[day] = items
    st.rerun()


def choose_exercise(exercise, page):
    s.group = next(g for g, names in GROUPS.items() if exercise in names)
    s.exercise = exercise
    s.next_page = page
    st.rerun()


def start():
    if s.job:
        s.job.folder.cleanup()
    if s.get("review"):
        s.pop("review").folder.cleanup()
        s.pop("review_setup", None)
    cancel_audio()
    s.last_warning = ""
    s.last_cue = -10
    s.job = Workout(**s.setup)
    s.spoken = 0
    if not s.job.browser:
        s.job.thread.start()


def cancel_audio():
    s.pop("read_reply", None)
    if s.get("cancel_audio"):
        s.cancel_audio.set()
    if REMOTE:
        s.stop_browser = True


def stop_voice():
    cancel_audio()
    s.voice = False


def play(text, interrupt=False):
    text = speech_text(text)
    if REMOTE:
        speak_browser(text, interrupt)
        return
    if s.speech and not s.speech.done():
        if not interrupt:
            return
        s.cancel_audio.set()
    s.cancel_audio = Event()
    s.speech = workers().submit(speak, text, s.cancel_audio)


def live_cue(job, row):
    """Prioritize a new warning over a rep number. Never queue stale counts."""
    changed = job.warning != s.get("last_warning", "")
    s.last_warning = job.warning
    new_rep = row["total"] > s.spoken
    s.spoken = row["total"]
    if not s.voice or not job.live or job.paused or job.stop:
        return
    if job.warning and (changed or new_rep):
        if time.monotonic() - s.get("last_cue", -10) > 2.5:
            play(CUES[job.warning], interrupt=True)
            s.last_cue = time.monotonic()
    elif new_rep and not row["reps"][-1]["issues"]:
        play(f"Rep {row['total']}.")


def metrics(row):
    if row["mode"] == "Manual":
        for col, (label, value) in zip(st.columns(3), [("Reps",row["total"]),("Load (kg)",row["kg"]),
                                                      ("Volume (kg)",row["total"]*row["kg"])]):
            col.metric(label, value, border=True)
        return
    columns = st.columns(4)
    score = "—" if row["score"] is None else f"{row['score']}%"
    for col, label, value in zip(columns, ["Attempts", "Passed", "Flagged", "Form score"],
                                 [row["total"], row["correct"], row["flagged"], score]):
        col.metric(label, value, border=True)


def details(row):
    metrics(row)
    if row["mode"] == "Manual":
        st.caption("Manually logged · No form score")
        return
    st.caption(f"{row.get('kg',0):g} kg · {row['seconds']} s active  ·  {row['tracking']}% of frames tracked  ·  "
               f"{row['side']} side  ·  Score = passed attempts / total attempts")
    with st.expander("Rep breakdown"):
        if row["reps"]:
            st.dataframe([{"Rep": i, "Time (s)": rep["seconds"],
                           "Target reached (%)": rep["range_pct"],
                           "Checks": ", ".join(rep["issues"]) or "Passed"}
                          for i, rep in enumerate(row["reps"], 1)], hide_index=True)
        else:
            st.info("No complete movement detected.")
    st.download_button("Download report", json.dumps(row, indent=2),
                       f"LeoGIR-{row['id'][:8]}.json", "application/json", key="report"+row["id"])


def ask(row, question):
    future = workers().submit(answer, question, row, list(s.recent.values()))
    s.pending = (row["id"], question, future)


@st.fragment(run_every=0.5)
def poll_answer():
    if not s.pending:
        return
    key, question, future = s.pending
    if not future.done():
        st.caption("Reviewing your set…")
        return
    try:
        reply = future.result()
    except Exception:
        reply = "Coach unavailable. Check your connection, API key and model. " + advice(s.recent[key])
    s.chat.setdefault(key, []).append((question, reply))
    s.pending = None
    if s.voice and (not s.job or s.job.done):
        s.read_reply = reply
    st.rerun()


def coach_panel(row):
    st.subheader("Coach")
    st.write(advice(row))
    if os.getenv("GROQ_API_KEY"):
        st.caption("Groq receives your question and set statistics.")
    else:
        st.caption("Offline feedback · Form, tempo and previous sets")
    if st.button("Get AI recommendations", disabled=bool(s.pending) or not os.getenv("GROQ_API_KEY")):
        ask(row, "Review this set, compare tempo and suggest one specific improvement.")
        st.rerun()
    for question, reply in s.chat.get(row["id"], []):
        st.chat_message("user").write(question)
        st.chat_message("assistant").write(reply)
    listen, stop = st.columns(2)
    stop.button("Stop voice", key="stop_coach", on_click=stop_voice, width="stretch")
    if listen.button("Play latest feedback", width="stretch"):
        s.read_reply = s.chat[row["id"]][-1][1] if s.chat.get(row["id"]) else advice(row)
        st.rerun()
    with st.form("question"+row["id"], clear_on_submit=True):
        query = st.text_input("Ask about this set", placeholder="How consistent was my tempo?")
        if st.form_submit_button("Ask coach", type="primary", disabled=bool(s.pending)):
            if query.strip():
                ask(row, query.strip())
                st.rerun()
            else:
                st.warning("Enter a question first.")


# Browser cameras send their own updates. Only Python workers need a polling timer.
@st.fragment(run_every=None if s.job and s.job.browser else 0.2)
def monitor():
    job = s.job
    job.heartbeat = time.monotonic()
    if job.done:
        st.rerun()
    feed, panel = st.columns([2, 1])
    with feed:
        if job.browser:
            preview(job)
            if job.done:
                st.rerun()
        elif job.frame is not None:
            # Send the frame inline. A later refresh can expire a /media URL
            # before the browser has fetched the previous JPEG.
            ok, jpeg = cv2.imencode(".jpg", job.frame, [cv2.IMWRITE_JPEG_QUALITY, 78])
            if ok:
                data = base64.b64encode(jpeg).decode("ascii")
                st.html(f'<img src="data:image/jpeg;base64,{data}" alt="Workout preview" '
                        'style="display:block;width:100%;height:auto">')
            else:
                st.warning("Preview unavailable. Analysis is continuing.")
        else:
            st.info(job.status + "…")
    row = job.summary()
    with panel:
        if job.warning and not job.paused:
            st.error(job.warning + " · " + CUES[job.warning])
        else:
            st.subheader("Paused" if job.paused else job.status)
        if job.samples:
            current_angle = job.angle
            angle_text = f"{current_angle:.0f}°" if current_angle is not None else "Waiting for joints"
            st.caption(f"{job.visible}/33 landmarks visible · {job.samples} frames checked")
            st.write(f"{job.side} side · {angle_text}")
        if job.live:
            st.progress(min(1., row["total"]/job.goal), f"{row['total']} / {job.goal} attempts")
        else:
            st.progress(job.progress, f"{job.frames} frames processed")
        st.metric("Passed", row["correct"])
        st.caption(f"{row['flagged']} flagged  ·  {row['seconds']} s")
        if job.live and st.button("Stop voice", key="stop_live", on_click=stop_voice, width="stretch"):
            st.rerun()
        live_cue(job, row)
        if st.button("Resume" if job.paused else "Pause", disabled=job.stop, width="stretch"):
            job.paused = not job.paused
            if job.paused:
                cancel_audio()
            if job.browser:
                job.close_detector()
                job.server_points = {}
                job.send_model = job.model_sent = False
                job.status = "Camera setup"
                job.resume_id += 1
                job.reset_countdown()
                job.counter.reset_motion()
                job.last_sample = None
                st.rerun()
        if st.button("Finish set" if job.live else "Cancel and keep progress",
                     disabled=job.stop, width="stretch", type="primary"):
            job.stop = True
            cancel_audio()
            if job.browser:
                job.close_detector()
                job.done = True
                st.rerun()
        st.caption("Finish to review, restart or leave. Keep this tab open.")


def results(job, saved):
    row = job.summary()
    live_cue(job, row)
    existing = next((r for r in saved if r["id"] == job.id), None)
    if existing:
        row = existing
    elif job.frames:
        row["kg"] = st.number_input("Total external load (kg)", 0.0, 2000.0,
                                    float(s.get("load_kg",0)), step=0.5, key="result"+job.id)
    if job.frames:
        s.recent[job.id] = row
        st.subheader("Partial results" if job.stop or job.error else "Workout summary")
    if row["reps"] and row["reps"][-1]["issues"]:
        st.error("Last rep · " + " · ".join(row["reps"][-1]["issues"]))
    if job.error:
        st.error(job.error)
    if not job.frames:
        if not job.error:
            st.info("No frames analyzed. Check setup and retry.")
        if job.browser and not job.server_tracking and job.error and "MediaPipe" in job.error:
            st.caption("Server tracking sends small camera images to LeoGIR for analysis. They are not saved to your account.")
            if st.button("Use server tracking", type="primary"):
                s.setup["server_tracking"] = True
                start()
                st.rerun()
        if MOBILE and job.live and st.button("Upload a recording instead", width="stretch"):
            choose_exercise(job.exercise, "Video analysis")
        st.button("Retry", on_click=start)
        if st.button("Back to setup"):
            job.folder.cleanup()
            s.job = s.setup = None
            st.rerun()
        return
    if not job.live and job.output.exists() and not job.error:
        with st.columns([2,1])[0]:
            video = job.output.read_bytes()
            st.video(video)
            st.download_button("Download annotated MP4", video, "LeoGIR.mp4", "video/mp4", on_click="ignore")
    if not job.tracked:
        st.warning("No matching joints detected. Try a wider view or select Auto for the side.")
    details(row)
    a, b, c = st.columns(3)
    exists = any(item["id"] == row["id"] for item in saved)
    if a.button("Saved" if exists else "Save results", disabled=exists or not job.frames, type="primary"):
        if save_result(row):
            st.rerun()
    b.button("Restart", on_click=start, disabled=bool(s.pending))
    if c.button("New workout"):
        job.folder.cleanup()
        s.job = s.setup = None
        st.rerun()
    if exists:
        st.button("View my day", on_click=go, args=("My day",))
    else:
        st.caption("Save this set to include it in your daily report.")
    coach_panel(row)


def begin_workout(exercise, side, goal, upload, camera, eco, live, facing, kg, server_tracking):
    s.load_kg = kg
    s.setup = dict(exercise=exercise, side=side, goal=goal, upload=upload, camera=camera, eco=eco,
                   browser=live and REMOTE, facing=facing, server_tracking=server_tracking)
    start()


def setup(live):
    if s.get("review") and s.review.live == live:
        if st.button("Return to last results"):
            s.job, s.setup = s.pop("review"), s.pop("review_setup")
            st.rerun()
    if live and MOBILE:
        st.info("We recommend video analysis on phones. Record your set first to avoid live camera lag.")
        if st.button("Switch to video analysis", width="stretch", icon=":material/movie:"):
            choose_exercise(s.get("exercise", "Squat"), "Video analysis")
    upload = None
    if not live:
        if MOBILE:
            st.caption("Record one set with your phone camera. Keep your full movement in view, including the start and finish.")
        if REMOTE:
            st.caption("Your clip is uploaded to the server for analysis. Use a short recording under 120 MB.")
        upload = st.file_uploader("Upload a workout clip", type=["mp4","mov","avi","webm"])
        if not upload:
            st.info("Choose a short clip with one person in view. MP4 works best.")
            return
    group_col, exercise_col = st.columns([2,3])
    groups = ["All exercises", *GROUPS]
    group = group_col.selectbox("Muscle group", groups, index=groups.index(s.get("group", groups[0])))
    s.group = group
    choices = GROUPS.get(group, list(EXERCISES))
    previous = s.get("exercise", "Squat")
    exercise = exercise_col.selectbox("Exercise", choices, index=choices.index(previous) if previous in choices else 0)
    s.exercise = exercise
    joint, initial, target, secondary = EXERCISES[exercise]
    focus = {KNEE:"Knee", ELBOW:"Elbow", HIP:"Hip"}.get(joint, "Shoulder")
    st.html(f"""<div class="ax-angle">
        <div><small>Camera</small><b>{VIEWS[exercise]}</b></div>
        <div><small>{focus} angle</small><b>{initial}° → {target}° → {initial}°</b></div>
        </div>""")
    rule = CHECKS[exercise]
    required = ", ".join(JOINTS[i] for i in sorted(set(joint + secondary)))
    st.caption(f"Keep these points visible on one side: {required}.")
    with st.expander("What LeoGIR checks"):
        segment = " - ".join(JOINTS[i] for i in secondary)
        measure = "tilt from vertical" if len(secondary) == 2 else "angle"
        phase = f" after {rule['after']:.0%} of target travel" if rule["after"] else ""
        st.write(f"**{rule['warning']}** checks the {segment} {measure}{phase}. "
                 f"The estimated range is {rule['low']} to {rule['high']} degrees.")
        st.write(f"Reps faster than {rule['seconds']:g} seconds are flagged. "
                 "The camera estimates angles in one view. Grip, load and other joints are not scored.")
    side = st.radio("Side to track", ["Auto","Left","Right"], horizontal=True)
    if any(word in exercise.lower() for word in ("single", "one-arm", "split", "lunge", "climber", "knee drive")):
        st.caption("Select the working side. Only that side counts.")
    planned = next((p for p in s.plans.get(str(TODAY),[]) if p["exercise"]==exercise), None)
    last = next((r for r in s.saved if r["exercise"]==exercise), {})
    default_load = float(planned["kg"] if planned else last.get("kg",0))
    kg = st.number_input("Total external load (kg)", 0.0, 2000.0, default_load, step=0.5,
                         key="load"+exercise, help="Use 0 for bodyweight. Add both dumbbells together.")
    goal, camera, facing = 0, 0, "user"
    if live:
        goal = st.slider("Target reps", 1, 100, planned["reps"] if planned else 10, key="goal"+exercise)
    with st.expander("Camera & performance" if live else "Processing settings"):
        eco = st.toggle("Low CPU mode", value=True,
                        help="About 10 samples per second. Turn off for fast motion or larger exports.")
        if live and not REMOTE:
            camera = st.number_input("Camera index", 0, 10, 0)
        if live and REMOTE:
            facing = "user" if st.radio("Camera", ["Front", "Rear"], horizontal=True) == "Front" else "environment"
    server_tracking = False
    if live and REMOTE:
        server_tracking = st.toggle("Use server tracking", help="For phones that cannot run MediaPipe locally.")
        if server_tracking:
            st.caption("Small camera images are sent to LeoGIR for analysis. They are not saved to your account.")
    if live:
        st.caption("Hold the start position for three seconds. Red highlights a flagged movement.")
    else:
        clip_type = upload.type or "video/mp4"
        clip_id = upload.file_id
        upload = upload.getvalue()
        try:
            if s.get("preview_id") != clip_id:
                with st.spinner("Checking video…"):
                    s.clip_preview = clip_preview(upload)
                s.preview_id = clip_id
            frame, fps, duration = s.clip_preview
        except (ValueError, OSError, RuntimeError, OverflowError):
            st.error("Cannot read this recording. Try exporting an H.264 MP4 and upload it again.")
            return
        st.image(frame, channels="BGR", width=360)
        length = f"{duration:.1f} s · " if duration > 0 else ""
        st.caption(f"{length}{fps:.1f} fps · Annotated exports are silent.")
        if st.checkbox("Play original video"):
            st.video(upload, format=clip_type)
    if s.get("review") or s.job:
        st.caption("Starting a new set replaces the previous video. Saved statistics stay in History.")
    st.button("Open camera" if live else "Analyze video", type="primary", width="stretch",
              on_click=begin_workout, args=(exercise, side, goal, upload, camera, eco, live, facing, kg, server_tracking))


@st.cache_data(show_spinner=False)
def lion_image(compact=False):
    # Send the artwork with the sign-in page, independent of the static URL.
    png = (ROOT / "static" / ("axis-192.png" if compact else "axis-512.png")).read_bytes()
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def hero():
    lion = f'<img src="{lion_image(MOBILE)}" alt="LeoGIR lion" width="512" height="512">'
    sparks = "".join(f'<i style="--x:{(i*37)%99}%;--t:{4+i%5}s;--d:-{i*.64}s"></i>' for i in range(5 if MOBILE else 22))
    st.html(f"""
    <div class="ax-hero">
      <div class="ax-art">{lion}</div>
      <div class="ax-sparks">{sparks}</div>
      <div class="ax-copy">
        <div class="ax-kicker"><span><b>G</b>rind <b>I</b>t <b>R</b>ight</span></div>
        <div class="ax-word" role="heading" aria-level="1">LeoGIR</div>
        <div class="ax-quotes">
          <span>“Make the last rep look like the first.”</span>
          <span>“Earn the next plate with clean reps.”</span>
          <span>“Set your pace. Keep your form.”</span>
          <span>“Some days, showing up is the win.”</span>
          <span>“Finish with a rep you’re proud of.”</span>
        </div>
        <div class="ax-timer" aria-hidden="true"></div>
      </div>
    </div>

    """)


def home(saved):
    hero()
    st.html(f'<div class="ax-section"><strong>Start a set</strong><small>{len(EXERCISES)} exercises · {len(GROUPS)} groups</small></div>')
    live = ("Live workout","Train live",":material/videocam:")
    video = ("Video analysis","Analyze a video",":material/movie:")
    if MOBILE:
        st.caption("Recommended on phones · Record your set first, then upload it to avoid live camera lag.")
    actions = [video, live] if MOBILE else [live, video]
    actions.append(("AI coach","Ask the coach",":material/forum:"))
    for col, (page, label, icon) in zip(st.columns(3), actions):
        col.button(label, key="home"+page, on_click=go, args=(page,), width="stretch", icon=icon,
                   type="primary" if page == PREFERRED else "secondary")
    today = [r for r in saved if r["date"][:10]==str(TODAY)]
    plan = s.plans.get(str(TODAY), [])
    count = sum(progress(item, today) for item in plan)
    target = sum(item["sets"] for item in plan)
    summary = f"{count} of {target} planned sets" if plan else "Plan or log a set"
    a, b = st.columns(2)
    a.button("Today · "+summary, on_click=go, args=("My day",), width="stretch")
    b.button("Progress & reports", on_click=go, args=("Progress",), width="stretch")
    if saved:
        st.subheader("Last set · " + saved[0]["exercise"])
        metrics(saved[0])
    st.html('<div class="ax-section"><strong>Exercise library</strong><small>Browse by group</small></div>')
    category = st.selectbox("Group", list(GROUPS), label_visibility="collapsed")
    options = GROUPS[category]
    chosen = st.selectbox(f"{len(options)} exercises", options)
    st.caption(f"{VIEWS[chosen]} view · {EXERCISES[chosen][1]}° to {EXERCISES[chosen][2]}°")
    for col, action in zip(st.columns(2), actions[:2]):
        page = action[0]
        text = "Upload" if page == "Video analysis" else "Train"
        if col.button(f"{text} · {chosen}", width="stretch"):
            choose_exercise(chosen, page)
    if not CONFIGURED:
        features()
    st.button("User guide", on_click=go, args=("User guide",), width="stretch", icon=":material/menu_book:")
    with st.expander("Install on your phone"):
        st.write("Open the hosted link in your phone browser. In Chrome choose Install app or Add to Home screen. On iPhone, use Safari → Share → Add to Home Screen. Keep an internet connection while training.")


@st.fragment(run_every=0.5)
def speech_status():
    if s.speech and s.speech.done():
        s.voice_error = bool(s.speech.exception())
        s.speech = None
        st.rerun()


def features():
    st.html("""
    <div class="ax-intro">
      <section><b>01 &nbsp; / &nbsp; PLAN</b><h3>Set the session.</h3>
      Choose your lifts, sets and target weights. Or skip the plan and start training.</section>
      <section><b>02 &nbsp; / &nbsp; TRAIN</b><h3>Watch your form.</h3>
      Count reps live, replay a clip with joint angles, or log a set by hand.</section>
      <section><b>03 &nbsp; / &nbsp; REVIEW</b><h3>See what changed.</h3>
      Compare loads, check your pace with the coach and take home a daily PDF.</section>
    </div>""")


def account_setup():
    missing = [k for k in accounts.SETTINGS if not os.getenv(k)]
    st.caption("Sign-in is off. Supabase setup is incomplete.")
    with st.expander("Enable sign-in"):
        st.write("Run supabase.sql in your project. Add the missing keys to .streamlit/secrets.toml or .env, then restart LeoGIR.")
        st.code("\n".join(f'{key} = "..."' for key in missing), language="toml")


def user_guide():
    st.markdown((ROOT / "USER_GUIDE.md").read_text(encoding="utf-8"))


def footer():
    st.html("""
    <footer class="ax-footer">
      <span>Developed by <strong>Sahil Gurav</strong></span>
      <a href="https://www.linkedin.com/in/sahil-gurav-51a208351" target="_blank" rel="noopener noreferrer">LinkedIn</a>
      <a href="https://github.com/sahilgurav98" target="_blank" rel="noopener noreferrer">GitHub</a>
    </footer>""")


def welcome():
    hero()
    features()
    if not CONFIGURED:
        account_setup()
        return
    mode = st.radio("Account", ["Sign in","Create account"], horizontal=True, label_visibility="collapsed")
    with st.form("account"+mode, clear_on_submit=True):
        name = st.text_input("Username", max_chars=24, autocomplete="username")
        new = mode == "Create account"
        email = st.text_input("Email for verification", autocomplete="email") if new else None
        password = st.text_input("Password", type="password", autocomplete="new-password" if new else "current-password")
        if new:
            st.caption("Use 3–24 letters, digits or underscores for your username and at least 12 characters for your password.")
        else:
            remember = st.checkbox("Keep me signed in on this device", value=True,
                                   help="Turn this off on a shared device.")
        if st.form_submit_button(mode, type="primary", width="stretch"):
            try:
                s.account = accounts.authenticate(name, password, email)
            except accounts.AccountError as error:
                st.error(str(error))
                return
            if new:
                st.success("Check your email for a confirmation link. Then sign in with your username.")
            else:
                if remember:
                    s.session_key = accounts.remember(s.account)
                else:
                    s.session_key = None
                    s.clear_login = True
                st.rerun()


def logout():
    cancel_audio()
    accounts.forget(s.get("session_key"))
    failed = False
    try:
        accounts.sign_out(s.account)
    except accounts.AccountError:
        failed = True
    for job in (s.job, s.get("review")):
        if job:
            job.folder.cleanup()
    s.clear()
    s.session_key = None
    s.clear_login = True
    s.stop_browser = REMOTE
    if failed:
        s.logout_warning = True
    st.rerun()


def totals(rows):
    stats = daily_stats(rows)
    for column, label in zip(st.columns(4), ["Sets","Reps","Volume (kg)","Form (%)"]):
        value = stats[label]
        column.metric(label, "—" if value is None else f"{value:,g}", border=True)


def my_day():
    day = str(st.date_input("Session date · IST", TODAY, max_value=TODAY))
    rows = [r for r in s.saved if r["date"][:10] == day]
    plan = s.plans.get(day, [])
    totals(rows)
    if rows or plan:
        name = s.account["name"] if s.account else "Local session"
        # The same report can be reused while editing the form below.
        report_key = (day, name, rows, plan)
        if s.get("report_key") != report_key:
            s.daily_pdf = day_report(day, rows, plan, name)
            s.report_key = report_key
        st.download_button("Download daily PDF", s.daily_pdf,
                           f"LeoGIR-{day}.pdf", "application/pdf", on_click="ignore", icon=":material/download:")
    if plan:
        total = sum(p["sets"] for p in plan)
        done = sum(progress(p, rows) for p in plan)
        st.progress(done/total, f"{done} of {total} sets logged")
        for item in plan:
            name = item["exercise"]
            with st.container(border=True):
                desc, train, remove = st.columns([4,1.5,1.5])
                desc.markdown(f"**{name}** · {progress(item,rows)}/{item['sets']} sets")
                desc.caption(f"{item['reps']} reps per set · {item['kg']:g} kg")
                if train.button("Upload" if MOBILE else "Train",key="train"+name,disabled=day != str(TODAY)):
                    choose_exercise(name, PREFERRED)
                if remove.button("Remove",key="remove"+name):
                    update_plan(day, [p for p in plan if p["exercise"]!=name])
    st.subheader("Log or plan")
    action = st.radio("Action", ["Log a set","Plan exercise"], horizontal=True, label_visibility="collapsed")
    exercise = st.selectbox("Exercise",list(EXERCISES), key="day_exercise")
    target = next((p for p in plan if p["exercise"]==exercise), {})
    recent = next((r for r in s.saved if r["exercise"]==exercise),{})
    with st.form(day+action+exercise):
        left, right = st.columns(2)
        reps = left.number_input("Reps per set",1,100,target.get("reps",10))
        kg = right.number_input("Total load (kg)",0.0,2000.0,float(target.get("kg",recent.get("kg",0))),step=0.5)
        if action == "Plan exercise":
            sets = st.number_input("Target sets",1,30,target.get("sets",3))
            if st.form_submit_button("Update plan" if target else "Add to plan",type="primary"):
                item = dict(exercise=exercise, reps=reps, kg=kg, sets=sets)
                items = [item if p["exercise"]==exercise else p for p in plan] if target else plan+[item]
                update_plan(day, items)
        elif st.form_submit_button("Save set",type="primary"):
            if save_result(manual_set(day,exercise,reps,kg)):
                st.rerun()
    st.caption("Enter the combined external weight. Use 0 for bodyweight. Plan progress counts logged sets.")
    if rows:
        st.subheader("Session log")
        st.dataframe([{"Exercise":r["exercise"],"Reps":r["total"],"Load (kg)":r.get("kg",0),
                       "Source":r["mode"],"Form (%)":r["score"]} for r in rows],hide_index=True)


def trends():
    if not s.saved:
        st.info("Save a set to start your training log.")
        st.button("Log a set", on_click=go, args=("My day",))
        return
    labels = sorted({r["exercise"] for r in s.saved})
    choice = st.selectbox("Compare",["All exercises"]+labels)
    rows = [r for r in s.saved if choice=="All exercises" or r["exercise"]==choice]
    table = pd.DataFrame.from_dict(by_day(rows), orient="index")
    table.index = pd.to_datetime(table.index)
    table.index.name = "Training day"
    st.caption("Most recent training day · " + str(table.index[-1].date()))
    for column, label in zip(st.columns(3), ["Reps","Volume (kg)","Top load (kg)"]):
        latest = table[label].iloc[-1]
        delta = latest-table[label].iloc[-2] if len(table)>1 else None
        column.metric(label, f"{latest:g}", None if delta is None else f"{delta:+g}", border=True)
    if len(table)>1:
        st.caption("Change since " + str(table.index[-2].date()))
    else:
        st.caption("Log another day to compare sessions.")
    st.subheader("Training volume")
    st.bar_chart(table, y="Volume (kg)", color="#e23549", height=210)
    st.caption("Volume is total external weight × reps, summed across sets. Bodyweight contributes no external load.")
    metric = st.radio("Trend",["Reps","Top load (kg)","Form (%)"], horizontal=True)
    values = table[[metric]].dropna()
    if values.empty:
        st.info("Form scores are available for camera or video sets.")
    elif len(values)==1:
        st.bar_chart(values,color="#e23549",height=190)
    else:
        st.line_chart(values, color="#e23549",height=210)
    with st.expander("Daily totals"):
        st.dataframe(table.sort_index(ascending=False))
    st.button("Daily log & PDF", on_click=go,args=("My day",))


st.html(ROOT/"theme.css")
install_metadata()
if CONFIGURED and "session_key" not in s:
    result = login_storage("read")
    if result is None:
        st.caption("Checking saved sign-in…")
        if st.button("Continue to sign in"):
            s.session_key = None
            st.rerun()
        st.stop()
    ticket = result.get("ticket")
    try:
        s.session_key, s.account = accounts.open_ticket(ticket)
    except accounts.AccountError:
        st.warning("Could not restore your session. Retry or sign in again.")
        if st.button("Retry"):
            st.rerun()
        if st.button("Sign in again"):
            s.session_key = None
            s.clear_login = True
            st.rerun()
        st.stop()
    if ticket and not s.account:
        s.clear_login = True
    if not result["ok"]:
        s.storage_error = True

if s.get("clear_login"):
    result = login_storage("clear")
    if result is not None:
        s.clear_login = False
        s.storage_error = not result["ok"]
if s.get("storage_error"):
    st.warning("Browser storage is blocked. Allow site data to keep your sign-in after a refresh.")
if s.get("session_key") and accounts.restore(s.session_key) is not s.account:
    if not s.job or s.job.done:
        cancel_audio()
        s.clear()
        s.session_key = None
        s.expired = True
        st.rerun()
if s.pop("expired", False):
    st.info("Your session ended. Sign in again to continue.")
if s.pop("stop_browser", False):
    stop_browser()
if s.pop("logout_warning",False):
    st.warning("This tab was cleared. Supabase could not confirm token revocation.")
if not s.account and (CONFIGURED or REMOTE or any(os.getenv(k) for k in accounts.SETTINGS)):
    with st.container():
        welcome()
        with st.expander("User guide"):
            user_guide()
        footer()
    st.stop()
if "next_page" in s:
    go(s.pop("next_page"))
active = s.job is not None and not s.job.done
with st.sidebar:
    st.html('<div class="ax-brand"><img src="./app/static/axis-192.png?v=lion-2" alt="">LeoGIR</div>')
    st.radio("Workspace", ["Home","My day","Live workout","Video analysis","Progress","AI coach","History","User guide"],
             key="page", disabled=active, label_visibility="collapsed")
    st.divider()
    st.toggle("Spoken feedback", key="voice", on_change=cancel_audio)
    if s.voice and not active and st.button("Preview voice", width="stretch"):
        play("Ready for your next set? Let's go.", interrupt=True)
    if s.voice or s.speech or s.get("read_reply") or REMOTE:
        st.button("Stop voice", key="stop_sidebar", on_click=stop_voice,
                  help="Stop playback and mute automatic cues until you turn them on again.")
    if s.speech:
        speech_status()
    if s.get("voice_error"):
        st.warning("Check your installed speech voices.")
    if s.pending:
        poll_answer()
    if s.account:
        st.caption("Signed in as " + s.account["name"])
        if st.button("Sign out", disabled=active):
            logout()
        if st.button("Sync history", disabled=active):
            s.loaded = False
            s.pop("report_key", None)
    else:
        st.caption("Local mode · This PC only")
        account_setup()
    if s.account and not active and s.account["expires"] < time.time()+60:
        try:
            accounts.access(s.account)
        except accounts.AccountError as error:
            st.error(str(error))
            st.stop()
    # Write only after sign-in or token rotation, never on each camera update.
    if s.get("session_key") and s.get("stored_refresh") != s.account["refresh"]:
        ticket = accounts.make_ticket(s.session_key, s.account)
        result = login_storage("save", ticket)
        if result is not None:
            s.stored_refresh = s.account["refresh"]
            s.storage_error = not result["ok"]
            if s.storage_error:
                st.warning("Could not save sign-in on this device.")
    if not s.loaded:
        try:
            if s.account:
                s.saved, s.plans = accounts.load_log(s.account)
            else:
                s.saved, s.plans = history(), local_plans()
            s.saved.sort(key=lambda r:r["date"], reverse=True)
            s.loaded = True
        except accounts.AccountError as error:
            st.error(str(error))
            st.stop()
    saved = s.saved
    if s.get("read_reply"):
        play(s.pop("read_reply"), interrupt=True)

for item in saved:
    s.recent.setdefault(item["id"],item)
if s.page == "Home":
    home(saved)
else:
    st.title(s.page)
    if s.page == "User guide":
        user_guide()
    elif s.page == "My day":
        my_day()
    elif s.page == "Progress":
        trends()
    elif s.page in ("Live workout", "Video analysis"):
        live = s.page == "Live workout"
        if s.job and s.job.live == live:
            if s.job.done:
                results(s.job, saved)
            else:
                st.caption(f"{s.job.exercise}   /   {s.job.side} side")
                monitor()
        else:
            setup(live)
    elif not s.recent:
        st.info("Complete a workout to unlock your statistics and coaching.")
        st.button("Analyze a video" if MOBILE else "Start live workout", on_click=go, args=(PREFERRED,))
    else:
        rows = sorted(s.recent.values(), key=lambda item:item["date"], reverse=True)
        selected = st.selectbox("Workout", rows,
                   format_func=lambda r:f"{r['exercise']} · {r['date']} · {r['mode']} · {r['side']}")
        if s.page == "History":
            details(selected)
            exists = any(item["id"] == selected["id"] for item in saved)
            if st.button("Saved" if exists else "Save results", disabled=exists or not (selected["seconds"] or selected["total"])):
                if save_result(selected):
                    st.rerun()
        else:
            metrics(selected)
            coach_panel(selected)
if s.page in ("History", "AI coach"):
    st.caption("Scores cover measured angles and timing only.")

if not active:
    footer()
