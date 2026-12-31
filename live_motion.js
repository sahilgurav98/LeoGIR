// Browser equivalent of Workout.track and CounterState. Python supplies all thresholds.
// Keep a set in the camera component so network delays cannot slow the overlay.
function liveMotion(config) {
  const rules = config.rules;
  const required = [...new Set([...config.joint, ...(config.alignment || [])])];
  const state = {...config.initial, side:config.side, warning:"", reps:[]};
  let readySince, lastSeen, previous, active = false;
  let smooth, moving = false, ready = false, started, peak = 0, bentSince, badLine = false;
  let warningUntil = 0, previousTravel = 0;

  function angle(points, indices, offset) {
    const [a,b,c] = indices.map(i => points[i+offset]);
    const x = a[0]-b[0], y = a[1]-b[1];
    if (!c) {
      if (Math.hypot(x,y) < 5) return null;
      return Math.atan2(Math.abs(x), Math.abs(y))*180/Math.PI;
    }
    const u = c[0]-b[0], v = c[1]-b[1];
    if (Math.min(Math.hypot(x,y), Math.hypot(u,v)) < 5) return null;
    return Math.atan2(Math.abs(x*v-y*u), x*u+y*v) * 180/Math.PI;
  }

  function reset() {
    moving = badLine = false;
    bentSince = null;
    peak = 0;
    previousTravel = 0;
  }

  function count(value, aligned, now, gap) {
    if (gap > rules.maxGap) {
      reset();
      ready = false;
      smooth = null;
      state.warning = "";
    }
    if (value === null) {
      previousTravel = 0;
      bentSince = null;
      state.warning = "";
      return;
    }
    // Scale smoothing by elapsed time, just like movement.py.
    const weight = 1 - (1-rules.smoothing)**(gap/0.1);
    smooth = smooth == null ? value : smooth + weight*(value-smooth);
    const span = rules.target - rules.start;
    const travel = (smooth-rules.start)/span;
    const tolerance = rules.returnTolerance/Math.abs(span);
    const target = 1-rules.targetTolerance/Math.abs(span);
    if (now+1e-6 >= warningUntil) state.warning = "";
    if (aligned) bentSince = null;
    else if (bentSince == null) bentSince = now;
    const postureFault = bentSince != null && now-bentSince >= rules.alignmentSeconds-1e-6;
    if (postureFault) {
      state.warning = rules.check.warning;
      warningUntil = now+0.3;
    }
    if (!ready && travel > tolerance) return "Return to start ("+rules.start+" deg)";
    ready = true;
    if (!moving) {
      if (travel <= 2*tolerance) return "Ready";
      moving = true;
      if (!postureFault) state.warning = "";
      started = now-Math.min(gap,0.1);
    }
    const rawTravel = (value-rules.start)/span;
    peak = Math.max(peak, Math.min(rawTravel,previousTravel));
    previousTravel = rawTravel;
    if (postureFault) badLine = true;
    if (travel > tolerance) return peak >= target ? "Return" : "Moving";
    // Count only after returning to the start. Ignore small changes in position.
    if (peak >= rules.minTravel) {
      const issues = [];
      const duration = now-started;
      if (peak < target) issues.push("Short range");
      if (duration+1e-6 < rules.minSeconds) issues.push("Fast rep");
      if (badLine) issues.push(rules.check.warning);
      state.warning = issues[0] || "";
      warningUntil = now+rules.warningSeconds;
      state.reps.push({seconds:+duration.toFixed(2), range_pct:+(peak*100).toFixed(1), issues});
      state.total++;
    }
    reset();
    smooth = null;
    return "Ready";
  }

  return function track(points, stamp) {
    const now = stamp/1000;
    state.samples++;
    state.visible = Object.keys(points).length;
    const missing = offset => required.filter(i => !points[i+offset]);
    const right = state.side === "Right" ||
      (state.side === "Auto" && missing(1).length < missing(0).length);
    const offset = right ? 1 : 0;
    const absent = missing(offset);
    const side = right ? "Right" : "Left";
    const line = !config.alignment || absent.length ? 180 : angle(points, config.alignment, offset);
    state.angle = absent.length || line === null ? null : angle(points, config.joint, offset);
    const gap = lastSeen == null ? 0 : now-lastSeen;
    if (!active) {
      if (gap > rules.maxGap) readySince = null;
      if (state.angle !== null) {
        readySince ??= now;
        const remaining = Math.ceil(rules.countdown-(now-readySince));
        active = remaining <= 0;
        if (active) state.side = side;
        state.status = active ? "Ready" : "Starting in "+remaining;
      }
    } else {
      state.elapsed += now-previous;
      state.frames++;
      if (state.angle !== null) state.tracked++;
      const travel = (state.angle-rules.start)/(rules.target-rules.start);
      const check = rules.check;
      const aligned = (check.after > 0 && travel < check.after) ||
                      (line >= check.low && line <= check.high);
      state.status = count(state.angle, aligned, now, gap);
    }
    if (state.angle !== null) lastSeen = now;
    else if (!state.visible) state.status = "No pose - step back into view";
    else if (absent.length) state.status = "Show "+side.toLowerCase()+" "+absent.map(i=>rules.names[i]).join(", ");
    else state.status = "Turn sideways to separate joints";
    previous = now;
    return state;
  };
}
