export default function ({parentElement, data, setStateValue}) {
  const root = parentElement.querySelector(".camera");
  // The component stays mounted while Streamlit sends new form checks.
  root.feedback = data;
  if (root.receive && data.weights) root.receive(data.weights);
  if (root.running) return root.cleanup;
  root.running = true;
  const video = root.querySelector("video");
  const canvas = root.querySelector("canvas");
  const note = root.querySelector("small");
  const ctx = canvas.getContext("2d");
  let stream, model, timer, closed = false;
  let last = -Infinity, sent = -Infinity, lastVideoTime = -1;
  let worker, busy = false, workerTimer, interval = data.interval;
  let edge = data.eco ? 384 : 640;
  const track = data.server ? null : liveMotion(data);
  let previousWarning = "", previousTotal = data.initial.total;
  const button = root.querySelector("button");
  const sample = document.createElement("canvas");
  const small = sample.getContext("2d", {alpha:false});
  const version = "@mediapipe/tasks-vision@0.10.22-rc.20250304";
  const hosts = ["https://cdn.jsdelivr.net/npm/", "https://unpkg.com/"];
  let pending = null, backupWeights = null;
  root.cleanup = () => setTimeout(() => { if (!root.isConnected) release(); }, 0);

  function release() {
    closed = true;
    button.onclick = null;
    root.receive = null;
    cancelAnimationFrame(timer);
    clearTimeout(workerTimer);
    worker?.terminate();
    worker = null;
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

  // Use one small analysis canvas. The native video preview runs independently.
  function update(now) {
    if (!root.isConnected) return release();
    if (closed) return;
    timer = requestAnimationFrame(update);
    if (busy || video.readyState < 2 || now-last < interval || lastVideoTime === video.currentTime) return;
    lastVideoTime = video.currentTime;
    last = now;
    const scale = Math.min(1, edge / Math.max(video.videoWidth,video.videoHeight));
    const w = Math.round(video.videoWidth*scale), h = Math.round(video.videoHeight*scale);
    if (!w || !h) return;
    if (sample.width !== w || sample.height !== h) {
      sample.width = w;
      sample.height = h;
    }
    try {
      if (data.server) {
        if (pending !== null && root.feedback.ack !== pending && now-sent < 2000) return;
        const points = {};
        for (const [i,[x,y]] of Object.entries(root.feedback.points)) {
          points[i] = [Math.round(x*w), Math.round(y*h)];
        }
        draw(points,w,h,root.feedback);
        small.drawImage(video,0,0,w,h);
        const jpeg = sample.toDataURL("image/jpeg",0.7).split(",")[1];
        pending = Math.round(now);
        sent = now;
        setStateValue("packet", {jpeg,stamp:pending});
        return;
      }
      small.drawImage(video,0,0,w,h);
      if (worker) {
        busy = true;
        sendFrame(now,w,h);
      } else {
        const pose = model.detectForVideo(sample, now).landmarks[0] || [];
        finishFrame(pose,now,w,h);
      }
    } catch { fail("MediaPipe tracking stopped. Retry or upload a recording."); }
  }

  async function sendFrame(now,w,h) {
    try {
      const frame = await createImageBitmap(sample);
      if (closed || !worker) return frame.close();
      worker.postMessage({frame,now,w,h},[frame]);
      workerTimer = setTimeout(recover, 5000);
    } catch { recover(); }
  }

  function finishFrame(pose,now,w,h) {
    if (closed) return;
    busy = false;
    // Drop work when inference slows down. Never queue old camera frames.
    const cost = performance.now()-now;
    interval = Math.max(data.interval, Math.min(200, cost*(worker ? 1.1 : 1.8)));
    if (cost > 120) edge = 320;
    const points = {};
    pose.forEach((p,i) => {
      if (p.visibility >= data.visibility && p.x >= 0 && p.x < 1 && p.y >= 0 && p.y < 1)
        points[i] = [Math.round(p.x*w),Math.round(p.y*h)];
    });
    const state = track(points,now);
    draw(points,w,h,state);
    note.hidden = Boolean(state.warning);
    const reading = state.angle === null ? state.status : Math.round(state.angle)+"°";
    note.textContent = state.total+" / "+data.goal+" reps  ·  "+
      (state.status.startsWith("Starting") ? state.status : reading);
    const changed = previousTotal !== state.total || previousWarning !== state.warning;
    if (changed || now-sent >= 750) {
      // Resend unacknowledged reps if Streamlit combines two UI updates.
      const first = Math.max(0,root.feedback.initial.total-data.initial.total);
      setStateValue("packet", {stats:{...state,reps:state.reps.slice(first)}});
      previousTotal = state.total;
      previousWarning = state.warning;
      sent = now;
    }
    if (state.total >= data.goal) release();
  }

  function draw(points,w,h,feedback) {
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    ctx.clearRect(0,0,w,h);
    const offset = feedback.side === "Right" || (feedback.side === "Auto" &&
      data.joint.some(i => !points[i]) && data.joint.every(i => points[i+1])) ? 1 : 0;
    const joint = data.joint.map(i => i+offset);
    const flagged = feedback.warning === data.rules.check.warning ? data.alignment : data.joint;
    const red = feedback.warning && flagged && flagged.every(i=>points[i+offset]);
    const highlight = red ? flagged.map(i=>i+offset) : [];
    if (red) {
      ctx.strokeStyle = "#ff243e";
      ctx.lineWidth = Math.max(8, w/55);
      ctx.fillStyle = "#ac0b24";
      ctx.fillRect(0,0,w,Math.max(34,w/14));
      ctx.strokeRect(0,0,w,h);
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
  }

  async function timeout(task, ms) {
    let id;
    try {
      const limit = new Promise((_,reject) => {
        id = setTimeout(() => reject(new Error("Timed out")), ms);
      });
      return await Promise.race([task,limit]);
    } finally {
      clearTimeout(id);
    }
  }

  async function weights() {
    if (backupWeights) return backupWeights;
    note.textContent = "Loading Pose Lite…";
    try {
      // Community Cloud mounts the inner app below the public site root.
      const url = new URL(data.model, window.location.href);
      const response = await timeout(fetch(url, {cache:"force-cache"}), 12000);
      if (!response.ok) throw new Error("Missing model");
      const bytes = new Uint8Array(await timeout(response.arrayBuffer(), 15000));
      if (bytes.length === data.size && bytes[2] === 80 && bytes[3] === 75) return bytes;
    } catch { /* Use the Streamlit connection below. */ }
    if (closed) return;
    note.textContent = "Receiving Pose Lite from the app…";
    const result = new Promise(resolve => { root.receive = resolve; });
    setStateValue("packet", {needModel:true});
    const encoded = await timeout(result, 25000);
    root.receive = null;
    const binary = atob(encoded);
    const bytes = new Uint8Array(binary.length);
    for (let i=0; i<bytes.length; i++) bytes[i] = binary.charCodeAt(i);
    backupWeights = bytes;
    return bytes;
  }

  // This function also runs in a classic worker, where MediaPipe can import its WASM loader.
  async function createPose(library, bytes, gpu) {
    const vision = await import(library+"/vision_bundle.mjs");
    const files = await vision.FilesetResolver.forVisionTasks(library+"/wasm");
    const options = {baseOptions:{modelAssetBuffer:bytes,delegate:"CPU"}, runningMode:"VIDEO", numPoses:1};
    if (gpu) {
      try {
        return await vision.PoseLandmarker.createFromOptions(files,{
          ...options, baseOptions:{modelAssetBuffer:bytes,delegate:"GPU"}
        });
      } catch { /* WebGL can be disabled on mobile. Keep the CPU path available. */ }
    }
    return vision.PoseLandmarker.createFromOptions(files,options);
  }

  function poseWorker() {
    let detector;
    self.onmessage = async ({data}) => {
      const {frame,now,w,h} = data;
      try {
        if (!frame) {
          detector = await createPose(data.library,data.bytes,true);
          self.postMessage({ready:true});
          return;
        }
        const pose = detector.detectForVideo(frame,now).landmarks[0] || [];
        self.postMessage({pose,now,w,h});
      } catch { self.postMessage({error:true}); }
      finally { frame?.close(); }
    };
  }

  async function startWorker(bytes) {
    const source = createPose.toString()+";("+poseWorker.toString()+")()";
    const url = URL.createObjectURL(new Blob([source],{type:"text/javascript"}));
    try { worker = new Worker(url); }
    finally { URL.revokeObjectURL(url); }
    await timeout(new Promise((resolve,reject) => {
      worker.onerror = reject;
      worker.onmessage = e => e.data.ready ? resolve() : reject();
      worker.postMessage({library:hosts[0]+version,bytes});
    }), 18000);
    if (closed) return;
    worker.onerror = recover;
    worker.onmessage = ({data}) => {
      clearTimeout(workerTimer);
      if (data.error) return recover();
      finishFrame(data.pose,data.now,data.w,data.h);
    };
  }

  async function recover() {
    if (!worker || closed) return;
    worker.terminate();
    worker = null;
    clearTimeout(workerTimer);
    busy = true;
    note.hidden = false;
    note.textContent = "Switching to CPU tracking…";
    try {
      model = await loadPose(false);
      if (closed) return release();
      busy = false;
    } catch { fail("MediaPipe stopped. Retry or use server tracking."); }
  }

  async function loadPose(useWorker=true) {
    const bytes = await weights();
    if (closed) return;
    note.textContent = "Starting pose tracking…";
    if (useWorker && window.Worker && window.OffscreenCanvas && window.createImageBitmap) {
      try {
        await startWorker(bytes);
        return;
      } catch {
        worker?.terminate();
        worker = null;
      }
    }
    for (const host of hosts) {
      if (closed) return;
      const task = createPose(host+version,bytes,false);
      try {
        return await timeout(task,25000);
      } catch {
        task.then(late => late.close()).catch(()=>{});
      }
    }
    throw new Error("pose initialization");
  }

  async function play() {
    button.hidden = true;
    try {
      await timeout(video.play(), 10000);
    } catch {
      if (closed) return;
      note.textContent = "Tap to start the camera preview.";
      button.hidden = false;
      button.textContent = "Start preview";
      button.onclick = play;
      return;
    }
    if (closed) return;
    if (!data.server) {
      try { model = await loadPose(); }
      catch (error) {
        const stage = root.receive ? "model transfer" : error.message;
        return fail("MediaPipe failed during " + stage + ". Retry or use server tracking.");
      }
    }
    if (closed || !root.isConnected) return release();
    note.hidden = true;
    timer = requestAnimationFrame(update);
  }

  async function open() {
    button.hidden = true;
    note.textContent = "Allow camera access in your browser.";
    const devices = navigator.mediaDevices;
    if (!devices?.getUserMedia) return fail("Open the HTTPS app directly in Chrome or Safari.");
    if (document.featurePolicy?.allowsFeature("camera") === false)
      return fail("This page blocks camera access. Open LeoGIR directly in a browser tab.");
    try {
      try {
        stream = await devices.getUserMedia({audio:false,video:{
          facingMode:{ideal:data.facing},width:{ideal:data.width},frameRate:{ideal:24,max:30}
        }});
      } catch (error) {
        if (closed || ["NotAllowedError","SecurityError"].includes(error.name)) throw error;
        stream = await devices.getUserMedia({audio:false, video:true});
      }
    } catch (error) {
      const messages = {
        NotAllowedError:"Allow camera access for this site and your browser in system privacy settings, then retry.",
        SecurityError:"Camera access is disabled. Open LeoGIR directly in Chrome or Safari.",
        NotFoundError:"No camera detected. Connect or enable a camera and retry.",
        NotReadableError:"Camera could not start. Check the privacy shutter, Windows camera settings and other camera tabs.",
        AbortError:"The camera stopped during startup. Retry to reconnect."
      };
      return fail(messages[error.name] || "Camera startup failed ("+error.name+"). Retry or upload a clip.");
    }
    if (closed || !root.isConnected) return release();
    stream.getVideoTracks()[0].onended = () => fail("Camera disconnected. Retry to reconnect.");
    video.muted = true;
    video.playsInline = true;
    video.srcObject = stream;
    await play();
  }

  window.addEventListener("pagehide",release);
  button.onclick = open;
  // Some mobile browsers require a tap inside the camera component.
  async function prepare() {
    let allowed = false;
    try { allowed = (await navigator.permissions.query({name:"camera"})).state === "granted"; }
    catch { /* Ask on tap where permission queries are unavailable. */ }
    if (closed) return;
    if (allowed) return open();
    note.textContent = "Tap to allow camera access.";
    button.hidden = false;
  }
  prepare();
  return root.cleanup;
}
