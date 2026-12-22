"""A throwaway demo instance with a synthetic owner, for the accessibility check only."""

import json
import os
import secrets
import sys
import tempfile
import time
from pathlib import Path

PORT = 8799
private = tempfile.TemporaryDirectory()
# Set before the import, so a developer's own .env, keys and providers are never read.
os.environ |= {
    "ORIGIN": f"http://localhost:{PORT}", "DEMO": "1", "STATE_DIR": private.name + "/none",
    "AUTH_KEY_FILE": private.name + "/none.key", "RELAY_PROVIDER_CONFIG": private.name + "/none.json",
}
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pyotp  # noqa: E402
import uvicorn  # noqa: E402

import auth  # noqa: E402
import relay_prefs  # noqa: E402
import server  # noqa: E402

with private as folder:
    key = Path(folder) / "auth.key"
    key.touch(mode=0o600)
    key.write_bytes(secrets.token_bytes(32))
    owner = auth.OwnerAuth(server.origin, Path(folder) / "state", key)
    otp, password = pyotp.TOTP(pyotp.random_base32()), secrets.token_urlsafe(24)
    owner.provision("owner", password, otp.secret, otp.at(time.time() - 30))
    server.app.state.auth = owner
    relay_prefs.prefs.path = owner.db.parent / "preferences.json"
    # The check signs in once, with a code that stays valid for the next minute.
    print(json.dumps({"password": password, "code": otp.at(time.time() + 30)}), flush=True)
    uvicorn.run(server.app, host="127.0.0.1", port=PORT, access_log=False, log_level="error")
