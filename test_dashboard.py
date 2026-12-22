"""Optional dashboard API tests. Run in the environment with requirements-dashboard.txt."""
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

if not all(find_spec(pkg) for pkg in ("fastapi", "httpx", "pydantic", "google_auth_oauthlib")):
    raise unittest.SkipTest("Install requirements-dashboard.txt for the dashboard suite")

from httpx import ASGITransport, AsyncClient

from dashboard_api import create_app
from live_inbox import Pilot
from reminders import open_store


class DashboardTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "dashboard.sqlite"
        self.client = self.connect()
        self.state = (await self.client.get("/api/state")).json()

    def connect(self):
        app = create_app(self.path, None, pilot=Pilot(self.path.with_name("disabled.json")))
        client = AsyncClient(transport=ASGITransport(app=app),
                             base_url="http://127.0.0.1:8765")
        self.addAsyncCleanup(client.aclose)
        return client

    def item(self, key):
        return next(t for t in self.state["tasks"] if t["key"] == key)

    async def send(self, action, key=None, status=200, **kwargs):
        payload = {"action": action, "version": self.state["version"]}
        if key:
            row = self.item(key)
            payload.update(task=row["task"], revision=row["revision"])
        result = await self.client.post("/api/command", json={**payload, **kwargs},
                                        headers={"X-Vigil": self.state["token"]})
        self.assertEqual(result.status_code, status, result.text)
        if status == 200:
            self.state = result.json()

    async def test_same_origin_and_write_token(self):
        for headers in ({"Host": "outside.example"}, {"Origin": "https://outside.example"}):
            self.assertIn((await self.client.get("/api/state", headers=headers)).status_code, (400, 403))
        response = await self.client.post("/api/command", json={"version": 1, "action": "reset"})
        self.assertEqual(response.status_code, 403)
        await self.send("add", title="Test", at="2027-01-14T21:30", unexpected=1, status=422)

    async def test_correct_reopen_and_reject_stale_edits(self):
        self.assertIsNone(self.item("atlas")["due"])
        await self.send("correct", "atlas", at="2027-01-14T21:00")
        self.client = self.connect()
        self.state = (await self.client.get("/api/state")).json()
        task = self.item("atlas")
        self.assertEqual(task["run_at"], "2027-01-14T20:00:00-05:00")
        self.assertEqual(task["revision"], 2)
        self.assertIn("soon", task["messages"][0]["body"])
        await self.send("done", "atlas", version=1, status=409)
        await self.send("correct", "atlas", revision=1, at="2027-01-14T22:00", status=409)
        self.assertEqual((await self.client.get("/api/state")).json(), self.state)

    async def test_snooze_survives_mode_change_and_completion(self):
        await self.send("snooze", "meridian", at="2027-01-14T19:45", status=400)
        await self.send("snooze", "meridian", at="2027-01-14T19:25")
        await self.send("start", minutes=30)
        await self.send("stop")
        self.assertEqual(self.item("meridian")["run_at"][11:16], "19:25")
        await self.send("done", "meridian")
        await self.send("advance", minutes=60)
        self.assertIsNone(self.item("meridian")["run_at"])
        self.assertEqual(self.item("meridian")["group"], "completed")
        self.assertFalse(any(e["kind"] == "alert" for e in self.state["history"]))

    async def test_preview_matches_modes_and_never_writes(self):
        for mode, expected in (("strict", "HOLD"), ("urgent", "ALERT")):
            self.assertEqual(self.state["previews"]["60"][mode][0]["decision"], expected)
        self.assertEqual((await self.client.get("/api/state")).json(), self.state)
        await self.send("start", minutes=60)
        self.assertEqual(self.item("meridian")["group"], "held")
        await self.send("advance", minutes=60)
        self.assertEqual(self.item("meridian")["group"], "review")
        self.assertFalse(any(e["kind"] == "alert" for e in self.state["history"]))
        await self.send("reset")
        await self.send("start", minutes=60, urgent=True)
        await self.send("advance", minutes=60)
        alerts = [e for e in self.state["history"] if e["kind"] == "alert"]
        self.assertEqual([a["task"] for a in alerts], [self.item("meridian")["task"]])

    async def test_pause_catch_up_and_extension_replace_check(self):
        await self.send("pause")
        await self.send("advance", minutes=60)
        self.assertEqual(self.item("juniper")["revision"], 1)
        self.assertEqual(self.state["synced"][11:16], "19:00")
        await self.send("resume")
        assessment = self.item("juniper")
        self.assertEqual(assessment["previous"][11:16], "20:45")
        self.assertEqual(assessment["run_at"][11:16], "21:30")
        self.assertEqual(len(assessment["messages"]), 2)
        self.assertFalse(any(e["kind"] == "alert" for e in self.state["history"]))
        await self.send("advance", minutes=120)
        self.assertEqual(self.item("juniper")["group"], "alerted")

    async def test_extension_cannot_overwrite_manual_deadline(self):
        await self.send("correct", "juniper", at="2027-01-14T22:00")
        await self.send("advance", minutes=30)
        item = self.item("juniper")
        self.assertEqual(item["due"][11:16], "22:00")
        self.assertNotEqual(item["source"], item["messages"][0]["id"])

    async def test_return_to_alerted_time_does_not_promise_another_warning(self):
        await self.send("advance", minutes=5)
        await self.send("correct", "meridian", at="2027-01-14T20:30")
        await self.send("correct", "meridian", at="2027-01-14T19:45")
        self.assertEqual(self.item("meridian")["group"], "alerted")
        self.assertEqual(self.state["previews"]["30"]["urgent"], [])
        await self.send("advance", minutes=15)
        self.assertEqual(sum(e["kind"] == "alert" for e in self.state["history"]), 1)

    async def test_manual_deadlines_and_reset(self):
        await self.send("add", title=" ", at="2027-01-15T14:00", status=400)
        await self.send("add", title="Read", at="2027-01-14T18:00", status=400)
        await self.send("add", title="Read", at="2027-01-15T14:00")
        self.assertEqual(len(self.state["tasks"]), 7)
        await self.send("reset")
        self.assertEqual(len(self.state["tasks"]), 6)
        self.assertEqual(self.state["version"], 3)

    async def test_storage_rolls_back_related_writes_together(self):
        with open_store(self.path) as store:
            with self.assertRaises(ValueError), store.transaction():
                store.pause(True)
                store.close_task("unknown", 1)
            self.assertFalse(store.settings()["paused"])
