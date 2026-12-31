# LeoGIR · A guide to the code

Start with one squat. The camera supplies images, MediaPipe estimates joint positions, and Python decides whether a motion qualifies as an attempt. The coach reads the resulting numbers. Changing the AI provider cannot change the count.

## 1. File map

| File | Responsibility | Start reading at |
| --- | --- | --- |
| app.py | Streamlit pages, session state, buttons, reports and background task polling | setup, monitor, results |
| browser.py | Browser components, manifest, packet decoding and speech | install_metadata, preview, process_packet |
| accounts.py | Supabase signup, username lookup, session refresh and private storage | authenticate, load_log, save_set, save_plan |
| journal.py | Manual set records, daily totals, plan progress and PDF layout | daily_stats, by_day, day_report |
| workout.py | Camera and clip input, model cache, landmark filtering, overlays and H.264 export | Workout.run, Workout.process |
| movement.py | Exercise presets, angle math, movement state and statistics | EXERCISES, CounterState.update |
| coach.py | SQLite history, read-only statistics tools, local feedback, Groq and Windows speech | history, answer, speak |
| test_axis.py | Repeatable checks with fake inputs, a generated clip and temporary database | Tests |

```mermaid
flowchart TD
  UI[Streamlit session] --> W[Workout worker]
  W --> P[MediaPipe landmarks]
  P --> M[Joint angles and counter]
  M --> W
  W --> F[Annotated frame or MP4]
  W --> S[Summary]
  S --> UI
  UI -->|Save| DB[(Supabase or local SQLite)]
  DB -->|History| UI
  UI -->|Question and selected set| C[Coach]
  C -->|Text| UI
  UI -->|Optional playback| V[Windows speech]
```

## 2. Follow one frame

### Hosted live workouts

The browser path runs on Linux deployments and on remote clients. AXIS_BROWSER=1 forces this path for local development. camera.js opens the selected device camera with getUserMedia and draws MediaPipe landmarks over the video. The preview runs separately from pose sampling. camera.js tries a Web Worker with GPU acceleration and then CPU tracking, with a main-thread CPU fallback. Only one camera frame can be in flight. Low CPU mode samples a 384-pixel image at most ten times per second and reduces it to 320 pixels after a slow detection.

live_motion.js calculates angles and counts attempts on the device. browser.py supplies thresholds from movement.py and restores totals after a pause. The camera updates the overlay immediately, sends summary snapshots about every 750 ms and pushes new reps and warning changes immediately. process_packet ignores old sample counts and appends only unseen reps. Raw landmarks stay on the device. The browser counter mirrors the Python counter for uploads and server tracking. When changing the movement algorithm, update both and run the parity test in test_axis.py.

Pausing unmounts the camera and discards an unfinished movement. Resume initializes a fresh camera and countdown.

With explicit server tracking enabled, camera.js skips the browser runtime. It downsizes a frame to at most 384 pixels on its longer edge and sends it to browser.py. Workout.server_sample decodes it, runs the bundled detector and passes the same pixel coordinates to Workout.track. The browser scales normalized coordinates back onto the preview. It waits for the previous timestamp to be acknowledged before sending another sample, with a two-second timeout for lost updates. Pause and Finish close the detector.

```mermaid
flowchart TD
    Camera[Browser video] --> Lite[Pose Lite on device]
    Camera -->|Opt-in JPEG| Remote[Server Pose Lite]
    Remote -->|Normalized points| Overlay[Canvas overlay]
    Remote --> Track
    Lite --> Overlay
    Lite --> Local[Browser counter]
    Local -->|Summary updates| Summary[Streamlit summary]
    Track[Workout.track] --> Counter[Python counter]
    Counter --> Summary
    Summary -->|Save| Device[Supabase with row-level security]
```

theme.css defines typography, motion, mobile layout and the reduced-motion fallback. static/lion.png is the hero image. The icon exports also brand the PDF and installed app. The static folder contains the app manifest and icons. Streamlit serves them using .streamlit/config.toml. Phone installation still needs a connection to Streamlit.

### Local camera and uploaded clips

1. The Start button creates one Workout. Streamlit keeps the object in session state. A worker opens the local webcam with OpenCV or decodes a temporary upload with PyAV. Before analysis, PyAV reads one frame to check the file. Phone rotation metadata is applied to both preview and export.
2. Low CPU mode limits the long edge to 480 pixels and samples about 10 frames per second. For example, a 30 FPS clip uses every third frame and exports at 10 FPS. The counter uses the source timeline. Turning this mode off allows up to 60 samples per second and a 960-pixel long edge. Timestamps come from the video when available so variable frame rates preserve timing. OpenCV converts BGR to RGB for MediaPipe.
3. Pose Landmarker Lite runs in VIDEO mode with increasing timestamps. It can track a person across frames. The server reads static/pose.task from the deployment. The browser resolves ./app/static/pose.task relative to the inner Streamlit page. If validation fails it requests the model through the component connection once per camera start. The app caches model bytes and creates one tracker per workout to keep tracking history separate. The tracker closes when the job ends.
4. MediaPipe returns body landmarks. For the first person, multiply normalized x by width and y by height. Pixel coordinates preserve the image aspect ratio. Ignore low-visibility and out-of-frame points. The app uses a dictionary keyed by landmark number.
5. Draw the visible skeleton first. For a left squat use hip 23, knee 25 and ankle 27. Add one to each index for the right side. Auto picks the side with fewer missing required joints, preferring left on ties. It locks the side at countdown completion or the first valid uploaded frame. Missing joints prevent measurement but leave the visible skeleton on screen.
6. The worker sends the angle and time to the counter. It publishes only the latest annotated frame. Uploaded clips also encode each processed frame using PyAV and H.264. Flushing the encoder writes delayed frames before closing the MP4. The output has no audio.

