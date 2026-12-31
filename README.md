# LeoGIR · Grind It Right

[Read the user guide](USER_GUIDE.md) or open **User guide** in the sidebar. Video analysis is recommended on phones.

Leo represents the lion. GIR stands for **Grind It Right**.


LeoGIR counts reps from live video or uploaded clips. Choose from 183 exercise presets across nine groups. Each preset measures one side, a primary joint and a second posture angle or segment tilt. Variations share rules where the motion is similar. Grip, load, equipment and exercise identity are not detected.

## Sign-in and local preview

Windows localhost opens the private single-PC preview only when all three Supabase settings are absent. The sidebar lists missing names under Enable sign-in. A Groq key enables coaching only. Sign-in requires SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY and SUPABASE_SECRET_KEY, plus the SQL setup below. Restart the Python process after editing .env or .streamlit/secrets.toml. Never paste keys into the chat or commit them.

## Start here

1. **My day** lets you plan exercises, reps, working sets and total external load. Planning is optional. One plan entry per exercise per day keeps the list simple. Select the same exercise to edit it, or remove it without deleting saved sets.
2. **Train live** and **Analyze a video** use the selected exercise's planned load and rep target where applicable. Set your total external load in kg, including both dumbbells. Enter zero for bodyweight. You can change it before saving. Use Save results after each set. Restart starts a separate set.
3. **Log a set** records one set without a camera. You can backfill an earlier date. The planner counts saved sets with at least one rep for that exercise, regardless of the exact reps or weight achieved.
4. **Progress** shows changes versus your previous training day, with an exercise filter. Volume is logged reps times external weight, including flagged attempts. Only assessed attempts contribute to form. Top load is the maximum recorded weight, not a tested one-rep max.
5. **My day → Session date → Download daily PDF** exports that day's summary, recorded sets and plan completion. Charts stay on the Progress page. Session days use India time. Uploaded workouts count on their analysis date.

## Supabase setup

