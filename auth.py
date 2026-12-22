"""One private owner. Operator bootstrap only; no online reset or demo bypass."""

import argparse
import getpass
import hashlib
import ipaddress
import json
import logging
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import pyotp
import webauthn
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException, Request, Response
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialCreationOptions,
    PublicKeyCredentialDescriptor,
    PublicKeyCredentialRequestOptions,
    UserVerificationRequirement,
)

import relay_audit

HASHER = PasswordHasher()
STEP_SECONDS = 300
SESSION_SECONDS = 14 * 86400
# Failed attempts in ten minutes. One client must never be able to lock the owner out, so the
# total only stops an attack spread over many clients.
CLIENT_FAILURES = 8
TOTAL_FAILURES = 100
# Six digits are guessable, so wrong authenticator codes keep their own low total. Reaching it
# takes the password first, and signing in with a passkey still works.
CODE_FAILURES = 10
router = APIRouter()
SCHEMA = """
CREATE TABLE IF NOT EXISTS owner (
    id INTEGER PRIMARY KEY CHECK(id=1), handle BLOB UNIQUE NOT NULL,
    name TEXT NOT NULL, password TEXT NOT NULL, seed BLOB NOT NULL,
    last_counter INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
    digest BLOB PRIMARY KEY, phase TEXT NOT NULL, created INTEGER NOT NULL,
    expires INTEGER NOT NULL, challenge BLOB, purpose TEXT);
CREATE TABLE IF NOT EXISTS passkeys (
    id BLOB PRIMARY KEY, public_key BLOB NOT NULL, counter INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS failures (
    client TEXT NOT NULL, stamp INTEGER NOT NULL);
"""


def audit(action, outcome, client="-", actor="owner"):
    relay_audit.record(action, outcome, actor=actor, client=client, level=logging.WARNING)


def digest(value):
    return hashlib.sha256(value.encode()).digest()


def client_key(req):
    """The address that failures count against; one IPv6 network counts as one client."""
    host = req.client.host if req.client else "-"
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return "invalid"  # never log text that a caller may have chosen
    if address.version == 4:
        return host
    if address.ipv4_mapped:
        return str(address.ipv4_mapped)
    return str(ipaddress.ip_network((int(address), 64), strict=False))


def new_challenge():
    """A random challenge that carries its own expiry time."""
    return int(time.time() + STEP_SECONDS).to_bytes(8, "big") + secrets.token_bytes(32)


def fresh(challenge):
    return bool(challenge) and int.from_bytes(challenge[:8], "big") > time.time()


def otp_counter(seed, code):
    if not isinstance(code, str) or not re.fullmatch(r"[0-9]{6}", code):
        return -1
    otp = pyotp.TOTP(seed)
    now = int(time.time()) // otp.interval
    for counter in (now, now - 1, now + 1):
        if secrets.compare_digest(otp.generate_otp(counter), code):
            return counter
    return -1


