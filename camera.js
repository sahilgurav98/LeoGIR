export default function ({parentElement, data, setStateValue}) {
  const root = parentElement.querySelector(".camera");
  // The component stays mounted while Streamlit sends new form checks.
  root.feedback = data;
  if (root.running) return;
  root.running = true;
  const video = root.querySelector("video");
  const canvas = root.querySelector("canvas");
  const note = root.querySelector("small");
  const ctx = canvas.getContext("2d");
  let stream, model, timer, closed = false;
  let last = -Infinity, sent = 0, samples = [];
  const library = "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.22-rc.20250304";

  function release() {
    closed = true;
    cancelAnimationFrame(timer);
    stream?.getTracks().forEach(track => track.stop());
    model?.close();
    model = null;
    video.srcObject = null;
    window.removeEventListener("pagehide", release);
  }

  function fail(message) {
    if (!closed) setStateValue("packet", {error:message});
    release();
  }

  function update(now) {
    if (!root.isConnected) return release();
    if (closed) return;
    timer = requestAnimationFrame(update);
    if (video.readyState < 2 || now-last < data.interval) return;
    last = now;
    try {
      const pose = model.detectForVideo(video, now).landmarks[0] || [];
      const w = video.videoWidth, h = video.videoHeight;
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
      }
      ctx.clearRect(0,0,w,h);
      const points = {};
      pose.forEach((p,i) => {
        if (p.visibility >= data.visibility && p.x >= 0 && p.x < 1 && p.y >= 0 && p.y < 1)
          points[i] = [Math.round(p.x*w),Math.round(p.y*h)];
      });
      const feedback = root.feedback;
      const offset = feedback.side === "Right" || (feedback.side === "Auto" &&
        data.joint.some(i => !points[i]) && data.joint.every(i => points[i+1])) ? 1 : 0;
      const joint = data.joint.map(i => i+offset);
      const flagged = feedback.warning === "Hip alignment" ? data.alignment : data.joint;
      const red = feedback.warning && flagged && flagged.every(i=>points[i+offset]);
      const highlight = red ? flagged.map(i=>i+offset) : [];
      if (red) {
        ctx.strokeStyle = "#ff243e";
        ctx.lineWidth = Math.max(8, w/55);
        ctx.strokeRect(0,0,w,h);
        ctx.fillStyle = "#ac0b24";
        ctx.fillRect(0,0,w,Math.max(34,w/14));
        ctx.fillStyle = "white";
        ctx.font = "bold " + Math.max(16,w/26) + "px sans-serif";
        ctx.fillText(feedback.warning,12,Math.max(23,w/20));
      }
      ctx.lineCap = "round";
      ctx.lineWidth = Math.max(3,w/180);
      for (const [a,b] of data.links) {
        if (!points[a] || !points[b]) continue;
        ctx.strokeStyle = joint.includes(a) && joint.includes(b) ? "#32dfff" : "#54efa2";
        if (highlight.includes(a) && highlight.includes(b)) ctx.strokeStyle = "#ff243e";
        ctx.beginPath();
        ctx.moveTo(...points[a]);
        ctx.lineTo(...points[b]);
        ctx.stroke();
      }
      for (const [i,point] of Object.entries(points)) {
        if (+i > 0 && +i < 11) continue;
        ctx.fillStyle = joint.includes(+i) ? "#fff" : "#54efa2";
        if (highlight.includes(+i)) ctx.fillStyle = "#ff243e";
        ctx.beginPath();
        ctx.arc(...point,Math.max(4,w/128),0,Math.PI*2);
        ctx.fill();
      }
      // A rolling second covers network jitter. Python ignores repeated timestamps.
      samples.push([Math.round(now),points]);
      samples = samples.filter(([t]) => t > now-1200);
      if (now-sent >= 300) {
        setStateValue("packet", {samples});
        sent = now;
      }
    } catch { fail("Tracking stopped. Retry or upload a recording."); }
  }

  async function open() {
    if (!navigator.mediaDevices?.getUserMedia) return fail("Open LeoGIR over HTTPS to use the camera.");
    try {
      stream = await navigator.mediaDevices.getUserMedia({audio:false,video:{
        facingMode:{ideal:data.facing},width:{ideal:data.width},frameRate:{ideal:20}
      }});
      if (closed) return release();
      video.srcObject = stream;
      await video.play();
      stream.getVideoTracks()[0].onended = () => fail("Camera disconnected. Retry to reconnect.");
    } catch { return fail("Camera blocked or busy. Allow camera access and retry."); }
    try {
      note.textContent = "Loading pose tracking…";
      const {FilesetResolver,PoseLandmarker} = await import(library+"/vision_bundle.mjs");
      const files = await FilesetResolver.forVisionTasks(library+"/wasm");
      if (closed) return;
      const response = await fetch(data.model, {cache:"force-cache"});
      if (!response.ok) throw new Error("Pose model unavailable");
      const weights = new Uint8Array(await response.arrayBuffer());
      if (closed) return;
      model = await PoseLandmarker.createFromOptions(files,{
        baseOptions:{modelAssetBuffer:weights}, runningMode:"VIDEO", numPoses:1
      });
      if (closed) return release();
      note.hidden = true;
      timer = requestAnimationFrame(update);
    } catch { fail("Could not load MediaPipe. Check the connection or upload a video."); }
  }
  window.addEventListener("pagehide",release);
  open();
  return () => {
    // Streamlit may render again with the same mounted camera.
    setTimeout(() => { if (!root.isConnected) release(); },0);
  };
}
