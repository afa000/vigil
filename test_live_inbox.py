"""Exercise the pilot with fictional OAuth grants and Gmail responses only."""
import base64
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

if not all(find_spec(pkg) for pkg in ("fastapi", "httpx", "pydantic", "google_auth_oauthlib")):
    raise unittest.SkipTest("Install requirements-dashboard.txt for Gmail tests")

import httpx

from dashboard_api import create_app
from gmail_reader import Gmail, InboxError, body, scan
from inbox import Event
from live_inbox import Pilot, SCOPE
from model_inbox import Result, propose


def part(text, mime="text/plain"):
    return dict(mimeType=mime, body=dict(data=base64.urlsafe_b64encode(text.encode()).decode()))


class DeadlineCases(unittest.TestCase):
    """Run fixed fictional proposals through the live preview, without Gmail or inference."""
    def preview(self, text, action="complete assessment"):
        from unittest.mock import Mock
        gmail = Mock()
        gmail.ids.return_value = ["m"]
        gmail.message.return_value = ("t", dict(id="m", body=text, received_at="2028-02-28T23:00:00-05:00"))
        event = Event("m", action, "open", None, text.splitlines()[0])
        with patch("gmail_reader.model_info"), patch("gmail_reader.propose", return_value=Result([event])):
            result = scan(gmail, "L", 7, datetime(2028, 3, 1, tzinfo=timezone.utc), lambda: None, compare=True)
        return result["items"]

    def test_receipt_windows(self):
        for wording, expected in [
            ("within 48 hours of receiving this email", "2028-03-02T04:00:00+00:00"),
            ("within three days of receipt", "2028-03-03T04:00:00+00:00"),
            ("within 1 week after receiving this message", "2028-03-07T04:00:00+00:00"),
        ]:
            with self.subTest(wording=wording):
                rows = self.preview("Please complete the assessment " + wording + ".")
                self.assertEqual([r["due"] for r in rows], [expected, expected])

    def test_invitation_is_an_estimate(self):
        row = self.preview("Book your interview.\nThis invitation expires in two (2) days.",
                           "schedule interview")[-1]
        self.assertEqual(row.get("estimate"), "2028-03-02T04:00:00+00:00")
        self.assertEqual(row["outcome"], "REVIEW")
        self.assertIsNone(row["due"])

    def test_list_boundary_without_punctuation(self):
        rows = self.preview("Complete the assessment within 12 hours of receiving this email\n* Next steps")
        self.assertEqual(rows[-1]["due"], "2028-02-29T16:00:00+00:00")
        rows = self.preview("Complete the assessment within 12 hours of receipt\nof another document")
        self.assertIsNone(rows[-1]["due"])

    def test_ambiguous_or_unrelated(self):
        for wording in ["within 5 business days of receipt", "within 3 days of the interview",
                        "within 0 days of receipt", "within two (5) days of receipt",
                        "within 5 days of receipt or by Friday", "within 2 days of receipt of the link",
                        "within 7 days", "within 1 day of receipt and within 2 days of receipt",
                        "at your convenience. This invitation expires in one week"]:
            with self.subTest(wording=wording):
                for row in self.preview("Complete the assessment " + wording + "."):
                    self.assertIsNone(row["due"])
                    self.assertIsNone(row.get("estimate"))


class InboxTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "desktop.json"
        path.write_text(json.dumps({"installed": {"client_id": "test.apps.googleusercontent.com",
                                                   "client_secret": "fictional-secret"}}))
        self.pilot = Pilot(path)
        self.addCleanup(self.pilot.reset)
        app = create_app(path.with_suffix(".db"), None, pilot=self.pilot)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                        base_url="http://127.0.0.1:8765")
        self.addAsyncCleanup(self.client.aclose)
        self.state = (await self.client.get("/api/state")).json()
        self.client.headers["X-Vigil"] = self.state["token"]
        self.calls = []
        self.changed = False
        self.enterContext(patch("live_inbox.Gmail", lambda token: Gmail(token, httpx.MockTransport(self.mail))))

    async def test_personal_reminder_survives_reload_and_rejects_replay(self):
        from datetime import timedelta
        from saved_tasks import SavedTasks
        due = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
        cmd = dict(action="remind", version=self.pilot.version, due=due, title="Practice speaking")
        for bad in [{"title": " "}, {"due": None}, {"due": "2020-02-03T12:00:00Z"}, {"due": "2030-01-01"}]:
            self.assertEqual((await self.client.post("/api/inbox", json=cmd | bad)).status_code, 409)
        result = await self.client.post("/api/inbox", json=cmd)
        self.assertEqual(result.status_code, 200)
        self.assertEqual((await self.client.post("/api/inbox", json=cmd)).status_code, 400)
        cmd["version"] = self.pilot.version
        self.assertEqual((await self.client.post("/api/inbox", json=cmd)).status_code, 409)
        store = SavedTasks(self.pilot.tasks.path)
        task, = store.snapshot("", None)[0]
        self.assertEqual((task["title"], task["due"]), ("Practice speaking", due))
        self.assertFalse(self.pilot.monitor.enabled)
        update = dict(action="edit", task_id=task["id"], revision=1, important=True, title=task["title"])
        self.assertEqual((await self.client.post("/api/inbox", json=update)).status_code, 200)
        self.assertEqual((await self.client.post("/api/inbox", json=update)).status_code, 409)
        task, = store.snapshot("", None)[0]
        self.assertTrue(task["important"])
        self.assertEqual(task["due"], due)
        self.assertEqual(self.calls, [])

    async def test_custom_focus_duration_requires_monitoring(self):
        self.assertEqual((await self.post("focus_on", minutes=120)).status_code, 400)
        await self.post("monitor_start")
        with patch("live_inbox.time.time", return_value=10000):
            result = await self.post("focus_on", minutes=120)
            self.assertEqual(result.json()["monitor"]["focus"], 17200)
            self.assertEqual((await self.post("focus_off")).json()["monitor"]["focus"], 0)
        self.assertEqual((await self.post("focus_on", minutes=1441)).status_code, 422)
        self.assertFalse(self.pilot.monitor.desktop)
        self.assertEqual(self.calls, [])

    async def test_voice_input_guards(self):
        path = "/api/voice/listen"
        headers = {"Content-Type": "application/octet-stream"}
        with patch("voice.run") as run:
            for data, status in [(b"", 400), (bytes(6401), 400), (bytes(384002), 413)]:
                response = await self.client.post(path, headers=headers, content=data)
                self.assertEqual(response.status_code, status)
            self.assertEqual((await self.client.post(path, content="hello")).status_code, 415)
            self.assertEqual((await self.client.post(path, headers={"X-Vigil": "wrong"})).status_code, 403)
            for data in [b" ", b"x" * 701, b"\xff"]:
                response = await self.client.post("/api/voice/speak", headers={"Content-Type": "text/plain"},
                                                  content=data)
                self.assertEqual(response.status_code, 400)
            self.pilot.owner = "another-browser"
            self.assertEqual((await self.client.post(path, headers=headers, content=bytes(8000))).status_code, 403)
            run.assert_not_called()

    async def test_voice_is_ephemeral_and_separate_from_chat(self):
        import io
        import wave
        self.enterContext(patch("voice.piper_audio", return_value=None))
        self.enterContext(patch("voice.whisper_text", return_value=None))
        with patch("voice.run", side_effect=[b"", b"I have thirty minutes", bytes(8000)]) as run:
            for status in [422, 200]:
                response = await self.client.post("/api/voice/listen", content=b"\x01\x00" * 4000,
                                                  headers={"Content-Type": "application/octet-stream"})
                self.assertEqual(response.status_code, status)
            self.assertEqual(response.json(), {"transcript": "I have 30 minutes", "recognizer": "windows"})
            reply = "Example <plain text> & $value"
            response = await self.client.post("/api/voice/speak", content=reply, headers={"Content-Type": "text/plain"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["cache-control"], "no-store")
            script, data = run.call_args.args
            self.assertNotIn(reply, script)
            self.assertEqual(data, reply.encode())
            with wave.open(io.BytesIO(response.content)) as audio:
                self.assertEqual(audio.getparams()[:4], (1, 2, 16000, 4000))
        self.assertEqual(self.calls, [])

    async def test_whisper_uses_in_memory_wav_and_falls_back_on_failure(self):
        import io
        import subprocess
        import wave
        import voice
        from types import SimpleNamespace

        fake_os = SimpleNamespace(name="nt", environ={"LOCALAPPDATA": "example"})
        self.enterContext(patch("voice.os", fake_os))
        exists = self.enterContext(patch("voice.Path.is_file", return_value=True))
        self.enterContext(patch("voice.subprocess.CREATE_NO_WINDOW", 0, create=True))
        worker = self.enterContext(patch("voice.subprocess.run"))
        windows = self.enterContext(patch("voice.run", return_value=b"what needs review"))
        worker.return_value.stdout = b"  What needs\r\n review? "
        pcm = b"\x01\x00" * 8000
        headers = {"Content-Type": "application/octet-stream"}
        response = await self.client.post("/api/voice/listen", content=bytes(16000), headers=headers)
        self.assertEqual(response.status_code, 422)
        worker.assert_not_called()
        response = await self.client.post("/api/voice/listen", content=pcm, headers=headers)
        self.assertEqual(response.json(), {"transcript": "What needs review?", "recognizer": "whisper"})
        windows.assert_not_called()
        with wave.open(io.BytesIO(worker.call_args.kwargs["input"])) as audio:
            self.assertEqual(audio.getparams()[:3], (1, 2, 16000))
            self.assertEqual(audio.readframes(audio.getnframes()), bytes(4800) + pcm + bytes(9600))
        for outcome in [OSError(), subprocess.TimeoutExpired("worker", 12),
                        subprocess.CalledProcessError(1, "worker"), b"", b"\xff", b"...",
                        b"[BLANK_AUDIO]", b"(music)", b"x" * 501]:
            with self.subTest(outcome=type(outcome).__name__):
                worker.side_effect = [SimpleNamespace(stdout=outcome) if isinstance(outcome, bytes) else outcome]
                windows.reset_mock()
                self.assertEqual(voice.recognize(pcm)["recognizer"], "windows")
                windows.assert_called_once_with(voice._LISTEN, pcm)
        worker.reset_mock()
        exists.return_value = False
        self.assertEqual(voice.recognize(pcm)["recognizer"], "windows")
        worker.assert_not_called()
        self.assertEqual(self.calls, [])

    async def test_wake_requires_leading_phrase_and_drops_other_speech(self):
        headers = {"Content-Type": "application/octet-stream"}
        pcm = b"\x01\x00" * 8000
        with patch("voice.whisper_text") as whisper, patch("voice.run") as windows:
            for phrase, expected in [
                (None, {"action": "ignore"}),
                ("What needs review?", {"action": "ignore"}),
                ("I said hey Vigil, what needs review?", {"action": "ignore"}),
                ("Hey vigilant person", {"action": "ignore"}),
                ("Hey, Vigil!", {"action": "repeat"}),
                ("Hey Vigil, stop listening.", {"action": "stop"}),
                ("HEY VIGIL! What needs review?", {"action": "ask", "question": "What needs review?"}),
            ]:
                whisper.return_value = phrase
                response = await self.client.post("/api/voice/wake", content=pcm, headers=headers)
                self.assertEqual(response.json(), expected)
                self.assertEqual(response.headers["cache-control"], "no-store")
                whisper.assert_called_with(pcm, required=True)
            windows.assert_not_called()
            self.assertEqual(self.calls, [])

    async def test_quick_followups_only_accept_related_read_only_questions(self):
        headers = {"Content-Type": "application/octet-stream", "X-Vigil-Followup": "1"}
        pcm = b"\x01\x00" * 8000
        with patch("voice.whisper_text") as whisper:
            for text in ["What about the next one?", "When is it due?", "Show the list again.",
                         "Is it important?", "What about the second one?", "What’s its deadline?"]:
                whisper.return_value = text
                reply = await self.client.post("/api/voice/wake", content=pcm, headers=headers)
                self.assertEqual(reply.json(), {"action": "ask", "question": text})
                ordinary = await self.client.post("/api/voice/wake", content=pcm,
                                                  headers={"Content-Type": "application/octet-stream"})
                self.assertEqual(ordinary.json(), {"action": "ignore"})
            for text in ["Mark it done", "What needs review?", "What did my emails say?",
                         "When is it due? Mark it done.", "Tell me when is it due", "Confirm change",
                         "What does it do?", "Why does it do?", "What is it to?", None]:
                whisper.return_value = text
                reply = await self.client.post("/api/voice/wake", content=pcm, headers=headers)
                self.assertEqual(reply.json(), {"action": "ignore"})
            self.assertFalse(self.calls)

    async def test_prefer_relaxed_piper(self):
        import io
        import wave
        with patch("voice.piper_audio", return_value=b"\x01\x00" * 22050) as piper, patch("voice.run") as windows:
            response = await self.client.post("/api/voice/speak", content="Check the invite.",
                                              headers={"Content-Type": "text/plain"})
            piper.assert_called_once_with(b"Check the invite.")
            windows.assert_not_called()
            self.assertEqual(response.headers["X-Vigil-Voice"], "piper")
            with wave.open(io.BytesIO(response.content)) as audio:
                self.assertEqual(audio.getparams()[:4], (1, 2, 22050, 22050))

    def test_piper_failure_uses_windows_without_exposing_reply_in_command(self):
        import subprocess
        import voice
        from types import SimpleNamespace

        reply = b"Check the fictional invite."
        fake_os = SimpleNamespace(name="nt", environ={"LOCALAPPDATA": "example"})
        self.enterContext(patch("voice.os", fake_os))
        exists = self.enterContext(patch("voice.Path.is_file", return_value=False))
        self.enterContext(patch("voice.subprocess.CREATE_NO_WINDOW", 0, create=True))
        worker = self.enterContext(patch("voice._piper.speak"))
        windows = self.enterContext(patch("voice.run", return_value=bytes(8000)))
        self.assertEqual(voice.synthesize(reply).headers["X-Vigil-Voice"], "windows")
        worker.assert_not_called()
        exists.return_value = True
        for outcome in [OSError(), subprocess.TimeoutExpired("worker", 12),
                        subprocess.CalledProcessError(1, "worker"),
                        None]:
            with self.subTest(outcome=type(outcome).__name__):
                windows.reset_mock()
                worker.side_effect = [outcome]
                self.assertEqual(voice.synthesize(reply).headers["X-Vigil-Voice"], "windows")
                self.assertNotIn(reply.decode(), str(worker.call_args.args[0]))
                self.assertEqual(worker.call_args.args[1], reply)
                windows.assert_called_once_with(voice._SPEAK, reply)

    def test_piper_frames_reuse_and_expiry(self):
        import io
        from piper_worker import PiperWorker
        worker = PiperWorker()
        self.addCleanup(worker.close)
        self.enterContext(patch("piper_worker.subprocess.CREATE_NO_WINDOW", 0, create=True))
        spawn = self.enterContext(patch("piper_worker.subprocess.Popen"))
        timer = self.enterContext(patch("piper_worker.Timer"))
        from unittest.mock import Mock
        timer.side_effect = lambda *args: Mock()
        proc = spawn.return_value
        proc.args = ["worker"]
        proc.poll.return_value = None
        proc.stdin = io.BytesIO()
        proc.stdout = io.BytesIO(b"\x02\0\0\0ab\x02\0\0\0cd")
        self.assertEqual(worker.speak(proc.args, b"a"), b"ab")
        self.assertEqual(timer.call_args.args[0], 60)
        expire = timer.call_args.args[1]
        self.assertEqual(worker.speak(proc.args, b"bc"), b"cd")
        self.assertEqual(proc.stdin.getvalue(), b"\x01\0\0\0a\x02\0\0\0bc")
        spawn.assert_called_once()
        expire()
        proc.kill.assert_not_called()
        timer.call_args.args[1]()
        proc.kill.assert_called_once()
        self.assertIsNone(worker.process)
        for frame in [b"", b"x", b"\x01\0\0\0x", b"\x02\0\0\0\0\0", b"\x04\0\0\0ab", b"\xff"*4]:
            proc.stdout = io.BytesIO(frame)
            with self.assertRaises(OSError):
                worker.speak(proc.args, b"a")
            self.assertIsNone(worker.process)

    def mail(self, request):
        self.assertEqual(request.method, "GET")
        self.assertEqual(request.url.host, "gmail.googleapis.com")
        self.assertEqual(request.headers["Authorization"], "Bearer fake-token")
        endpoint = request.url.path.split("/")[-1]
        self.calls.append(endpoint)
        if endpoint == "profile":
            data = {"emailAddress": "test@example.org"}
        elif endpoint == "labels":
            data = {"labels": [dict(type="user", id="L", name="Pilot"),
                               dict(type="system", id="INBOX", name="Inbox")]}
        elif endpoint == "messages":
            self.assertEqual(request.url.params["labelIds"], "L")
            self.assertIn("newer_than:7d", request.url.params["q"])
            data = {"messages": [{"id": "a"}, {"id": "a"}]}
        else:
            self.assertEqual(endpoint, "a")
            data = dict(id="a", threadId="thread", internalDate="1800000000000",
                        labelIds=[] if self.changed else ["L"],
                        payload=part("Hello\nPlease submit your transcript by tomorrow at 4 PM UTC."))
        return httpx.Response(200, json=data)

    async def post(self, action, **kwargs):
        return await self.client.post("/api/inbox", json=dict(action=action, version=self.pilot.version,
                                                              **kwargs))

    async def login(self, scopes=(SCOPE,), remember=False, refresh="fake-refresh"):
        result = await self.post("connect", remember=remember)
        self.assertNotIn("fictional-secret", result.text)
        query = parse_qs(urlsplit(result.json()["url"]).query)
        self.assertEqual(query["scope"], [SCOPE])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["access_type"], ["offline" if remember else "online"])
        grant = dict(access_token="fake-token", scope=list(scopes), expires_in=3500)
        if remember:
            grant["refresh_token"] = refresh
        with patch.object(self.pilot.flow, "fetch_token", return_value=grant) as exchange:
            callback = "/oauth/gmail?code=fake&state="
            await self.client.get(callback + "invalid")
            exchange.assert_not_called()
            response = await self.client.get(callback + query["state"][0])
            self.assertEqual(response.status_code, 303)
            self.assertEqual(response.headers["referrer-policy"], "no-referrer")
            exchange.assert_called_once()
        self.assertFalse(self.calls)

    async def test_common_questions_skip_model_even_for_followups(self):
        with patch("assistant_intent.model_info") as info, patch("assistant_intent.local_api") as api:
            for text, topic in [("What needs review?", "review"), ("What about the second one?", "why"),
                                ("When is it due?", "why"), ("What about the first one?", "why"),
                                ("Which tasks are overdue?", "overdue"), ("What should I do next?", "plan")]:
                reply = await self.client.post("/api/ask", json={"question": text})
                self.assertEqual(reply.json(), {"topic": topic, "method": "Rules"})
            info.assert_not_called()
            api.assert_not_called()
            await self.client.post("/api/ask", json={"question": "When is it due and how long will it take?"})
            api.assert_called_once()

    async def test_chat_only_returns_validated_topic(self):
        from assistant_intent import MODEL
        payload = {"question": "Which of my internship deadlines need a manual review?", "previous": "plan"}
        result = dict(done_reason="stop", model=MODEL, message=dict(content='{"topic":"review"}'))
        with patch("assistant_intent.model_info"), patch("assistant_intent.local_api", return_value=result) as api:
            reply = await self.client.post("/api/ask", json=payload)
            self.assertEqual(reply.json(), dict(topic="review", method="Gemma"))
            self.assertEqual(json.loads(api.call_args.args[1]["messages"][1]["content"]), payload)
            result["message"]["content"] = '{"topic":"plan","action":"forget"}'
            self.assertEqual((await self.client.post("/api/ask", json=payload)).json(),
                             dict(topic="review", method="Rules"))
            self.assertFalse(self.calls or self.pilot.tasks.path.exists())

    async def test_chat_authorization_and_validation(self):
        for data in [dict(question="  "), dict(question="a"*501), dict(question="ok", previous="unknown"),
                     dict(question="ok", task_id="t")]:
            self.assertEqual((await self.client.post("/api/ask", json=data)).status_code, 422)
        data = dict(question="Anything due today?")
        self.assertEqual((await self.client.post("/api/ask", headers={"X-Vigil":"bad"}, json=data)).status_code, 403)
        await self.login()
        self.client.cookies.clear()
        self.assertEqual((await self.client.post("/api/ask", json=data)).status_code, 403)

    async def test_offline_chat_does_not_return_private_errors(self):
        with patch("assistant_intent.model_info", side_effect=RuntimeError("private")):
            for text, topic in [("What is due today?", "today"), ("Why that one?", "why"),
                                ("I have 30 minutes", "plan"), ("What is at risk?", "risk"),
                                ("Any feedback?", "preferences"), ("What have I snoozed?", "snoozed")]:
                response = await self.client.post("/api/ask", json=dict(question=text))
                self.assertEqual(response.json(), {"method":"Rules", "topic":topic})

    async def test_reject_extra_permissions(self):
        await self.login([SCOPE, "unexpected"])
        self.assertFalse(self.pilot.token)

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    async def test_offline_restart_watch_and_disconnect(self):
        await self.login(remember=True)
        await self.post("labels")
        await self.post("check", label="L")
        await self.post("watch")
        result = await self.post("pin")
        self.assertTrue(result.json()["pinned"])
        for value in ["fake-token", "fake-refresh", self.pilot.owner]:
            self.assertNotIn(value, result.text)
            self.assertNotIn(value.encode(), self.pilot.vault.read_bytes())
        self.pilot.reset()
        grant = dict(access_token="fake-token", expires_in=3600, refresh_token="rotated")
        with patch("connection.renew", return_value=grant) as refresh:
            cold = Pilot(self.pilot.path)
            self.addCleanup(cold.reset)
            refresh.assert_called_once_with(self.pilot.path, "fake-refresh")
            self.assertTrue(cold.monitor.watch)
            self.assertFalse(cold.monitor.desktop)
            self.assertIsNone(cold.preview)
            cold.poll()
            self.assertEqual(cold.preview["count"], 1)
            self.assertEqual(cold.monitor.changes, 0)
            self.assertIn("restored", cold.monitor.mail_note)
            cold.configure(cold.owner, "monitor_stop")
            cold.reset()
            self.pilot.__init__(self.pilot.path)
            refresh.assert_called_with(self.pilot.path, "rotated")
            self.assertFalse(self.pilot.monitor.enabled)
        with patch("live_inbox.revoke", return_value=True) as revoke:
            self.assertTrue((await self.post("disconnect")).json()["revoked"])
            revoke.assert_called_once_with("rotated")
        self.assertFalse(self.pilot.vault.exists())

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    async def test_missing_refresh_or_protection_failure(self):
        await self.login(remember=True, refresh="")
        self.assertFalse(self.pilot.token or self.pilot.vault.exists())
        with patch("connection.protected", side_effect=OSError("private")):
            await self.login(remember=True)
        self.assertFalse(self.pilot.token or self.pilot.vault.exists())

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    async def test_renewal_and_browser_binding(self):
        await self.login(remember=True)
        self.pilot.limit(90)
        old = self.pilot.expires
        with patch("connection.renew", return_value=dict(access_token="second", expires_in=3000)) as refresh:
            self.pilot.maintain()
            self.pilot.expire(old)
            self.pilot.maintain()
            refresh.assert_called_once()
        self.assertEqual(self.pilot.token, "second")
        self.client.cookies.clear()
        self.assertEqual((await self.post("renew")).status_code, 400)
        self.assertEqual((await self.post("status")).status_code, 400)

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    async def test_failure_redaction_and_retry(self):
        await self.login(remember=True)
        self.pilot.limit(90)
        with patch("connection.renew", side_effect=httpx.ReadTimeout("private")) as refresh:
            self.pilot.maintain()
            self.pilot.maintain()
            refresh.assert_called_once()
        self.assertNotIn("private", (await self.post("status")).text)
        self.pilot.expire(self.pilot.expires)
        self.assertFalse(self.pilot.token)
        with patch("connection.renew", return_value=dict(access_token="bad", scope="extra", expires_in=3600)):
            self.assertFalse((await self.post("renew")).json()["connected"])
        self.assertTrue(self.pilot.problem)

    async def test_pin_preview_skip_unchanged_and_refresh_on_removal(self):
        await self.login()
        self.assertEqual((await self.post("watch")).status_code, 400)
        await self.post("labels")
        await self.post("check", label="L")
        await self.post("watch", label="OTHER", days=30)
        version = self.pilot.version
        self.calls.clear()
        self.pilot.poll()
        self.pilot.poll()
        self.assertEqual(self.calls, ["messages"])
        self.assertEqual(self.pilot.version, version)
        self.assertEqual(self.pilot.monitor.polls, 1)
        self.assertEqual((await self.post("check", label="L")).status_code, 400)
        self.pilot.monitor.next_mail = 0
        with patch.object(Gmail, "ids", return_value=[]):
            self.pilot.poll()
        self.assertEqual(self.pilot.preview["count"], 0)
        self.assertEqual(self.pilot.monitor.changes, 1)
        self.assertGreater(self.pilot.version, version)
        await self.post("clear")
        self.assertFalse(self.pilot.monitor.watch)
        self.assertTrue(self.pilot.monitor.enabled)
        await self.post("pause")
        self.assertFalse(self.pilot.monitor.enabled)

    async def test_watch_preserves_comparison_cap_and_stops_at_expiry(self):
        await self.login()
        await self.post("labels")
        with patch.object(Gmail, "ids", return_value=[]):
            await self.post("compare", label="L")
        await self.post("watch")
        original = self.pilot.preview
        with patch.object(Gmail, "ids", return_value=list("abcdef")), patch.object(Gmail, "message") as read:
            self.pilot.poll()
            read.assert_not_called()
        self.assertIs(self.pilot.preview, original)
        self.pilot.monitor.next_mail = 0
        with patch("gmail_reader.model_info"), patch("gmail_reader.propose", return_value=Result([])) as model:
            self.pilot.poll()
            model.assert_called_once()
            self.pilot.monitor.next_mail = 0
            self.pilot.poll()
            model.assert_called_once()
        self.assertEqual(self.pilot.monitor.changes, 1)
        self.pilot.expire(self.pilot.expires)
        self.assertFalse(self.pilot.monitor.enabled)
        self.assertFalse(self.pilot.message_ids)
        self.assertIsNone(self.pilot.preview)

    async def test_background_failure_and_stop_preserve_preview(self):
        await self.login()
        await self.post("labels")
        await self.post("check", label="L")
        await self.post("watch")
        original = self.pilot.preview
        with patch.object(Gmail, "ids", side_effect=ValueError("private")):
            self.pilot.poll()
        self.assertNotIn("private", self.pilot.monitor.mail_note)
        self.assertIn("interrupted", self.pilot.monitor.mail_note)
        self.pilot.monitor.next_mail = 0
        def interrupt():
            self.pilot.configure(self.pilot.owner, "monitor_stop")
            return []
        with patch.object(Gmail, "ids", side_effect=lambda *args: interrupt()):
            self.pilot.poll()
        self.assertIs(self.pilot.preview, original)
        self.assertFalse(self.pilot.monitor.enabled)

    async def test_feedback_replaces_without_changing_deadlines_and_can_be_cleared(self):
        await self.login()
        await self.post("labels")
        await self.post("check", label="L")
        saved, = (await self.post("save")).json()["tasks"]
        self.pilot.reset()
        key = dict(task_id=saved["id"], revision=saved["revision"])
        self.assertEqual((await self.post("rate", **key, feedback="invalid")).status_code, 422)
        self.assertEqual((await self.post("rate", **key)).status_code, 409)
        for rating in ["now", "later", "irrelevant", "incorrect", "clear", "now"]:
            current, = (await self.post("rate", **key, feedback=rating)).json()["tasks"]
            self.assertEqual(current["feedback"], None if rating == "clear" else rating)
            self.assertEqual(current["state"], saved["state"])
            self.assertEqual(current["due"], saved["due"])
            self.assertEqual((await self.post("rate", **key, feedback="later")).status_code, 409)
            self.assertEqual(Pilot(self.pilot.path).status()["tasks"], [current])
            key["revision"] = current["revision"]
        await self.post("forget", **key)
        with self.pilot.tasks.transaction() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM feedback").fetchone()[0], 0)

    async def test_priority_fields_follow_task_revision_and_forget(self):
        await self.login()
        await self.post("labels")
        await self.post("check", label="L")
        task, = (await self.post("save")).json()["tasks"]
        self.assertFalse(task["important"])
        self.assertIsNone(task["minutes"])
        key = dict(task_id=task["id"], revision=task["revision"], title="Send records")
        for bad in [0, 1441, True, "20"]:
            self.assertEqual((await self.post("edit", **key, minutes=bad)).status_code, 422)
        task, = (await self.post("edit", **key, important=True, minutes=35)).json()["tasks"]
        self.assertEqual((await self.post("edit", **key, minutes=10)).status_code, 409)
        cold = Pilot(self.pilot.path)
        self.assertEqual(cold.status()["tasks"], [task])
        self.assertTrue(task["important"])
        self.assertEqual(task["minutes"], 35)
        key["revision"] = task["revision"]
        task, = (await self.post("edit", **key, minutes=None)).json()["tasks"]
        self.assertIsNone(task["minutes"])
        self.assertTrue(task["important"])
        await self.post("forget", task_id=task["id"], revision=task["revision"])
        with self.pilot.tasks.transaction() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM planning").fetchone()[0], 0)

    async def test_save_correct_and_reload_without_mail_or_session(self):
        await self.login()
        await self.post("labels")
        await self.post("check", label="L")
        path = self.pilot.tasks.path
        self.assertFalse(path.exists())
        saved = (await self.post("save")).json()
        task, = saved["tasks"]
        self.assertEqual(saved["preview"]["groups"][0]["saved"], [task["id"]])
        self.assertEqual((await self.post("save")).status_code, 409)
        key = dict(task_id=task["id"], revision=task["revision"])
        updated = await self.post("edit", **key, title="Send records", due="2030-01-01T05:00:00-05:00")
        self.assertEqual(updated.json()["tasks"][0]["due"], "2030-01-01T10:00:00+00:00")
        self.assertEqual((await self.post("complete", **key)).status_code, 409)
        again = (await self.post("check", label="L")).json()
        self.assertEqual(again["tasks"], updated.json()["tasks"])
        self.assertEqual((await self.post("clear")).json()["tasks"], again["tasks"])
        cold = Pilot(self.pilot.path)
        self.assertFalse(cold.status()["connected"])
        self.assertEqual(cold.status()["tasks"], again["tasks"])
        for private in (b"test@example.org", b"fake-token", b"Please submit", b"fictional-secret"):
            self.assertNotIn(private, path.read_bytes())

    async def test_dismiss_reopen_snooze_complete_and_forget(self):
        await self.login()
        await self.post("labels")
        await self.post("check", label="L")
        task, = (await self.post("dismiss")).json()["tasks"]
        self.assertEqual(task["state"], "dismissed")
        self.pilot.reset()
        self.client.cookies.clear()
        for action, state, kwargs in [
                ("restore", "active", {}), ("edit", "active", dict(title="Revised", due=None)),
                ("snooze", "active", dict(wake="2099-01-01T10:00:00Z")), ("complete", "done", {}),
                ("restore", "active", {}), ("archive", "dismissed", {})]:
            task, = (await self.post(action, task_id=task["id"], revision=task["revision"], **kwargs)).json()["tasks"]
            self.assertEqual(task["state"], state)
            self.assertEqual(bool(task["wake"]), action == "snooze")
        result = await self.post("forget", task_id=task["id"], revision=task["revision"])
        self.assertEqual(result.json()["tasks"], [])
        self.assertFalse(Pilot(self.pilot.path).status()["tasks"])

    async def test_snooze_and_due_validation(self):
        await self.login()
        await self.post("labels")
        await self.post("check", label="L")
        task, = (await self.post("save")).json()["tasks"]
        key = dict(task_id=task["id"], revision=1)
        for when in ("2000-01-01T00:00Z", "2099-01-01T00:00Z", "invalid"):
            self.assertEqual((await self.post("snooze", **key, wake=when)).status_code, 409)
        self.assertEqual((await self.post("edit", **key, title="Fix", due="2030-01-01")).status_code, 409)
        self.assertEqual((await self.post("status")).json()["tasks"], [task])

    async def test_link_identity_is_scoped_to_account_action_and_source(self):
        await self.login()
        await self.post("labels")
        await self.post("check", label="L")
        preview = self.pilot.preview
        group = preview["groups"][0]
        preview["items"].append(dict(preview["items"][0], source="second"))
        group["indices"].append(1)
        task, = (await self.post("save")).json()["tasks"]
        group["method"] = "model"
        group["indices"] = [1]
        def matches(account):
            return self.pilot.tasks.snapshot(account, preview)[1]["groups"][0]
        self.assertEqual(matches(self.pilot.account)["saved"], [task["id"]])
        self.assertEqual(matches("different")["saved"], [])
        preview["items"][0]["source"] = "new"
        group["indices"] = [0, 1]
        self.assertTrue(matches(self.pilot.account)["partial"])
        self.assertEqual((await self.post("dismiss")).status_code, 409)
        group["action"] = "Send references"
        self.assertEqual(matches(self.pilot.account)["saved"], [])

    async def test_receipt_refetched_only_for_selected_group(self):
        await self.login()
        await self.post("labels")
        batch = [
            ("t", dict(id="a", body="Complete your assessment.", received_at="2027-01-01T12:00:00Z")),
            ("t", dict(id="b", body="Your assessment is complete.", received_at="2027-01-02T12:00:00Z")),
        ]
        with patch.object(Gmail, "ids", return_value=["a", "b"]), patch.object(
                Gmail, "message", side_effect=batch + [batch[1]]) as fetch:
            preview = (await self.post("check", label="L")).json()["preview"]
            self.assertEqual(preview["groups"][0]["state"], "Completed")
            self.assertNotIn("Your assessment is complete.", json.dumps(preview))
            self.assertEqual((await self.post("receipt", index=1)).status_code, 400)
            self.assertEqual((await self.post("receipt")).json()["quote"], "Your assessment is complete.")
            fetch.assert_called_with("b", "L")
            await self.post("pause")
            self.assertEqual((await self.post("receipt")).status_code, 400)

    async def test_preview_evidence_and_failed_refresh(self):
        await self.login()
        self.assertEqual((await self.post("check", label="INBOX")).status_code, 400)
        self.assertEqual((await self.post("labels")).json()["labels"], {"L": "Pilot"})
        result = await self.post("check", label="L")
        self.assertEqual(result.headers["cache-control"], "no-store")
        self.assertNotIn("fake-token", result.text)
        self.assertNotIn("Please submit", result.text)
        preview = result.json()["preview"]
        self.assertEqual(preview["items"][0]["action"], "Submit transcript")
        self.assertEqual(self.calls, ["profile", "labels", "messages", "a"])
        self.assertTrue((await self.post("source")).json()["quote"].startswith("Please submit"))
        self.changed = True
        self.assertEqual((await self.post("check", label="L")).status_code, 400)
        self.assertEqual((await self.post("status")).json()["preview"], preview)
        self.assertEqual((await self.client.get("/api/state")).json(), self.state)
        self.assertIsNone((await self.post("clear")).json()["preview"])

    async def test_pause_disconnect_and_other_browser(self):
        await self.login()
        await self.post("pause")
        self.assertEqual((await self.post("labels")).status_code, 400)
        self.assertFalse(self.calls)
        await self.post("resume")
        with patch("live_inbox.revoke", return_value=False):
            result = (await self.post("disconnect")).json()
        self.assertFalse(result["connected"] or result["revoked"])
        await self.login()
        self.client.cookies.clear()
        self.assertEqual((await self.post("status")).status_code, 400)
        self.pilot.expire(self.pilot.expires)
        self.assertFalse(self.pilot.token)

    async def test_interrupt_inflight_scan(self):
        await self.login()
        await self.post("labels")
        with patch.object(Gmail, "ids", side_effect=lambda *_: (self.pilot.reset(), ["a"])[1]):
            self.assertEqual((await self.post("check", label="L")).status_code, 400)
        self.assertEqual(self.calls, ["profile", "labels"])
        self.assertIsNone(self.pilot.preview)

    async def test_compare_same_snapshot_no_double_count_on_failure(self):
        await self.login()
        await self.post("labels")
        with patch("gmail_reader.model_info") as info, patch("gmail_reader.propose") as model:
            rules = (await self.post("check", label="L")).json()["preview"]
            model.assert_not_called()
            info.assert_not_called()
            self.calls.clear()
            model.return_value = Result([], review="sensitive error")
            result = await self.post("compare", label="L")
            self.assertNotIn("sensitive error", result.text)
            self.assertEqual(self.calls, ["messages", "a"])
            preview = result.json()["preview"]
            self.assertEqual(preview["comparison"]["failed"], 1)
            rule, failed = preview["items"]
            self.assertEqual(rule["action"], rules["items"][0]["action"])
            self.assertFalse(failed["task"])
            self.assertTrue(failed["failed"])
            self.assertEqual(rule["thread"], failed["thread"])

    async def test_comparison_cap_before_body_reads(self):
        await self.login()
        await self.post("labels")
        with patch.object(Gmail, "ids", return_value=list("abcdef")), patch("gmail_reader.model_info") as info:
            self.assertEqual((await self.post("compare", label="L")).status_code, 400)
            info.assert_not_called()
            self.assertEqual(self.calls, ["profile", "labels"])

    def test_live_evidence_and_local_aliases(self):
        thread = dict(messages=[dict(id="private-id", received_at="2026-01-01T12:00:00+00:00",
                                     body="Book an interview at https://example.org/secret or a@b.com")])

        def api(path, payload):
            self.assertEqual(path, "chat")
            for hidden in ("private-id", "example.org", "a@b.com", "2026-01-01"):
                self.assertNotIn(hidden, json.dumps(payload))
            event = dict(line=1, action="schedule interview", kind="request")
            return dict(model=payload["model"], done_reason="stop", prompt_eval_count=100,
                        eval_count=12, message=dict(content=json.dumps(dict(events=[event]))))

        result = propose(thread, api, live=True)
        self.assertIsNone(result.review)
        self.assertEqual(result.events[0].source, "private-id")
        self.assertIsNone(result.events[0].due)

    def test_message_limit(self):
        gmail = Gmail("fake", httpx.MockTransport(lambda _: httpx.Response(
            200, json={"messages": [{"id": str(i)} for i in range(50)], "nextPageToken": "more"})))
        self.addCleanup(gmail.client.close)
        with self.assertRaises(InboxError):
            gmail.ids("L", 7)

    def test_mime(self):
        html = part("<script>skip</script><p>Hello</p><blockquote>old</blockquote>", "text/html")
        self.assertEqual(body(html), "Hello")
        parts = [dict(part("skip"), filename="attachment.txt"), html, part("Good\n> old")]
        self.assertEqual(body(dict(mimeType="multipart/mixed", parts=parts)), "Good")
