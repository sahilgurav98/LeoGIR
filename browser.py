"""Streamlit browser integrations. On-device tracking by default."""
import base64
from pathlib import Path

import streamlit as st

import movement
from movement import VISIBILITY
from workout import BODY_LINKS, COUNTDOWN, JOINTS, MODEL

ROOT = Path(__file__).parent
camera = st.components.v2.component(
    "axis_camera",
    html="""<div class="camera" style="position:relative;line-height:0">
    <video muted autoplay playsinline style="width:100%;border-radius:8px"></video>
    <canvas style="position:absolute;inset:0;width:100%;height:100%"></canvas>
    <small style="position:absolute;line-height:1.4;top:18px;left:12px;color:white;background:#111;padding:14px">
    Waiting for camera…</small>
    <button type="button" style="position:absolute;left:12px;bottom:12px;border:0;border-radius:8px;padding:12px;background:#df2638;color:white" hidden>Enable camera</button>
    </div>""",
    js="\n".join((ROOT / file).read_text(encoding="utf-8") for file in ("live_motion.js", "camera.js")),
)

# Streamlit Cloud can filter cookies from the initial WebSocket request.
# Read and verify writes in the same browser origin that runs the app.
session_storage = st.components.v2.component(
    "leo_session",
    html='<span hidden></span>',
    js="""export default function({parentElement, data, setStateValue}) {
      const marker = parentElement.querySelector("span");
      if (marker.done === data.action) return;
      marker.done = data.action;
      const key = "leogir.login.v1";
      try {
        if (!window.isSecureContext) throw new Error();
        if (data.action === "save") localStorage.setItem(key, data.ticket);
        if (data.action === "clear") localStorage.removeItem(key);
        const stored = localStorage.getItem(key) || "";
        if (data.action !== "read" && stored !== data.ticket) throw new Error();
        setStateValue("result", {ok:true, ticket:data.action === "read" ? stored : ""});
      } catch {
        setStateValue("result", {ok:false});
      }
    }""",
)


def login_storage(action, ticket=""):
    result = session_storage(key="login_" + action, data=dict(action=action, ticket=ticket),
                             on_result_change=lambda: None)
    return result.get("result")


def install_metadata():
    st.html("""<script>(()=>{
  const assets = new URL("./app/static/", location.href);
  function install(doc) {
    function set(tag, key, value) {
      const attr = tag === "link" ? "rel" : "name";
      const field = tag === "link" ? "href" : "content";
      const selector = tag+'['+attr+'="'+key+'"]';
      const item = doc.head.querySelector(selector) || doc.createElement(tag);
      item.setAttribute(attr, key);
      if (item.getAttribute(field) !== value) item.setAttribute(field, value);
      if (!item.isConnected) doc.head.appendChild(item);
    }
    const lion = new URL("axis-192.png?v=lion-2", assets).href;
    set("link","manifest",new URL("manifest.json?v=lion-2", assets).href);
    set("link","apple-touch-icon",lion);
    set("link","icon",lion);
    set("meta","application-name","LeoGIR");
    set("meta","apple-mobile-web-app-title","LeoGIR");
    set("meta","apple-mobile-web-app-capable","yes");
    set("meta","mobile-web-app-capable","yes");
    set("meta","theme-color","#0b0b0d");
  }
  install(document);
  // Community Cloud wraps the app. Phones install the outer page.
  if (window.top !== window && location.pathname.startsWith("/~/+/")) {
    try {
      install(window.top.document);
    } catch { /* Cross-origin embeds control their own install metadata. */ }
  }
    })()</script>""", unsafe_allow_javascript=True)