Camera time uses a monotonic clock. Clip time advances by 1/fps per frame, so a slow machine does not make repetitions appear slower. Variable-rate clips can drift. Tracking percentage means the fraction of analyzed frames with all required measurements.

## 3. Measure the angle

For points A, B, C, the joint is B. Subtract B from both endpoints to form vectors u and v. Compute

```text
dot   = ux * vx + uy * vy
cross = ux * vy - uy * vx
angle = degrees(atan2(abs(cross), dot))
```

Perpendicular vectors give 90°. A straight line gives 180°. Very short segments are unreliable and rejected. The overlay shows the raw angle. At 10 FPS the counter blends 55% of the new angle with 45% of its prior estimate. The weight is adjusted for elapsed time so faster sampling does not make the smoothing more sensitive. Entry requires 6 degrees of travel from the starting angle. Returning within 3 degrees closes the cycle.

## 4. Turn angles into attempts

Each preset specifies the landmark triple, start, target and a second posture measurement. Three landmarks define a joint angle. Two landmarks define a segment tilt from vertical, folded into 0 to 90 degrees for either camera side. Missing or overlapping points pause analysis instead of passing the check. Normalize the smoothed angle using (angle − start) / (target − start). A squat from 160° to 100° and a press from 90° to 155° both travel from 0 to 1. For a squat at 130°, travel is 0.5.

```mermaid
stateDiagram-v2
  [*] --> FindStart
  FindStart --> Ready: At start
  Ready --> Moving: Leaves start
  Moving --> Return: Reaches target
  Moving --> Ready: Back early, evaluate partial
  Return --> Ready: Back at start, score once
  Moving --> FindStart: Tracking gap
  Return --> FindStart: Tracking gap
```

A full cycle ends on return. Reaching the target alone does not increment the count. The peak is the largest travel confirmed by two consecutive raw samples. This rejects single-frame spikes while the smoothed angle still controls entry and return. Below 35% the motion is ignored. At 35% or more it is an attempt. Falling more than 2 degrees short of the target earns a short-range flag. This small tolerance accounts for smoothing at the endpoint. A value over 100% means the measured angle passed the preset target. It earns no extra credit.

Each movement profile specifies a minimum duration (default 0.8 seconds) and a second angle or segment tilt. Some checks apply only after a fraction of the expected range. For instance, a squat checks visible hip flexion after 65% knee travel. Leg extensions use thigh tilt instead. A continuous violation for at least 0.1 seconds turns the border and affected joints red. Missing landmarks clear the warning. A confirmed violation during the movement stays in that attempt's issues even after posture recovers. Short range and speed can only be finalized on return. Limits are configurable visual heuristics, not validated individual targets.

A gap over 0.45 seconds discards an unfinished movement. Pausing the live camera clears the motion and repeats the countdown on resume. Pausing an uploaded file freezes its frame position and keeps the in-progress movement.

## 5. Scores and storage

Each attempt stores seconds, peak range percentage and a list of issues. A passed attempt has no flags. Form score is 100 times passed divided by attempted, rounded to a whole percentage. Eight passes out of ten give 80%. Two flags on a single attempt still count as one failed attempt. With no attempts the score is undefined and displayed as a dash.

Workout.summary creates a dictionary. app.py adds the load selected for that set. On Save, accounts.py upserts one row using the workout UUID and the authenticated owner. This makes save retries idempotent. Manual entries have a fresh UUID, no measured angles and no form score. The local Windows preview uses SQLite only if all Supabase settings are absent. Existing local data is never attached to an arbitrary new user.

### Identity and persistence

Supabase Auth stores credentials. The registration trigger reserves a lowercase username with a unique constraint. At sign-in, only the Python server calls axis_login_email with a secret key to resolve a username. It submits the resulting email and the entered password to Supabase Auth. When Keep me signed in is off, only the current Streamlit session holds Supabase tokens. When enabled, the browser component writes an encrypted ticket to local storage and verifies the write. A random ID links open tabs to the same account in server memory. The ticket contains that ID, username, refresh token and a fixed seven-day deadline. It excludes passwords and workout data. Fernet authenticates the ticket using an app-specific key derived from the project's server secret with HKDF. The server rejects altered or expired tickets. If the in-memory entry is missing, Supabase must accept the refresh token before the account is restored. The app writes an updated ticket after token rotation. Sign-out removes the in-memory entry, requests Supabase revocation and clears browser storage. Treat the ticket as a bearer credential because scripts on this origin can read and replay it until expiry or revocation. The secret key is never used for workout queries. The publishable key and the user token accompany normal requests. The database fills user_id from auth.uid() and enforces ownership using row-level security.

