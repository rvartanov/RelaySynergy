"""Private, synthetic credentials only. No account, external provider or network needed."""

import asyncio
import hashlib
import json
import secrets
from unittest.mock import AsyncMock, patch
from urllib.parse import urlsplit

import cbor2
import pyotp
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from webauthn.helpers import bytes_to_base64url as b64

import auth
import server as s
import test_relay


class OwnerTests(test_relay.WebFixture):
    def test_bootstrap_and_recovery(self):
        self.assertEqual(
            self.client.get("/health").json(),
            {
                "ready": True,
                "status": "pass",
                "checks": {"sign-in": [{"status": "pass"}]},
            },
        )
        raw = self.owner.db.read_bytes()
        self.assertNotIn(self.otp.secret.encode(), raw)
        self.assertNotIn(self.password.encode(), raw)
        self.assertIn(b"argon2id", raw)
        self.login()
        old = self.client.cookies.get(self.owner.cookie)
        self.assertNotIn(old.encode(), self.owner.db.read_bytes())
        otp = pyotp.TOTP(pyotp.random_base32())
        with self.assertRaises(ValueError):
            self.owner.provision("other", self.password, otp.secret, otp.now())
        self.assertTrue(self.client.get("/info").json()["ok"])
        self.owner.provision(
            "other", self.password, otp.secret, otp.now(), recover=True
        )
        self.assertEqual(self.client.post("/ask", json={}).status_code, 401)
        self.owner.key_path.write_bytes(secrets.token_bytes(32))
        broken = self.client.get("/health")
        self.assertEqual((broken.status_code, broken.json()["ready"]), (503, False))
        self.assertEqual(broken.json()["status"], "fail")
        self.assertEqual(self.client.post("/auth/password", json={}).status_code, 503)

    def test_session_and_csrf(self):
        self.primary()
        first = self.client.cookies.get(self.owner.cookie)
        self.assertEqual(self.client.get("/info").json()["auth"], "second")
        self.assertEqual(self.client.get("/api/settings").status_code, 401)
        self.assertEqual(self.client.post("/ask", json={}).status_code, 401)
        self.assertNotEqual(self.client.post("/unlock", json={}).status_code, 200)
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect("/audio"):
                self.fail("Audio before MFA")
        self.assertEqual(
            self.client.post("/auth/passkey/register/options", json={}).status_code, 401
        )
        self.assertEqual(
            self.client.post("/auth/totp", json={"code": "bad"}).status_code, 403
        )
        code = self.otp.now()
        self.assertEqual(
            self.client.post("/auth/totp", json={"code": code}).status_code, 200
        )
        second = self.client.cookies.get(self.owner.cookie)
        self.assertNotEqual(first, second)
        self.assertEqual(
            self.client.post("/logout", headers={"X-Relay": "0"}).status_code, 403
        )
        self.assertEqual(
            self.client.get("/info", headers={"host": "wrong.invalid"}).status_code, 400
        )
        self.assertEqual(self.client.post("/mcp/", json={}).status_code, 401)
        self.assertEqual(self.client.post("/logout").status_code, 200)
        # Same domain as the server's cookie, so the next sign-in replaces it as a browser would.
        self.client.cookies.set(
            self.owner.cookie, second, domain=urlsplit(s.origin).hostname
        )
        self.assertNotIn("ok", self.client.get("/info").json())
        self.primary()
        self.assertEqual(
            self.client.post("/auth/totp", json={"code": code}).status_code, 403
        )

    def test_status_headers_and_expiry(self):
        url = "https://relay.example"
        fixture = auth.OwnerAuth(url, self.owner.db.parent, self.owner.key_path)
        with self.assertRaises(ValueError):
            auth.OwnerAuth(
                "http://relay.example", self.owner.db.parent, self.owner.key_path
            )
        with patch.object(s, "origin", url), patch.object(s.app.state, "auth", fixture):
            c = TestClient(s.app, base_url=url, headers={"origin": url, "X-Relay": "1"})
            r = c.post(
                "/auth/password", json={"username": "owner", "password": self.password}
            )
            self.assertEqual(r.status_code, 200)
            for attr in (
                "__Host-relay=",
                "Secure",
                "HttpOnly",
                "SameSite=lax",
                "Path=/",
            ):
                self.assertIn(attr, r.headers["set-cookie"])
            self.assertEqual(r.headers["x-content-type-options"], "nosniff")
            self.assertEqual(r.headers["x-robots-tag"], "noindex, nofollow")
            self.assertEqual(r.headers["cache-control"], "no-store")
            self.assertIn(
                "frame-ancestors 'none'", r.headers["content-security-policy"]
            )
            with self.owner.open() as db:
                db.execute("UPDATE sessions SET expires=1")
            self.assertEqual(
                c.post("/auth/totp", json={"code": self.otp.now()}).status_code, 401
            )

    def test_throttle_persists(self):
        self.primary()
        for _ in range(8):
            self.assertEqual(
                self.client.post("/auth/totp", json={"code": "bad"}).status_code, 403
            )
        self.assertEqual(
            self.client.post("/auth/totp", json={"code": self.otp.now()}).status_code,
            429,
        )
        with self.owner.open() as db:
            db.execute("UPDATE failures SET stamp=0")
        self.assertEqual(
            self.client.post("/auth/totp", json={"code": self.otp.now()}).status_code,
            200,
        )

    def test_oidc_still_requires_mfa(self):
        identity = AsyncMock()
        with (
            patch.object(s, "oidc", True),
            patch.object(s, "email", "owner@example.invalid"),
            patch.object(s, "oauth", identity),
        ):
            claims = {"email": s.email, "email_verified": False}
            identity.chatgpt.authorize_access_token.return_value = {"userinfo": claims}
            self.assertEqual(self.client.get("/callback").status_code, 403)
            claims["email_verified"] = True
            self.assertEqual(
                self.client.get("/callback", follow_redirects=False).status_code, 307
            )
            self.assertEqual(self.client.get("/info").json()["auth"], "second")
            self.assertEqual(self.client.post("/ask", json={}).status_code, 401)

    def test_passkey_roundtrip(self):
        # Exercise the actual WebAuthn library with an ephemeral ES256 authenticator.
        self.login()
        key = ec.generate_private_key(ec.SECP256R1())
        point = key.public_key().public_numbers()
        public = cbor2.dumps(
            {
                1: 2,
                3: -7,
                -1: 1,
                -2: point.x.to_bytes(32, "big"),
                -3: point.y.to_bytes(32, "big"),
            }
        )
        credential = secrets.token_bytes(32)
        public_fields = {
            "id": b64(credential),
            "rawId": b64(credential),
            "type": "public-key",
        }
        rp_hash = hashlib.sha256(self.owner.rp.encode()).digest()

        def options(op):
            # Signing in used the current code, so registering takes the next one.
            r = self.client.post(f"/auth/passkey/{op}/options", json={"code": self.otp.at(self.otp_now() + 30)})
            self.assertEqual(r.status_code, 200, r.text)
            return r.json()

        def client_data(kind, opts):
            return json.dumps(
                {
                    "type": "webauthn." + kind,
                    "challenge": opts["challenge"],
                    "origin": s.origin,
                }
            ).encode()

        create = options("register")
        self.assertEqual(
            create["authenticatorSelection"]["userVerification"], "required"
        )
        attested = bytes(16) + len(credential).to_bytes(2, "big") + credential + public
        attestation = cbor2.dumps(
            {
                "fmt": "none",
                "attStmt": {},
                "authData": rp_hash + b"\x45" + bytes(4) + attested,
            }
        )
        response = {
            "clientDataJSON": b64(client_data("create", create)),
            "attestationObject": b64(attestation),
        }
        r = self.client.post(
            "/auth/passkey/register/finish",
            json={**public_fields, "response": response},
        )
        self.assertEqual(r.status_code, 200, r.text)
        self.client.post("/logout")
        self.primary()

        def assertion(opts, flags):
            data = client_data("get", opts)
            state = rp_hash + bytes([flags]) + (1).to_bytes(4, "big")
            sig = key.sign(
                state + hashlib.sha256(data).digest(), ec.ECDSA(hashes.SHA256())
            )
            response = {
                "userHandle": create["user"]["id"],
                "clientDataJSON": b64(data),
                "authenticatorData": b64(state),
                "signature": b64(sig),
            }
            return self.client.post(
                "/auth/passkey/verify/finish",
                json={**public_fields, "response": response},
            )

        with patch.object(auth, "new_challenge", return_value=bytes(8) + secrets.token_bytes(32)):
            expired = options("verify")
        self.assertEqual(assertion(expired, 5).status_code, 403)
        challenge = options("verify")
        self.assertEqual(
            assertion(challenge, 1).status_code, 403
        )  # presence without verification
        self.assertEqual(assertion(challenge, 5).status_code, 403)  # challenge consumed
        self.assertEqual(assertion(options("verify"), 5).status_code, 200)
        self.assertTrue(self.client.get("/info").json()["ok"])
        with self.owner.open() as db:
            self.assertEqual(
                db.execute("SELECT counter FROM passkeys").fetchone()[0], 1
            )

    def test_new_passkey_needs_an_unused_code(self):
        code = self.otp.now()
        self.primary()
        self.assertEqual(self.client.post("/auth/totp", json={"code": code}).status_code, 200)
        for body in ({}, {"code": code}):
            r = self.client.post("/auth/passkey/register/options", json=body)
            self.assertEqual(r.status_code, 403)
            self.assertIn("Passkey not added", r.json()["detail"])

    def test_challenge_expires(self):
        challenge = auth.new_challenge()
        self.assertTrue(auth.fresh(challenge))
        with patch.object(auth.time, "time", return_value=auth.time.time() + auth.STEP_SECONDS + 1):
            self.assertFalse(auth.fresh(challenge))
        self.assertFalse(auth.fresh(None))

    def test_one_client_cannot_lock_out_another(self):
        def client(address):
            return TestClient(s.app, base_url=s.origin, client=(address, 1),
                              headers={"origin": s.origin, "X-Relay": "1"})

        def attempt(address, password="wrong"):
            return client(address).post(
                "/auth/password", json={"username": "owner", "password": password}).status_code

        # Addresses in one IPv6 /64 are one client.
        codes = [attempt(f"2001:db8::{n}") for n in range(1, 14)]
        self.assertEqual(codes, [403] * 8 + [429] * 5)
        self.assertEqual(attempt("192.0.2.1", self.password), 200)
        with self.owner.open() as db:
            db.executemany("INSERT INTO failures VALUES(?,?)",
                           [(f"client-{n}", self.otp_now()) for n in range(auth.TOTAL_FAILURES)])
        self.assertEqual(attempt("192.0.2.1", self.password), 429)

    def test_wrong_codes_have_their_own_total(self):
        self.primary()
        with self.owner.open() as db:
            db.executemany("INSERT INTO failures VALUES(?,?)",
                           [(f"code:client-{n}", self.otp_now()) for n in range(auth.CODE_FAILURES)])
        self.assertEqual(self.client.post("/auth/totp", json={"code": self.otp.now()}).status_code, 429)
        # Password and passkey stay open: 409 means only that no passkey exists yet.
        self.assertEqual(self.client.post("/auth/passkey/verify/options", json={}).status_code, 409)
        self.primary()

    def test_dropped_upload_gets_an_answer(self):
        sent = []

        async def receive():
            return {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)

        host = urlsplit(s.origin).netloc.encode()
        scope = {"type": "http", "method": "POST", "path": "/ask", "raw_path": b"/ask", "query_string": b"",
                 "headers": [(b"host", host), (b"origin", s.origin.encode()), (b"x-relay", b"1")]}
        asyncio.run(s.app(scope, receive, send))

    def test_body_is_bounded_and_read_before_the_session_check(self):
        self.login()
        self.assertEqual(self.client.post("/ask", content=b"x" * (s.BODY_LIMIT + 1)).status_code, 413)

        def chunks():
            for _ in range(3):
                yield b"x" * (s.BODY_LIMIT // 2)

        self.assertEqual(self.client.post("/ask", content=chunks()).status_code, 413)
        body = json.dumps({"agent": "Demo", "text": "hello"}).encode()

        def slow():
            yield body[:5]
            with self.owner.open() as db:
                db.execute("DELETE FROM sessions")
            yield body[5:]

        self.assertEqual(self.client.post("/ask", content=slow()).status_code, 401)

    def test_unfinished_body_times_out(self):
        sent = []

        async def receive():
            await asyncio.sleep(5)

        async def send(message):
            sent.append(message)

        with patch.object(s, "BODY_SECONDS", 0.01):
            asyncio.run(s.WholeBody(None)({"type": "http", "method": "POST"}, receive, send))
        self.assertEqual(sent[0]["status"], 408)

    def connect(self):
        r = self.client.post("/connect/route0")
        self.assertEqual(r.json(), {"url": "https://provider.invalid/authorize"})

    def test_oauth_callback_bound_and_clears_history(self):
        from fastapi.responses import RedirectResponse
        from unittest.mock import Mock
        import providers as pr

        self.login()
        provider = Mock()
        provider.authorize_redirect = AsyncMock(
            return_value=RedirectResponse("https://provider.invalid/authorize"))
        provider.authorize_access_token = AsyncMock(return_value={})
        registry = Mock()
        registry.create_client.return_value = provider
        with (
            patch.object(s, "oauth", registry),
            patch.dict(s.connections, {"route0": "test"}),
            patch.dict(pr.tokens),
            patch.dict(pr.history),
            patch.dict(s.app.state.oauth_pending),
        ):
            self.assertEqual(self.client.get("/return/route0").status_code, 403)
            # A link or another site cannot start a connection.
            self.assertEqual(self.client.get("/connect/route0").status_code, 404)
            self.assertEqual(
                self.client.post("/connect/route0", headers={"origin": "https://other.invalid"}).status_code, 403)
            self.connect()
            self.assertEqual(self.client.get("/return/route0").status_code, 403)
            provider.authorize_access_token.return_value = {
                "access_token": secrets.token_urlsafe(32)
            }
            self.connect()
            s.app.state.oauth_pending.pop("test")
            self.assertEqual(self.client.get("/return/route0").status_code, 403)
            pr.history["web", "test"] = ["previous"]
            pr.history["mcp", "test"] = ["previous"]
            self.connect()
            self.assertEqual(
                self.client.get("/return/route0", follow_redirects=False).status_code,
                307,
            )
            self.assertIn("test", pr.tokens)
            self.assertNotIn(("web", "test"), pr.history)
            self.assertNotIn(("mcp", "test"), pr.history)
            self.assertEqual(self.client.get("/return/route0").status_code, 403)
            self.client.post("/logout")
            self.assertNotIn("test", pr.tokens)

    def test_static_boundary(self):
        from pathlib import Path

        root = Path(s.__file__).resolve().parent
        with self.assertRaises(ValueError):
            auth.OwnerAuth(s.origin, root / "web" / "state", self.owner.key_path)
        with self.assertRaises(ValueError):
            auth.OwnerAuth(s.origin, self.owner.db.parent, root / "auth.key")
        self.assertEqual(self.client.get("/").status_code, 200)
        for file in s.PublicAssets.files:
            self.assertEqual(self.client.get("/" + file).status_code, 200)
        self.assertEqual(self.client.get("/state/auth.db").status_code, 404)