def preview(job):
    if job.paused:
        st.info("Camera paused")
        return
    # Read incoming state before rendering so the same response acknowledges the frame.
    key = "cam" + job.id + str(job.resume_id)
    packet = (st.session_state.get(key) or {}).get("packet")
    if packet:
        process_packet(job, packet)
    if job.done:
        return
    # Only send the model through Streamlit if the static route failed.
    weights = None
    if job.send_model:
        weights = base64.b64encode(MODEL.read_bytes()).decode("ascii")
        job.send_model = False
        job.model_sent = True
    rules = dict(start=job.counter.start, target=job.counter.target, names=JOINTS,
                 countdown=COUNTDOWN, minAlignment=movement.MIN_ALIGNMENT, maxGap=movement.MAX_GAP,
                 smoothing=movement.SMOOTHING, minSeconds=movement.MIN_SECONDS,
                 alignmentSeconds=movement.ALIGNMENT_SECONDS, minTravel=movement.MIN_TRAVEL,
                 targetTolerance=movement.TARGET_TOLERANCE, returnTolerance=movement.RETURN_TOLERANCE,
                 warningSeconds=movement.WARNING_SECONDS)
    initial = dict(total=len(job.counter.reps), elapsed=job.elapsed, samples=job.samples,
                   frames=job.frames, tracked=job.tracked)
    camera(key=key, on_packet_change=lambda: None,
           data=dict(side=job.side, facing=job.facing, joint=list(job.counter.joint),
                     alignment=job.counter.alignment, warning=job.warning, goal=job.goal,
                     rules=rules, initial=initial, eco=job.eco,
                     links=BODY_LINKS, visibility=VISIBILITY, model="./app/static/pose.task?v=lite-2",
                     size=MODEL.stat().st_size if MODEL.exists() else 0, weights=weights,
                     server=job.server_tracking, points=job.server_points, ack=job.last_sample,
                     interval=100 if job.eco else 65, width=480 if job.eco else 960))


def process_packet(job, packet):
    if job.done or job.paused:
        return
    if packet.get("needModel"):
        if MODEL.is_file():
            job.send_model = not job.model_sent
        else:
            job.error = "Missing static/pose.task in the deployment."
            job.done = True
        return
    if packet.get("error"):
        job.error = str(packet["error"])
        job.done = True
        job.close_detector()
        return
    if job.server_tracking:
        stamp = packet.get("stamp")
        if not packet.get("jpeg") or (job.last_sample is not None and stamp <= job.last_sample):
            return
        job.last_sample = stamp
        try:
            job.server_sample(packet["jpeg"], stamp)
            job.done = len(job.counter.reps) >= job.goal
        except Exception as exc:
            job.error = f"Server tracking failed ({type(exc).__name__}). Retry or upload a clip."
            job.done = True
        if job.done:
            job.close_detector()
        return
    stats = packet.get("stats")
    if not stats or stats["samples"] <= job.samples:
        return
    # Counts are cumulative. Append only the unseen tail after retries or a pause.
    new_count = stats["total"] - len(job.counter.reps)
    if not 0 <= new_count <= len(stats["reps"]) or stats["total"] > job.goal:
        return
    if new_count:
        job.counter.reps.extend(stats["reps"][-new_count:])
    for field in ("elapsed", "samples", "frames", "tracked", "visible", "angle", "side", "status", "warning"):
        setattr(job, field, stats[field])
    job.done = len(job.counter.reps) >= job.goal


def stop_browser():
    st.html("<script>clearTimeout(window.leoVoiceTimer); window.speechSynthesis?.cancel()</script>",
            unsafe_allow_javascript=True)


def speak_browser(text, interrupt=False):
    # Encode text so the script cannot interpret model output as markup.
    encoded = base64.b64encode(text.encode()).decode()
    st.html(r"""<script>(() => {
      const synth = window.speechSynthesis;
      if (!synth) return;
      clearTimeout(window.leoVoiceTimer);
      if (""" + ("true" if interrupt else "false") + """) synth.cancel();
      else if (synth.speaking || synth.pending) return;
      const bytes = Uint8Array.from(atob('""" + encoded + r"""'), c => c.charCodeAt(0));
      function speak() {
        const english = synth.getVoices().filter(v => /^en([-_]|$)/i.test(v.lang));
        const voice = english.find(v => v.default) ||
                      english.find(v => v.lang === navigator.language) || english[0];
        const message = new SpeechSynthesisUtterance(new TextDecoder().decode(bytes));
        if (voice) message.voice = voice;
        message.lang = voice?.lang || 'en-US';
        message.rate = 0.92;
        message.volume = 1;
        synth.speak(message);
      }
      // Some phones populate the voice list just after the first request.
      if (synth.getVoices().length) speak();
      else window.leoVoiceTimer = setTimeout(speak, 350);
    })()</script>""", unsafe_allow_javascript=True)