```mermaid
flowchart TD
    Form[Username and password] --> Lookup[Server username lookup]
    Lookup --> Auth[Supabase Auth]
    Auth --> Session[Session tokens]
    Session --> Gate[User-scoped database requests]
    Gate --> Sets[Saved sets]
    Gate --> Plans[Daily plans]
    Sets --> Journal[Daily statistics]
    Plans --> Journal
    Journal --> Output[Charts and PDF]
```

The session caches the signed-in user's saved rows. Sync history reloads them. Plans use a date and a list of exercise targets. A new plan save replaces that day’s list. Concurrent edits from two devices use the last write. Stored data excludes workout videos and chat. There is no automatic account migration or in-app forgotten-password flow.

### Daily comparisons

Use the India calendar date for each set. Reps and volume include all logged attempts. Camera form is 100 × total passed / total assessed attempts, excluding manual entries. This avoids giving a two-rep set the same weight as a twenty-rep set. The graph compares consecutive recorded training days. The PDF includes only the selected day's totals and tables. journal.py handles overflow with repeated table headers.

## 6. UI and resource lifetime

The worker owns the camera, encoder and counter. Streamlit reads snapshots every 0.2 seconds for native camera and video workers. Browser camera updates are event-driven. Its fragment refreshes only that region. Pause and Finish set flags. A finally block releases the camera and closes the encoder. A missing UI heartbeat for 60 seconds stops processing at the next loop check. A stalled native camera read may delay shutdown.

Navigation stays locked during processing. Finish unlocks it and displays the available results. Restart uses the same configuration and uploaded bytes. Starting a replacement or choosing New workout cleans up the old temporary folder. A browser refresh can discard session state. Save important results first.

## 7. Coach and speech

The selected workout provides the base summary. With a Groq key, answer sends that summary, the question and three function descriptions. The model may answer immediately or request tools. Python looks up only the requested names in a fixed dictionary. No generated code runs.

- tempo calculates mean, minimum and maximum rep duration.
- previous finds the most recent earlier set for the same exercise and side.
- form returns issue counts and a local cue.

Tool results return to the model for one final response. Without a key, keyword matching selects a local result. The app labels that mode. Neither path sends frames. The UI retains chat per set for display, while questions are evaluated independently.

A thread pool handles requests and Windows speech. A Streamlit fragment checks the pending response. Live voice uses the latest completed attempt number to avoid repeating it on refresh. Short corrective cues take priority over counts. A cooldown prevents overlapping warnings. Stop voice sets a cancellation event checked by Windows speech every 60 ms, or cancels the browser speech queue. It also mutes automatic speech until re-enabled. Windows SAPI runs on the local PC. Hosted mode uses browser speech synthesis. The browser prefers the default English voice, then the device locale or another available English voice. Windows uses the default SAPI voice.

## 8. Add an exercise

For example, add a standing single-leg band curl to the Legs group. First verify that the hip, knee and ankle remain visible from the side. In movement.py call add alongside the other presets.

```python
add("Legs", KNEE, 160, 85, "Single-leg band curl", (THIGH, 0, 35, "Thigh motion"))
```

The selector and counter read that dictionary automatically. Treat 160° and 85° as example values. Test clips with different users and compare against manual labels. Run python -m unittest -v. The preset test includes the new entry automatically. Add cases for partial reps and tracking gaps. A timed plank would need a hold timer, since it has no return cycle.

## 9. Interview explanation

“I built a Streamlit workout analyzer. MediaPipe estimates joint locations. I calculate a 2D angle, smooth it and use a state machine to count each return to the starting position once. Exercise presets let the same logic handle flexion and extension. The worker processes frames independently of UI refreshes. Supabase or local SQLite stores summaries, and an optional AI coach can query those measurements through three read-only functions.”

Be ready to explain the main limitation. One camera projects depth onto a plane. Camera angle, occlusion and fixed thresholds affect results. To evaluate LeoGIR, label repetitions in real recordings, compare predicted counts and flags to human judgments, and measure errors separately for each exercise and camera view.

## Mobile navigation and help

app.py reads mobile browser headers once per page run. The recommendation changes action order and shortcuts, never access to features. Mobile users see upload first. Desktop users see live first. Both paths still use the same workout setup and results pages. USER_GUIDE.md supplies both the public sign-in help and the signed-in guide. Session duration is configured by SESSION_DAYS in accounts.py. Existing encrypted tickets keep their original deadline.
