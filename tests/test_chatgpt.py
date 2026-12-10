from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import parse_qs, urlsplit

from library.chatgpt import ChatGPTSession, SCOPES


class ChatGPTSessionTests(unittest.TestCase):
    def test_login_enable_refresh_and_restart_with_credit_gate(self):
        now = [1000]
        grant = {"token_type": "Bearer", "access_token": "first", "refresh_token": "refresh-first",
                 "expires_in": 3600, "scope": SCOPES, "id_token": "fake-id"}
        calls = []

        def transport(url, form=None, access=None):
            calls.append((url, form, access))
            if url.endswith("/models"):
                return {"models": [{"slug": "unit-test-mini", "visibility": "list"}]}
            if form["grant_type"] == "refresh_token":
                return {**grant, "access_token": "second", "refresh_token": "refresh-second"}
            return grant

        with TemporaryDirectory() as tmp:
            callback = "http://127.0.0.1:8765/auth/callback"
            def session():
                return ChatGPTSession(Path(tmp), callback, transport,
                                      lambda token, client, nonce: {"sub": "user", "email": "user@example.test"},
                                      clock=lambda: now[0])
            auth = session()
            params = parse_qs(urlsplit(auth.begin()).query)
            self.assertEqual(params["code_challenge_method"], ["S256"])
            with self.assertRaises(ValueError):
                auth.complete({"state": "wrong"})
            self.assertEqual(calls, [])
            auth.complete({"state": params["state"][0], "code": "test-code", "client_id": "oaiapp_test"})
            self.assertEqual(calls[0][1]["redirect_uri"], callback)
            with self.assertRaises(ValueError):
                auth.inference()
            auth.enable()
            self.assertEqual(auth.inference(), ("first", "unit-test-mini"))
            now[0] += 3600
            self.assertEqual(auth.inference()[0], "second")
            self.assertEqual(auth.saved["refresh"], "refresh-second")
            restored = session()
            self.assertTrue(restored.status()["connected"])
            self.assertEqual(restored.status()["mode"], "subscription")
            self.assertEqual(restored.inference(), ("second", "unit-test-mini"))

    def test_sign_in_denial_never_exchanges_code(self):
        def unexpected(*args, **kwargs):
            self.fail("Token endpoint must not be called")

        with TemporaryDirectory() as tmp:
            auth = ChatGPTSession(Path(tmp), "http://127.0.0.1:8765/auth/callback", unexpected)
            state = parse_qs(urlsplit(auth.begin()).query)["state"][0]
            with self.assertRaises(ValueError):
                auth.complete({"state": state, "error": "access_denied"})
            self.assertFalse(auth.status()["connected"])