class OwnerAuth:
    def __init__(self, origin, state, key_path):
        url = urlsplit(origin)
        if not (
            url.hostname
            and url.port != 0
            and not url.username
            and not url.password
            and "@" not in origin
            and origin == f"{url.scheme}://{url.netloc}"
            and re.fullmatch(r"[a-z0-9.\[\]:-]+", url.netloc)
            and (
                url.scheme == "https"
                or (
                    url.scheme == "http"
                    and url.hostname in ("localhost", "127.0.0.1", "::1")
                )
            )
        ):
            raise ValueError(
                "ORIGIN must be the exact HTTPS origin (HTTP only on loopback)"
            )
        self.origin, self.host, self.rp = origin, url.netloc, url.hostname
        self.secure = url.scheme == "https"
        self.cookie = "__Host-relay" if self.secure else "relay"
        self.db = Path(state).resolve() / "auth.db"
        self.key_path = Path(key_path).resolve() if key_path else None
        roots = {Path(__file__).resolve().parent}
        if (Path.cwd() / "server.py").is_file():  # staged upgrade run from old checkout
            roots.add(Path.cwd().resolve())
        for root in roots:
            if self.db.is_relative_to(root / "web"):
                raise ValueError("Private state must never be in web/")
            if self.key_path and self.key_path.is_relative_to(root):
                raise ValueError("AUTH_KEY_FILE must be outside the checkout")

    @classmethod
    def configured(cls, root=None):
        root = root or Path.cwd()
        credentials = os.getenv("CREDENTIALS_DIRECTORY")
        key = (
            Path(credentials) / "auth.key"
            if credentials
            else os.getenv("AUTH_KEY_FILE")
        )
        return cls(
            os.getenv("ORIGIN", "http://127.0.0.1:8787").rstrip("/"),
            root / (os.getenv("STATE_DIR") or "state"),
            root / key if key else None,
        )

    def cipher(self):
        return AESGCM(self._raw_key())

    def subcipher(self, info: bytes):
        """A separate key for another purpose, derived from auth.key with HKDF."""
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.kdf.hkdf import HKDF

        derived = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info)
        return AESGCM(derived.derive(self._raw_key()))

    def _raw_key(self):
        path = self.key_path
        if (
            not path
            or path.is_relative_to(self.db.parent)
            or path.stat().st_mode & 0o077
        ):
            raise ValueError("Private auth.key required outside state")
        key = path.read_bytes()
        if len(key) != 32:
            raise ValueError("auth.key must contain 32 raw random bytes")
        return key

    def provision(self, username, password, seed, code, recover=False):
        if not re.fullmatch(r"[A-Za-z0-9._@+-]{1,128}", username):
            raise ValueError("Enter a username with letters, digits or ._@+-")
        if not 14 <= len(password) <= 256:
            raise ValueError("Password must contain 14–256 characters")
        counter = otp_counter(seed, code)
        if counter < 0:
            raise ValueError("Authenticator code not accepted; no changes made")
        handle, nonce = secrets.token_bytes(32), secrets.token_bytes(12)
        encrypted = nonce + self.cipher().encrypt(nonce, seed.encode(), handle)
        hashed = HASHER.hash(password)
        self.db.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.db.parent.stat().st_mode & 0o077:
            raise ValueError("State directory must be private")
        if not self.db.exists() and not recover:
            self.db.touch(mode=0o600, exist_ok=False)
        with self.open() as db:
            db.executescript(SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            if bool(db.execute("SELECT id FROM owner").fetchone()) != recover:
                raise ValueError(
                    "Use init only for first setup, recover only for existing owner"
                )
            db.execute("DELETE FROM sessions")
            db.execute("DELETE FROM passkeys")
            db.execute("DELETE FROM failures")
            db.execute(
                "REPLACE INTO owner VALUES(1,?,?,?,?,?)",
                (handle, username, hashed, encrypted, counter),
            )
        audit("recover" if recover else "init", "ok", actor="operator")

    @contextmanager
    def open(self):
        if (
            self.db.is_symlink()
            or self.db.stat().st_mode & 0o077
            or self.db.parent.stat().st_mode & 0o077
        ):
            raise ValueError("Auth storage must be private")
        with closing(sqlite3.connect(self.db.as_uri() + "?mode=rw", uri=True)) as db:
            db.row_factory = sqlite3.Row
            with db:
                yield db

    def seed(self, owner):
        data = owner["seed"]
        return self.cipher().decrypt(data[:12], data[12:], owner["handle"]).decode()

    def ready(self):
        try:
            with self.open() as db:
                owner = db.execute("SELECT * FROM owner").fetchone()
                return bool(owner and self.seed(owner))
        except (OSError, sqlite3.Error, ValueError, InvalidTag, TypeError, IndexError):
            return False

    def session(self, req, db):
        return db.execute(
            "SELECT * FROM sessions WHERE digest=? AND expires>?",
            (digest(req.cookies.get(self.cookie, "")), int(time.time())),
        ).fetchone()

    def phase(self, req):
        if not req.cookies.get(self.cookie) or not self.ready():
            return None
        try:
            with self.open() as db:
                session = self.session(req, db)
                return session["phase"] if session else None
        except (OSError, sqlite3.Error, ValueError):
            return None

    def revoke(self, req, response):
        if req.cookies.get(self.cookie) and self.db.exists():
            with self.open() as db:
                ended = db.execute(
                    "DELETE FROM sessions WHERE digest=?",
                    (digest(req.cookies[self.cookie]),),
                ).rowcount
            if ended:
                audit("sign-out", "ok")
        response.delete_cookie(
            self.cookie, secure=self.secure, httponly=True, samesite="lax"
        )

    def rotate(self, db, req, response, phase):
        ttl = STEP_SECONDS if phase == "second" else SESSION_SECONDS
        value = secrets.token_urlsafe(32)
        now = int(time.time())
        db.execute(
            "DELETE FROM sessions WHERE digest=? OR expires<=?",
            (digest(req.cookies.get(self.cookie, "")), now),
        )
        db.execute(
            "INSERT INTO sessions VALUES(?,?,?,?,NULL,NULL)",
            (digest(value), phase, now, now + ttl),
        )
        response.set_cookie(
            self.cookie,
            value,
            max_age=ttl,
            secure=self.secure,
            httponly=True,
            samesite="lax",
        )
        audit("sign-in" if phase == "active" else "primary", "ok")

    @contextmanager
    def attempt(self, req, action, phase=None):
        """Serialize checks and rate counters; consume a failed challenge even on errors."""
        client = client_key(req)
        code = action in ("totp", "register")
        counted = "code:" + client if code else client
        now = int(time.time())
        failed = False
        if not self.ready():
            raise HTTPException(503, "Owner sign-in has not been configured.")
        with self.open() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM failures WHERE stamp<=?", (now - 600,))
            counts = db.execute(
                "SELECT count(*),sum(client=?),sum(client LIKE 'code:%') FROM failures", (counted,)
            ).fetchone()
            if counts[0] >= TOTAL_FAILURES or (code and (counts[2] or 0) >= CODE_FAILURES) or (counts[1] or 0) >= CLIENT_FAILURES:
                audit(action, "throttled", client, "unknown")
                raise HTTPException(429, "Too many attempts. Try again later.")
            session = self.session(req, db)
            if phase and (not session or session["phase"] != phase):
                raise HTTPException(401, "Please sign in again.")
            try:
                yield db, db.execute("SELECT * FROM owner").fetchone(), session
            except InvalidLogin:
                db.execute("INSERT INTO failures VALUES(?,?)", (counted, now))
                failed = True
        if failed:
            audit(action, "failed", client, "unknown")
            raise HTTPException(
                403,
                "Passkey not added. Wait for a new code and try again."
                if action == "register"
                else "Sign-in failed. Check your details and try again.",
            )

    def use_code(self, db, owner, code):
        """Accept an authenticator code once."""
        counter = otp_counter(self.seed(owner), code)
        if counter <= owner["last_counter"]:
            raise InvalidLogin
        db.execute("UPDATE owner SET last_counter=?", (counter,))

    def primary(self, req, response, valid_oidc=False, data=None):
        with self.attempt(req, "primary") as (db, owner, _):
            if not valid_oidc:
                data = data or {}
                username, password = data.get("username"), data.get("password")
                if (
                    not isinstance(username, str)
                    or not isinstance(password, str)
                    or len(password) > 256
                ):
                    raise InvalidLogin
                try:
                    HASHER.verify(owner["password"], password)
                except VerificationError:
                    raise InvalidLogin
                if not secrets.compare_digest(
                    owner["name"].encode(), username.encode()
                ):
                    raise InvalidLogin
            req.session.clear()
            self.rotate(db, req, response, "second")


class InvalidLogin(Exception):
    pass


@router.post("/auth/password")
def password(req: Request, response: Response, data: dict):
    req.app.state.auth.primary(req, response, data=data)
    return {}


@router.post("/auth/totp")
def totp(req: Request, response: Response, data: dict):
    auth = req.app.state.auth
    with auth.attempt(req, "totp", "second") as (db, owner, _):
        auth.use_code(db, owner, data.get("code"))
        auth.rotate(db, req, response, "active")
    return {}


@router.post("/auth/passkey/{purpose}/options")
def options(req: Request, purpose: str, data: dict):
    auth = req.app.state.auth
    if purpose not in ("register", "verify"):
        raise HTTPException(404)
    register = purpose == "register"
    phase = "active" if register else "second"
    with auth.attempt(req, purpose, phase) as (db, owner, session):
        ids = [
            PublicKeyCredentialDescriptor(id=row[0])
            for row in db.execute("SELECT id FROM passkeys")
        ]
        opts: PublicKeyCredentialCreationOptions | PublicKeyCredentialRequestOptions
        if register:
            if len(ids) >= 8:
                raise HTTPException(409, "Passkey limit reached.")
            # A signed-in browser alone is not enough to add a way to sign in.
            auth.use_code(db, owner, data.get("code"))
            opts = webauthn.generate_registration_options(
                rp_id=auth.rp,
                rp_name="RelaySynergy",
                user_name=owner["name"],
                user_id=owner["handle"],
                exclude_credentials=ids,
                challenge=new_challenge(),
                timeout=STEP_SECONDS * 1000,
                authenticator_selection=AuthenticatorSelectionCriteria(
                    user_verification=UserVerificationRequirement.REQUIRED
                ),
            )
        else:
            if not ids:
                raise HTTPException(
                    409, "No passkey registered. Use your authenticator code."
                )
            opts = webauthn.generate_authentication_options(
                rp_id=auth.rp,
                allow_credentials=ids,
                challenge=new_challenge(),
                timeout=STEP_SECONDS * 1000,
                user_verification=UserVerificationRequirement.REQUIRED,
            )
        db.execute(
            "UPDATE sessions SET challenge=?, purpose=? WHERE digest=?",
            (opts.challenge, purpose, session["digest"]),
        )
        return json.loads(webauthn.options_to_json(opts))


@router.post("/auth/passkey/{purpose}/finish")
def finish(req: Request, response: Response, purpose: str, data: dict):
    auth = req.app.state.auth
    if purpose not in ("register", "verify"):
        raise HTTPException(404)
    register = purpose == "register"
    phase = "active" if register else "second"
    with auth.attempt(req, purpose, phase) as (db, owner, session):
        db.execute(
            "UPDATE sessions SET challenge=NULL, purpose=NULL WHERE digest=?",
            (session["digest"],),
        )
        if purpose != session["purpose"] or not fresh(session["challenge"]):
            raise InvalidLogin
        expected = dict(
            credential=data,
            expected_challenge=session["challenge"],
            expected_rp_id=auth.rp,
            expected_origin=auth.origin,
            require_user_verification=True,
        )
        try:
            if register:
                result = webauthn.verify_registration_response(**expected)
            else:
                key = db.execute(
                    "SELECT * FROM passkeys WHERE id=?",
                    (webauthn.base64url_to_bytes(data["rawId"]),),
                ).fetchone()
                signed = webauthn.verify_authentication_response(
                    **expected,
                    credential_public_key=key["public_key"],
                    credential_current_sign_count=key["counter"],
                )
                handle = data["response"].get("userHandle")
                if handle and not secrets.compare_digest(
                    webauthn.base64url_to_bytes(handle), owner["handle"]
                ):
                    raise InvalidLogin
        except Exception:
            raise InvalidLogin
        if register:
            if db.execute("SELECT count(*) FROM passkeys").fetchone()[0] >= 8:
                raise InvalidLogin
            try:
                db.execute(
                    "INSERT INTO passkeys VALUES(?,?,?)",
                    (
                        result.credential_id,
                        result.credential_public_key,
                        result.sign_count,
                    ),
                )
            except sqlite3.IntegrityError:
                raise InvalidLogin
            db.execute("DELETE FROM sessions WHERE digest<>?", (session["digest"],))
            audit("add-passkey", "ok")
        else:
            db.execute(
                "UPDATE passkeys SET counter=? WHERE id=?",
                (signed.new_sign_count, key["id"]),
            )
            auth.rotate(db, req, response, "active")
    return {}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["init", "recover", "check"])
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    load_dotenv(".env")
    auth = OwnerAuth.configured()
    relay_audit.state_dir = lambda: auth.db.parent
    if args.command == "check":
        ready = auth.ready()
        if args.json:
            print(json.dumps({"db": str(auth.db), "host": auth.host, "ready": ready}))
        else:
            print(
                "Ready"
                if ready
                else "Not ready: verify permissions, key and owner provisioning."
            )
        raise SystemExit(0 if ready else 1)
    if args.command == "recover":
        if (
            input(
                "Replace owner and invalidate ALL passkeys and sessions? Type RESET: "
            )
            != "RESET"
        ):
            raise SystemExit("Cancelled")
    elif auth.db.exists() and auth.ready():
        raise SystemExit("Owner exists. Use recover only if necessary.")
    auth.cipher()
    username = input("Username: ").strip()
    password = getpass.getpass("Password (14–256 characters): ")
    if password != getpass.getpass("Repeat password: "):
        raise SystemExit("Passwords do not match")
    seed = pyotp.random_base32()
    with open("/dev/tty", "w") as tty:
        print(
            "Add this private TOTP setup key to your authenticator (SHA1, 6 digits, 30s):",
            seed,
            file=tty,
        )
    auth.provision(
        username,
        password,
        seed,
        getpass.getpass("Six-digit code: "),
        args.command == "recover",
    )
    print("Owner provisioned. Use the next code for sign-in.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, sqlite3.Error, OSError) as exc:
        raise SystemExit(f"Owner setup failed: {exc}")
