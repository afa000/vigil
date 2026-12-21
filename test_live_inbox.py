"""Exercise the pilot with fictional OAuth grants and Gmail responses only."""
import base64
import json
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

if not all(find_spec(pkg) for pkg in ("fastapi", "httpx", "pydantic", "google_auth_oauthlib")):
    raise unittest.SkipTest("Install requirements-dashboard.txt for Gmail tests")

import httpx

from dashboard_api import create_app
from gmail_reader import Gmail, InboxError, body
from live_inbox import Pilot, SCOPE


def part(text, mime="text/plain"):
    return dict(mimeType=mime, body=dict(data=base64.urlsafe_b64encode(text.encode()).decode()))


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

    def mail(self, request):
        self.assertEqual(request.method, "GET")
        self.assertEqual(request.url.host, "gmail.googleapis.com")
        self.assertEqual(request.headers["Authorization"], "Bearer fake-token")
        endpoint = request.url.path.split("/")[-1]
        self.calls.append(endpoint)
        if endpoint == "labels":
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

    async def login(self, scopes=(SCOPE,)):
        result = await self.post("connect")
        self.assertNotIn("fictional-secret", result.text)
        query = parse_qs(urlsplit(result.json()["url"]).query)
        self.assertEqual(query["scope"], [SCOPE])
        self.assertEqual(query["code_challenge_method"], ["S256"])
        self.assertEqual(query["access_type"], ["online"])
        grant = dict(access_token="fake-token", scope=list(scopes), expires_in=3500)
        with patch.object(self.pilot.flow, "fetch_token", return_value=grant) as exchange:
            callback = "/oauth/gmail?code=fake&state="
            await self.client.get(callback + "invalid")
            exchange.assert_not_called()
            response = await self.client.get(callback + query["state"][0])
            self.assertEqual(response.status_code, 303)
            self.assertEqual(response.headers["referrer-policy"], "no-referrer")
            exchange.assert_called_once()
        self.assertFalse(self.calls)

    async def test_reject_extra_permissions(self):
        await self.login([SCOPE, "unexpected"])
        self.assertFalse(self.pilot.token)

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
        self.assertEqual(self.calls, ["labels", "messages", "a"])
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
        self.assertEqual(self.calls, ["labels"])
        self.assertIsNone(self.pilot.preview)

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
