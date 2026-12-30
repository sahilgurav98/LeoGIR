import base64
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock, MagicMock

import cv2
import numpy as np
import av
import coach
import workout
import accounts
import journal
from movement import angle, CounterState, EXERCISES, statistics


class Tests(unittest.TestCase):
    def setUp(self):
        # Never use the developer's real account or credentials during a test.
        settings = {key:"" for key in accounts.SETTINGS}
        settings.update(AXIS_BROWSER="",GROQ_API_KEY="")
        self.enterContext(patch.dict(os.environ, settings))


    @patch.dict(os.environ, SUPABASE_URL="https://abc.supabase.co",
                SUPABASE_PUBLISHABLE_KEY="publishable", SUPABASE_SECRET_KEY="server")
    def test_sign_in_and_out(self):
        from streamlit.testing.v1 import AppTest
        credentials = dict(name="demo", access="fake",refresh="fake",expires=9999999999)
        browser_data = {}

        def storage(action, ticket=""):
            import streamlit as st
            st.empty()  # Keep the browser component position in the test layout.
            if action != "read":
                browser_data["ticket"] = ticket
            return {"ok":True, "ticket":browser_data.get("ticket", "")}

        self.enterContext(patch("browser.login_storage", side_effect=storage))
        with patch.object(accounts, "authenticate", return_value=credentials), \
             patch.object(accounts, "load_log", return_value=([],{})), \
             patch.object(accounts, "sign_out"), patch.object(coach, "history") as local:
            app = AppTest.from_file("app.py",default_timeout=60).run()
            self.assertFalse(app.exception)
            self.assertFalse(app.sidebar.radio)
            hero = next(e.proto.body for e in app.get("html") if 'alt="LeoGIR lion"' in e.proto.body)
            encoded = hero.split("data:image/png;base64,")[1].split('"')[0]
            self.assertEqual(base64.b64decode(encoded), Path("static/axis-512.png").read_bytes())
            app.text_input[0].set_value("demo")
            app.text_input[1].set_value("fake password")
            app.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertEqual(app.session_state["account"]["name"], "demo")
            key = app.session_state["session_key"]
            self.assertTrue(browser_data["ticket"])
            self.assertNotIn("fake", browser_data["ticket"])
            reopened = AppTest.from_file("app.py", default_timeout=60).run()
            self.assertFalse(reopened.exception)
            self.assertEqual(reopened.session_state["account"]["name"], "demo")
            app.sidebar.button[0].click().run()
            self.assertFalse(app.exception)
            self.assertIsNone(app.session_state["account"])
            self.assertIsNone(accounts.restore(key))
            self.assertFalse(browser_data["ticket"])
            reopened.run()
            self.assertIsNone(reopened.session_state["account"])
            local.assert_not_called()

    def test_remembered_session_expires(self):
        with patch.object(accounts, "time", return_value=100) as clock:
            key = accounts.remember({"name":"demo"})
            self.addCleanup(accounts.forget, key)
            self.assertIsNone(accounts.restore(key + "other"))
            clock.return_value += accounts.SESSION_SECONDS - 1
            self.assertEqual(accounts.restore(key)["name"], "demo")
            clock.return_value += 1
            self.assertIsNone(accounts.restore(key))

    @patch.dict(os.environ, SUPABASE_URL="https://abc.supabase.co", SUPABASE_SECRET_KEY="test-only")
    @patch("accounts.request")
    def test_restart_and_ticket_validation(self, request):
        account = dict(name="demo", refresh="old", access="private")
        key = accounts.remember(account)
        self.addCleanup(accounts.forget, key)
        ticket = accounts.make_ticket(key, account)
        accounts.forget(key)  # Simulate an empty server after a restart.
        self.assertEqual(accounts.open_ticket("tampered" + ticket), (None, None))
        with patch.object(accounts, "time", return_value=account["until"]):
            self.assertEqual(accounts.open_ticket(ticket), (None, None))
        request.assert_not_called()
        request.return_value = dict(access_token="access", refresh_token="new", expires_in=3600)
        restored_key, restored = accounts.open_ticket(ticket)
        self.assertEqual(restored_key, key)
        self.assertEqual(restored["refresh"], "new")
        self.assertEqual(restored["until"], account["until"])
        self.assertIs(accounts.open_ticket(ticket)[1], restored)
        request.assert_called_once_with("auth/v1/token?grant_type=refresh_token", {"refresh_token":"old"})

    def test_journal(self):
        day = "2026-12-30"
        item = dict(exercise="Squat",sets=3,reps=8,kg=20)
        first = journal.manual_set(day,"Squat",8,20)
        second = journal.manual_set(day,"Squat",10,25)
        second.update(mode="Live", score=80, correct=8)
        rows = [first, second]
        stats = journal.daily_stats(rows)
        self.assertEqual(stats["Volume (kg)"],410)
        self.assertEqual(stats["Form (%)"],80)
        self.assertEqual(journal.progress(item,rows),2)
        self.assertTrue(journal.day_report(day,rows*30,[item],"test").startswith(b"%PDF"))

    @patch.dict(os.environ, SUPABASE_URL="https://abc.supabase.co",
                SUPABASE_PUBLISHABLE_KEY="publishable", SUPABASE_SECRET_KEY="server")
    @patch("accounts.requests.request")
    def test_auth_scope(self, http):
        http.return_value.status_code = 200
        http.return_value.json.side_effect = ["user@example.org",
            dict(access_token="session",refresh_token="refresh",expires_in=3600),[],[]]
        account = accounts.authenticate("Fitness_1","mock password")
        self.assertEqual(account["name"],"fitness_1")
        self.assertEqual(accounts.load_log(account),([],{}))
        calls = http.call_args_list
        self.assertEqual(calls[0].kwargs["headers"],{"apikey":"server"})
        for call in calls[1:]:
            self.assertEqual(call.kwargs["headers"]["apikey"], "publishable")
        for call in calls[2:]:
            self.assertEqual(call.kwargs["headers"]["Authorization"], "Bearer session")
        with self.assertRaises(accounts.AccountError):
            accounts.authenticate("bad name","password")

    def test_planning_and_progress(self):
        from streamlit.testing.v1 import AppTest
        with tempfile.TemporaryDirectory() as folder, patch.object(coach,"DB",Path(folder)/"test.db"):
            app = AppTest.from_file("app.py",default_timeout=60).run()
            app.sidebar.radio[0].set_value("My day").run()
            app.radio[0].set_value("Plan exercise").run()
            app.number_input[1].set_value(20.0).run()
            next(b for b in app.button if b.label=="Add to plan").click().run()
            self.assertTrue(app.session_state["plans"])
            app.radio[0].set_value("Log a set").run()
            next(b for b in app.button if b.label=="Save set").click().run()
            self.assertEqual(app.session_state["saved"][0]["kg"],20)
            app.sidebar.radio[0].set_value("Progress").run()
            self.assertFalse(app.exception)

    def test_browser_tracking(self):
        from browser import process_packet
        job = workout.Workout("Squat", "Auto", 1, browser=True)
        self.addCleanup(job.folder.cleanup)
        standing = {"24":[90,20], "26":[90,100], "28":[90,180]}
        down = {**standing, "28":[170,100]}
        poses = [standing]*38 + [down]*10 + [standing]*10
        samples = [[(i+1)*100, p] for i,p in enumerate(poses)]
        for i in range(0,len(samples),3):
            process_packet(job, {"samples":samples[max(0,i-6):i+3]})
            if job.done:
                break
        self.assertTrue(job.done)
        self.assertEqual(job.side, "Right")
        self.assertEqual(job.summary()["correct"], 1)
        self.assertLessEqual(job.samples, len(samples))

    def test_server_camera(self):
        import browser
        job = workout.Workout("Squat", "Auto", 1, browser=True, server_tracking=True)
        self.addCleanup(job.folder.cleanup)
        jpeg = cv2.imencode(".jpg", np.zeros((240,320,3),np.uint8))[1]
        packet = dict(stamp=100, jpeg=base64.b64encode(jpeg).decode())
        with patch.object(job, "open_detector") as detector, patch("workout.landmarks", return_value={23:(160,120)}):
            browser.process_packet(job, packet)
            browser.process_packet(job, packet)
            self.assertEqual(job.samples, 1)
            self.assertEqual(job.server_points, {"23":[.5,.5]})
            browser.process_packet(job, {"error":"Disconnected"})
            detector.return_value.close.assert_called_once()
            self.assertTrue(job.done)

    def test_model_fallback_once(self):
        import browser
        job = workout.Workout("Squat", "Auto", 1, browser=True)
        self.addCleanup(job.folder.cleanup)
        with patch.object(browser, "camera") as camera:
            camera.return_value.packet = {"needModel":True}
            for expected in (False, True, False, False):
                browser.preview(job)
                weights = camera.call_args.kwargs["data"]["weights"]
                self.assertEqual(bool(weights), expected)
                if expected:
                    self.assertEqual(base64.b64decode(weights), workout.MODEL.read_bytes())

    def test_invalid_upload(self):
        with self.assertRaises(av.error.FFmpegError):
            workout.clip_preview(b"broken video")

    def test_catalogue(self):
        from movement import GROUPS, VIEWS
        names = [name for group in GROUPS.values() for name in group]
        self.assertEqual(len(names),len(set(names)))
        self.assertEqual(set(names),set(EXERCISES))
        self.assertEqual(set(names),set(VIEWS))

    def test_partial_skeleton(self):
        frame = np.zeros((240,320,3), np.uint8)
        points = {11:(60,60), 13:(60,140), 15:(130,140), 23:(60,200)}
        counter = CounterState("Squat")
        workout.draw_pose(frame, points)
        self.assertTrue(frame[100,60].any())
        self.assertEqual(workout.missing_joints(points, counter, "Left"), ["knee", "ankle"])
        self.assertIsNone(workout.measure(frame,points,counter,"Left")[0])

    def test_inline_preview(self):
        from streamlit.testing.v1 import AppTest

        with tempfile.TemporaryDirectory() as folder, patch.object(coach, "DB", Path(folder)/"test.db"):
            app = AppTest.from_file("app.py", default_timeout=30).run()
            job = workout.Workout("Squat", "Left", 10)
            self.addCleanup(job.folder.cleanup)
            app.session_state["job"] = job
            for page in ["Live workout", "Video analysis"]:
                job.live = page == "Live workout"
                app.session_state["page"] = page
                for level in (30, 180, 90):
                    job.frame = np.full((120, 160, 3), level, np.uint8)
                    app.run()
                    self.assertFalse(app.exception)
                    html = next(el.proto.body for el in app.get("html") if "data:image/jpeg" in el.proto.body)
                    self.assertNotIn("/media/", html)
                    encoded = html.split("data:image/jpeg;base64,")[1].split('"')[0]
                    jpeg = np.frombuffer(base64.b64decode(encoded), np.uint8)
                    frame = cv2.imdecode(jpeg, cv2.IMREAD_COLOR)
                    self.assertEqual(frame.shape, job.frame.shape)
                    self.assertAlmostEqual(frame.mean(), level, delta=2)

    def test_navigation_and_recovery(self):
        from streamlit.testing.v1 import AppTest
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(coach, "DB", Path(folder)/"test.db"), \
             patch.object(workout, "load_model", side_effect=RuntimeError("Model unavailable")):
            app = AppTest.from_file("app.py", default_timeout=30).run()
            app.button[0].click().run()
            self.assertEqual(app.session_state["page"], "Live workout")
            app.button[0].click().run()
            app.session_state["job"].thread.join(2)
            app.run()
            self.assertIn("Model unavailable", app.error[0].value)
            self.assertFalse(app.session_state["recent"])
            app.button[1].click().run()
            self.assertIsNone(app.session_state["job"])
            for page in ["Video analysis", "AI coach", "History", "Home"]:
                app.sidebar.radio[0].set_value(page).run()
                self.assertFalse(app.exception)
                self.assertEqual(app.session_state["page"], page)

    def test_motion_at_multiple_rates(self):
        for fps in (10,20,30):
            counter = CounterState("Squat")
            for i in range(fps*3):
                value = 100 if fps <= i < 2*fps else 160
                counter.update(value,True,i/fps)
            self.assertEqual(statistics(counter.reps)["correct"],1)
            for i in range(3*fps,4*fps):
                counter.update(158 if i%2 else 163,True,i/fps)
            self.assertEqual(len(counter.reps),1)

    def test_red_alignment_and_loss(self):
        job = workout.Workout("Push-up","Left",1,b"")
        self.addCleanup(job.folder.cleanup)
        frame = np.zeros((300,360,3),np.uint8)
        points = {11:(60,50),13:(60,130),15:(60,200),23:(160,50),25:(260,50)}
        job.track(points,0,frame)
        points.update({15:(150,130),23:(160,180)})
        job.track(points,.1,frame)
        self.assertFalse(job.warning)
        job.track(points,.2,frame)
        job.track(points,.3,frame)
        self.assertEqual(job.warning,"Hip alignment")
        self.assertEqual(tuple(frame[180,160]),(52,36,244))
        job.track({},.4,frame)
        self.assertFalse(job.warning)

    def test_short_warning_clears(self):
        counter = CounterState("Squat")
        for i, value in enumerate([170]*5+[120]*9+[170]*5):
            counter.update(value, True, i/10)
        self.assertEqual(counter.warning,"Short range")
        for i in range(19,36):
            counter.update(170,True,i/10)
        self.assertFalse(counter.warning)

    def test_voice_text_and_cancel(self):
        text = coach.speech_text("**Load** 20kg · 90° in 2s, 85%")
        self.assertIn("20 kilograms",text)
        self.assertIn("90 degrees",text)
        self.assertIn("2 seconds",text)
        self.assertIn("85 percent",text)
        from threading import Event
        cancel = Event()
        engine = Mock()
        def stop_after_first_poll(timeout):
            cancel.set()
            return False
        engine.WaitUntilDone.side_effect = stop_after_first_poll
        modules = {"pythoncom":MagicMock(), "win32com":MagicMock(),"win32com.client":MagicMock()}
        modules["win32com"].client.Dispatch.return_value = engine
        with patch.dict("sys.modules",modules):
            coach.speak(text,cancel)
        engine.Speak.assert_called_with("",3)

    def test_windows_voice_choice(self):
        from threading import Event
        modules = {"pythoncom":MagicMock(), "win32com":MagicMock(), "win32com.client":MagicMock()}
        with patch.dict("sys.modules", modules):
            for choice in ("Male", "Female"):
                engine = Mock()
                modules["win32com"].client.Dispatch.return_value = engine
                engine.GetVoices.return_value.Count = 1
                coach.speak("Rep one", Event(), choice)
                engine.GetVoices.assert_called_once_with("Gender=" + choice, "Language=409")
                self.assertIs(engine.Voice, engine.GetVoices.return_value.Item.return_value)

    def test_missing_windows_voice(self):
        from threading import Event
        modules = {"pythoncom":MagicMock(), "win32com":MagicMock(), "win32com.client":MagicMock()}
        engine = modules["win32com"].client.Dispatch.return_value
        engine.GetVoices.return_value.Count = 0
        with patch.dict("sys.modules", modules):
            coach.speak("A & B", Event(), "Male")
            engine.Speak.assert_called_once_with('<pitch middle="-5">A &amp; B</pitch>', 9)

    def test_voice_stop_and_account_status(self):
        from streamlit.testing.v1 import AppTest
        with tempfile.TemporaryDirectory() as folder, patch.object(coach,"DB",Path(folder)/"test.db"):
            app = AppTest.from_file("app.py",default_timeout=60).run()
            self.assertTrue(any("SUPABASE_URL" in code.value for code in app.sidebar.code))
            app.sidebar.toggle[0].set_value(True).run()
            app.selectbox(key="voice_choice").set_value("Female").run()
            app.button(key="stop_sidebar").click().run()
            self.assertFalse(app.session_state["voice"])
            self.assertEqual(app.session_state["voice_choice"], "Female")
            self.assertFalse(app.exception)

    def test_install_manifest(self):
        import json
        manifest = json.loads(Path("static/manifest.json").read_text())
        self.assertEqual(manifest["name"], "LeoGIR")
        self.assertEqual(manifest["short_name"], "LeoGIR")
        self.assertEqual(manifest["start_url"], "/")
        self.assertEqual({icon["sizes"] for icon in manifest["icons"]}, {"192x192", "512x512"})
        for icon in manifest["icons"]:
            path = Path("static") / icon["src"].split("?")[0]
            height, width = cv2.imread(str(path)).shape[:2]
            self.assertEqual(icon["sizes"], f"{width}x{height}")

    def test_bundled_model(self):
        from zipfile import ZipFile
        with ZipFile(workout.MODEL) as model:
            self.assertIsNone(model.testzip())
            self.assertIn("pose_detector.tflite", model.namelist())
            self.assertIn("pose_landmarks_detector.tflite", model.namelist())

    def test_geometry(self):
        self.assertEqual(angle((0,10),(0,0),(10,0)), 90)
        self.assertEqual(angle((0,10),(0,0),(0,-10)), 180)
        self.assertIsNone(angle((0,0),(0,0),(1,0)))

    def test_presets(self):
        for name, (_, start, target, _) in EXERCISES.items():
            counter = CounterState(name)
            delta = target - start
            for i, fraction in enumerate([-.1]*4 + [1.1]*10 + [-.1]*7):
                counter.update(start + delta*fraction, True, i/10)
            self.assertEqual(statistics(counter.reps)["correct"], 1, name)

    def test_partial_and_gap(self):
        counter = CounterState("Squat")
        for i, value in enumerate([170]*3+[120]*5+[170]*6+[80]*8):
            counter.update(value, True, i/20)
        counter.update(None, False, 2)
        counter.update(170, True, 2.1)
        self.assertEqual(counter.reps[0]["issues"], ["Short range", "Fast rep"])
        self.assertEqual(len(counter.reps), 1)

    @patch("workout.load_model")
    def test_video(self, model):
        model.return_value = MagicMock(), None
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"test.avi"
            writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (320,240))
            for _ in range(24):
                writer.write(np.zeros((240,320,3),np.uint8))
            writer.release()
            job = workout.Workout("Squat","Left",0, path.read_bytes())
            frame, fps, duration = workout.clip_preview(path.read_bytes())
            self.assertEqual(frame.shape, (240,320,3))
            self.assertEqual(fps, 10)
            self.assertAlmostEqual(duration, 2.4)
            straight = {23:(90,20),25:(90,100),27:(90,180)}
            squat = {**straight,27:(170,100)}
            with patch("workout.landmarks",side_effect=[straight]*5+[squat]*10+[straight]*9):
                job.run()
            self.assertIsNone(job.error)
            row = job.summary()
            self.assertEqual(row["score"],100)
            with av.open(str(job.output)) as video:
                self.assertEqual(len(list(video.decode(video=0))),24)
            job.folder.cleanup()
            with patch.object(coach,"DB",Path(folder)/"test.db"):
                coach.history(row)
                self.assertEqual(coach.history(row), [row])
            with patch.dict(os.environ, GROQ_API_KEY=""):
                self.assertIn("average seconds",coach.answer("tempo",row,[]))
            with patch.dict(os.environ, GROQ_API_KEY="test"), patch("coach.requests.post") as post:
                first = {"tool_calls":[{"function":{"name":"tempo"},"id":"1"}]}
                post.return_value.json.side_effect = [{"choices":[{"message":m}]} for m in
                                                       (first, {"content":"Done"})]
                self.assertEqual(coach.answer("tempo",row,[]),"Done")
                self.assertIn("average_seconds",post.call_args.kwargs["json"]["messages"][-1]["content"])

    def test_live(self):
        capture = Mock()
        capture.read.return_value = True, np.zeros((240,320,3), np.uint8)
        straight = {24:(90,20),26:(90,100),28:(90,180)}
        bottom = {**straight,28:(170,100)}
        with patch("workout.time") as clock, patch("workout.load_model", return_value=(MagicMock(), None)), \
             patch("workout.cv2.VideoCapture",return_value=capture), \
             patch("workout.landmarks",side_effect=[straight]*38+[bottom]*10+[straight]*9):
            clock.monotonic.side_effect = [i/10 for i in range(80)]
            job = workout.Workout("Squat","Auto",1)
            job.run()
            self.assertIsNone(job.error)
            self.assertEqual(job.side, "Right")
            self.assertGreater(job.samples, job.frames)
            self.assertEqual(job.summary()["correct"],1)
            capture.release.assert_called_once()
            job.folder.cleanup()

    @patch("workout.load_model", return_value=(MagicMock(), None))
    def test_low_cpu_video(self, model):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"sample.avi"
            writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 30, (640,480))
            for _ in range(30):
                writer.write(np.zeros((480,640,3),np.uint8))
            writer.release()
            for eco, expected in [(True, 10), (False, 30)]:
                job = workout.Workout("Squat","Left",0,path.read_bytes(),eco=eco)
                self.addCleanup(job.folder.cleanup)
                with patch("workout.landmarks", return_value={}) as detect:
                    job.run()
                self.assertIsNone(job.error)
                self.assertEqual(detect.call_count, expected)
                self.assertAlmostEqual(job.elapsed, 1)
                with av.open(str(job.output)) as video:
                    self.assertEqual(video.streams.video[0].width, 480 if eco else 640)
                    self.assertEqual(len(list(video.decode(video=0))), expected)
                    self.assertAlmostEqual(video.duration / av.time_base, 1, places=2)


if __name__ == "__main__":
    unittest.main()
