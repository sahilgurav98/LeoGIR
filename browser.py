"""Streamlit browser integrations. On-device tracking by default."""
import base64
from pathlib import Path

import streamlit as st

from movement import VISIBILITY
from workout import BODY_LINKS, MODEL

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
    js=(ROOT / "camera.js").read_text(encoding="utf-8"),
)

def install_metadata():
    st.html("""<script>(()=>{
  function head(tag, attr, key, value) {
    let item = document.head.querySelector(tag+'['+attr+'="'+key+'"]');
    if (!item) {
      item = document.createElement(tag);
      item.setAttribute(attr, key);
      item.setAttribute(tag === "link" ? "href" : "content", tag === "link" ? new URL(value, location.href).href : value);
      document.head.appendChild(item);
    }
  }
  head("link","rel","manifest","./app/static/manifest.json");
  head("link","rel","apple-touch-icon","./app/static/axis-192.png");
  head("meta","name","apple-mobile-web-app-capable","yes");
  head("meta","name","apple-mobile-web-app-title","LeoGIR");
  head("meta","name","theme-color","#0b0b0d");
    })()</script>""", unsafe_allow_javascript=True)


def preview(job):
    if job.paused:
        st.info("Camera paused")
        return
    # Only send the model through Streamlit if the static route failed.
    weights = None
    if job.send_model:
        weights = base64.b64encode(MODEL.read_bytes()).decode("ascii")
        job.send_model = False
        job.model_sent = True
    result = camera(key="cam"+job.id+str(job.resume_id), on_packet_change=lambda: None,
                    data=dict(side=job.side, facing=job.facing, joint=list(job.counter.joint),
                              alignment=job.counter.alignment, warning=job.warning,
                              links=BODY_LINKS, visibility=VISIBILITY, model="./app/static/pose.task?v=lite-2",
                              size=MODEL.stat().st_size if MODEL.exists() else 0, weights=weights,
                              server=job.server_tracking, points=job.server_points, ack=job.last_sample,
                              interval=95 if job.eco else 55, width=480 if job.eco else 960))
    if result.get("packet"):
        process_packet(job, result.packet)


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
    for stamp, raw in packet.get("samples", []):
        if job.last_sample is not None and stamp <= job.last_sample:
            continue
        job.last_sample = stamp
        points = {int(i): (int(x), int(y)) for i, (x,y) in raw.items()}
        job.track(points, stamp/1000)
        if len(job.counter.reps) >= job.goal:
            job.done = True
            break


def stop_browser():
    st.html("<script>clearTimeout(window.leoVoiceTimer); window.speechSynthesis?.cancel()</script>",
            unsafe_allow_javascript=True)


def speak_browser(text, interrupt=False, preference="Auto"):
    # Encode text so the script cannot interpret model output as markup.
    encoded = base64.b64encode(text.encode()).decode()
    choice = preference if preference in ("Male", "Female") else "Auto"
    st.html(r"""<script>(() => {
      const synth = window.speechSynthesis;
      if (!synth) return;
      clearTimeout(window.leoVoiceTimer);
      if (""" + ("true" if interrupt else "false") + """) synth.cancel();
      else if (synth.speaking || synth.pending) return;
      const preference = '""" + choice + r"""';
      const bytes = Uint8Array.from(atob('""" + encoded + r"""'), c => c.charCodeAt(0));
      // Browsers expose voice names without a standard gender field.
      const names = {
        Male: /\b(male|david|mark|guy|ryan|george|ravi|prabhat|andrew|brian|daniel|alex|fred|james|aaron|oliver|arthur|rishi|lee)\b/i,
        Female: /\b(female|zira|hazel|aria|jenny|sonia|heera|neerja|ava|emma|samantha|victoria|karen|moira|tessa|veena|susan|allison|serena)\b/i
      };
      function speak() {
        const english = synth.getVoices().filter(v => /^en([-_]|$)/i.test(v.lang));
        const matches = english.filter(v => names[preference]?.test(v.name));
        const voices = matches.length ? matches : english;
        const voice = voices.find(v => /natural|enhanced|premium/i.test(v.name))
                   || voices.find(v => v.lang === navigator.language) || voices[0];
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
