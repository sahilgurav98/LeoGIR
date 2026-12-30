"""Streamlit browser integrations. Camera frames stay on the device."""
import base64
from pathlib import Path

import streamlit as st

from movement import VISIBILITY
from workout import BODY_LINKS

ROOT = Path(__file__).parent
camera = st.components.v2.component(
    "axis_camera",
    html="""<div class="camera" style="position:relative;line-height:0">
    <video muted autoplay playsinline style="width:100%;border-radius:8px"></video>
    <canvas style="position:absolute;inset:0;width:100%;height:100%"></canvas>
    <small style="position:absolute;top:18px;left:12px;color:white;background:#111;padding:14px">
    Waiting for camera…</small></div>""",
    js=(ROOT / "camera.js").read_text(encoding="utf-8"),
)

def install_metadata():
    st.html("""<script>(()=>{
  function head(tag, attr, key, value) {
    let item = document.head.querySelector(tag+'['+attr+'="'+key+'"]');
    if (!item) {
      item = document.createElement(tag);
      item.setAttribute(attr, key);
      item.setAttribute(tag === "link" ? "href" : "content", value);
      document.head.appendChild(item);
    }
  }
  head("link","rel","manifest","/app/static/manifest.json");
  head("link","rel","apple-touch-icon","/app/static/axis-192.png");
  head("meta","name","apple-mobile-web-app-capable","yes");
  head("meta","name","apple-mobile-web-app-title","LeoGIR");
  head("meta","name","theme-color","#0b0b0d");
    })()</script>""", unsafe_allow_javascript=True)


def preview(job):
    if job.paused:
        st.info("Camera paused")
        return
    result = camera(key="cam"+job.id+str(job.resume_id), on_packet_change=lambda: None,
                    data=dict(side=job.side, facing=job.facing, joint=list(job.counter.joint),
                              alignment=job.counter.alignment, warning=job.warning,
                              links=BODY_LINKS, visibility=VISIBILITY, model="/app/static/pose.task?v=lite-1",
                              interval=95 if job.eco else 55, width=480 if job.eco else 960))
    if result.get("packet"):
        process_packet(job, result.packet)


def process_packet(job, packet):
    if packet.get("error"):
        job.error = str(packet["error"])
        job.done = True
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
    st.html("<script>window.speechSynthesis?.cancel()</script>", unsafe_allow_javascript=True)


def speak_browser(text, interrupt=False):
    # Encode text so the script cannot interpret model output as markup.
    encoded = base64.b64encode(text.encode()).decode()
    st.html("""<script>(() => {
      const synth = window.speechSynthesis;
      if (!synth) return;
      if (""" + ("true" if interrupt else "false") + """) synth.cancel();
      else if (synth.speaking || synth.pending) return;
      const bytes = Uint8Array.from(atob('""" + encoded + """'), c => c.charCodeAt(0));
      const message = new SpeechSynthesisUtterance(new TextDecoder().decode(bytes));
      const english = synth.getVoices().filter(v => v.lang.startsWith('en'));
      const voice = english.find(v => /natural|enhanced|premium/i.test(v.name))
                 || english.find(v => v.lang === navigator.language) || english[0];
      if (voice) message.voice = voice;
      message.lang = voice?.lang || 'en-US';
      message.rate = 0.92;
      message.volume = 1;
      synth.speak(message);
    })()</script>""", unsafe_allow_javascript=True)