1. Create a dedicated project at [Supabase](https://supabase.com/dashboard). Use a separate project because the signup trigger expects a LeoGIR username for every new user.
2. Open SQL Editor → New query. Run all of supabase.sql once. Confirm axis_profiles, axis_sets and axis_plans exist with row-level security enabled. Do not disable RLS.
3. In Authentication, enable Email/password signups and Confirm email. Set the project minimum password length to 12. Disable unused login providers. Use an organization team email for initial testing. For other people configure custom SMTP before inviting users. Supabase's [default sender](https://supabase.com/docs/guides/auth/auth-smtp) is limited to team addresses.
4. Under Authentication → URL Configuration set Site URL to http://localhost:8501 when testing locally. Change this to the final HTTPS app URL once deployed. Confirmation links return to that address. Sign in with your username and password after verifying the email.
5. Get the Project URL from Connect and the publishable and secret keys from Settings → API Keys. Use the new sb_publishable_ and sb_secret_ keys. The secret key is a privileged backend credential used only for the username lookup. Keep it in server settings. Never expose it through an HTML page, JavaScript, screenshot, repository or shared file.
6. Copy the following template into .streamlit/secrets.toml for local testing, or use matching environment variables. Restart Streamlit after changing settings. A local .env is supported. Existing environment variables take precedence.

```toml
SUPABASE_URL = "https://YOUR_PROJECT_REF.supabase.co"
SUPABASE_PUBLISHABLE_KEY = "sb_publishable_REPLACE_ME"
SUPABASE_SECRET_KEY = "sb_secret_REPLACE_ME"
GROQ_API_KEY = "REPLACE_ME"
```

## Streamlit Community Cloud

1. Extract LeoGIR-Streamlit.zip into the root of a new GitHub repository. Include .streamlit/config.toml and the static folder. Never commit secrets.toml, .env, local databases or videos. Do not upload only the ZIP.
2. Open [Streamlit Community Cloud](https://share.streamlit.io/), choose Create app, select the repository and branch and enter app.py as the main file.
3. In Advanced settings select Python 3.12. Paste the settings above into Secrets using real keys, then deploy. Groq is optional. Omit its line entirely for local rule-based feedback. Set the Supabase Site URL to the deployed HTTPS URL.
4. Verify registration, confirmation, sign-in, a saved set and logout. Sign in from another browser, then verify that a second test account cannot see the first user's plan or sets. Test the phone camera directly on the HTTPS site. Keep the app private until these checks pass. Public users can consume your API quota.

The app uses openai/gpt-oss-20b by default. Set GROQ_MODEL to override. Questions, the selected summary and requested statistics go to Groq. Raw video and passwords are excluded. Get a key at [Groq Console](https://console.groq.com/keys).

## Install on a phone

- Android Chrome — Open the deployed HTTPS link directly, then use the browser menu → Add to Home screen → Install. Some browsers offer a shortcut instead.
- iPhone Safari — Open the same link, then Share → Add to Home Screen. Enable Open as Web App when offered.
- If an older shortcut still shows Streamlit or a previous icon, remove that shortcut, reopen the updated site and add it again. Confirm the displayed name is LeoGIR before installing.
- Launch LeoGIR from the lion icon, choose Train live and allow camera access. In Camera & performance, switch between front and rear cameras. Use the browser menu or the top-left sidebar control for navigation.

This is an online web app. It needs an active server and internet connection. Browser permissions and installation support vary. By default the browser loads MediaPipe from jsDelivr or unpkg, reads the bundled model from Streamlit and sends workout statistics and tracking status, keeping camera images and landmark coordinates on the device. If the phone cannot start tracking, select **Use server tracking** in live setup or after a loading error. This sends small JPEG frames to the Streamlit server for analysis. Frames are held temporarily and excluded from saved results. Network latency can reduce accuracy. Video analysis uploads the recording to a temporary server directory. Signed-in users save plans and sets to Supabase. Chat, unsaved sets and temporary clips stay session-scoped. Keep me signed in restores your account for up to seven days in the same browser, including after a refresh. Turn it off on shared devices. Sign out ends that remembered session. An encrypted sign-in ticket in browser site storage lets Supabase restore the session after a server restart. Blocked or cleared site storage, changing browsers, key rotation or a revoked session can require a new sign-in. Treat the ticket as private. After updating from the cookie version, sign in once to create it. Refreshing still discards unsaved progress. Browser voice playback depends on the available speech service and may require a tap.

## Local Windows mode

Use localhost on the Windows PC with the webcam. The local path uses OpenCV and Windows speech. Without any Supabase settings Windows localhost allows a single-user SQLite preview. Hosted mode requires all Supabase settings. Local records and earlier browser saves are not automatically imported into accounts. Use one camera tab at a time. To test browser mode on Windows, set `$env:AXIS_BROWSER = "1"` before launching the server. Remove that environment variable to switch back.

## Start in PowerShell

Restart Streamlit from the project directory after changing theme or server settings.

```powershell
Set-Location D:\AXIS
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m streamlit run app.py --server.address localhost
```

Open [localhost:8501](http://localhost:8501). If PowerShell blocks activation, use .\.venv\Scripts\python.exe in place of python for the install and run commands. Stop the server with Ctrl+C.

**Bundled model** - Commit static/pose.task with the app. The server reads the [MediaPipe Pose Landmarker Lite model](https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task) directly from this file. The browser resolves the model path relative to the running app and checks its size and header. If the URL returns a web page or fails, Streamlit sends the bundled file over the current connection once. If replacing the weights, change the model version in browser.py.

**Optional AI** uses Groq. Set GROQ_API_KEY in the launching shell before starting Streamlit. To avoid typing the key into command history, use the following command. Override GROQ_MODEL if your account uses another tool-capable model. Restart Streamlit after changing variables.

```powershell
$env:GROQ_API_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'Groq key' -AsSecureString)).Password
```

Each question is independent. No microphone is needed.

## Use LeoGIR

Start with Auto for the camera side. Green dots and lines show visible body parts as soon as detection begins. Cyan lines highlight the exercise joints. The frame count includes setup, so you can see inference running before the countdown. If your knees or ankles are missing for squats, step back until they are in frame. For curls, include your shoulder, elbow and wrist. Begin counting from the displayed start angle.

A red border and red joints show a measured form issue. Open **What LeoGIR checks** to see which measurements, timing and camera view apply. After a sustained violation, the border turns red during the movement. An individual frame is insufficient to confirm a fault. Speed and short range are assessed on return. Missing landmarks pause the checks and clear the red highlight. Turn on Spoken feedback to preview the device voice and hear counts, corrective cues and coach replies. Stop voice cancels playback and mutes automatic speech until you turn the toggle back on. Play latest feedback still works on demand.

Low CPU mode starts enabled. Browser live mode requests a 24 FPS preview while targeting 10 pose samples per second on a 384-pixel image. When detection takes over 120 ms, the app reduces the long edge to 320 pixels and skips stale frames. Actual speeds vary. Native and uploaded video analysis target 10 samples per second at 480 pixels. Turn it off during setup for fast movements or a higher-resolution export. A dedicated virtual environment is recommended because MediaPipe can import TensorFlow if already installed, increasing startup time and memory. LeoGIR does not require a separate TensorFlow installation.

- **Live workout** — Choose the visible anatomical side and goal. Open the camera, then move into frame. After the countdown, establish the starting angle before moving. Pause discards only the ongoing partial motion. Finish early to keep completed attempts, restart or leave.
- **Video analysis** — Upload MP4, MOV, AVI or WebM under 120 MB. H.264 MP4 is the easiest format to play. The app checks the first frame even if the browser cannot play the original file. Select the exercise and review the preview. Analyze, then download the silent annotated MP4 and JSON report. Cancel preserves the processed portion. Large files require memory for both upload and playback.
- **History** — Save results before refreshing or closing the tab. Signed-in saves persist in Supabase. Local preview uses workouts.sqlite3. Unsaved sets remain in the current session. Download the annotated video before replacing a workout. Choose Settings in the Streamlit menu for light or dark mode.

## Checks

Run `python -m unittest -v`. Tests use simulated landmarks and a temporary database. See ARCHITECTURE.md for details.

Manual acceptance checks on the target PC

1. Deny camera access, verify recovery, then allow desktop camera access. Test an occupied camera and a second index. Check that Finish releases the camera.
2. Film one person. Compare five full reps and two partial reps against a manual count for the presets you plan to use on both sides. Check the overlay, cover a joint during a rep, then return to start. Verify countdown, pause, resume, target completion and restart.
3. Upload the same clip. Check preview, pause, cancellation, a complete export, timing, JSON, and playback in your browser. Compare source and annotated frames. Confirm a second Save creates no duplicate after refresh.
4. Test both themes. Ask about tempo with and without a valid key, test a failed request, and listen for one Windows speech cue per event. Check the interface stays responsive.
5. Watch process memory during several restarts. Verify temporary clips are released when replaced. Abrupt process termination can leave temporary files.

## Limits

These presets use 2D angles, fixed thresholds and one selected side. They cannot identify the exercise, assess loading, diagnose injuries or verify overall technique. A flagged movement may reflect camera position, individual range or poor visibility. Thresholds are examples for evaluation, not personal training targets. Score and repetition accuracy require validation on real recordings.

### Hosted smoke test

1. After deployment open [LeoGIR](https://leo-grind-it-right.streamlit.app/) directly in Chrome on a laptop and Android, or Safari on iPhone. Sign in and open a live set. Tap Enable camera if prompted. Check that denying access gives permission guidance and retry after granting access.
2. Check the skeleton, three-second countdown, warning colors, pause, resume and camera release at Finish. Repeat with Use server tracking enabled. Check that this mode works without loading the browser model.
3. Upload a portrait phone recording. Check the first frame, exercise selection, Analyze video, summary, downloaded MP4 orientation and playback. If processing fails, record the error, clip format and browser version. Keep credentials and video content out of bug reports.

### Update an existing deployment

Deploy the updated Python files together with requirements.txt. The cryptography package is required for saved sign-ins. Existing Supabase settings and tables stay the same.

Sign in once with Keep me signed in checked. Wait for Home, refresh and reopen the same site in the same browser. Check that signing out also prevents restoration in a new tab. On a shared device leave the checkbox off. If the browser blocks site storage, the app warns you and still permits a normal sign-in.

### Choosing live or upload on a phone

Try Live workout with Low CPU mode on and Use server tracking off. Check that the overlay follows your joints through five slow repetitions. Use Video analysis for fast sets or if the live overlay freezes or misses attempts. Server tracking is a separate option for phones that cannot run the browser detector. It sends camera images to the server and depends on network latency.

Deploy live_motion.js and camera.js together. The optional JavaScript parity test in test_axis.py runs if Node is installed on the developer machine. Node is not required for deployment. After deployment check that the overlay appears on a phone, the counter agrees with a manual count, and Pause, Resume, Finish and automatic completion work. Repeat with browser GPU acceleration unavailable.

Developed by **Sahil Gurav** · [LinkedIn](https://www.linkedin.com/in/sahil-gurav-51a208351) · [GitHub](https://github.com/sahilgurav98)
