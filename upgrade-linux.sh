#!/bin/sh
# Run from the installed checkout, not necessarily the script's directory:
# sh /path/to/reviewed/upgrade-linux.sh <full-commit> [--init-owner] [--system]
# Requires an independently reviewed revision. No automatic release selection.
set -eu
umask 077
exec python3 -I - "$@" <<'PY'
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import signal
import subprocess as sp
import sys
import tempfile
import time

parser = argparse.ArgumentParser(prog="upgrade-linux.sh")
parser.add_argument("revision", help="full trusted SHA of a descendant of the installed commit")
parser.add_argument("--system", action="store_true", help="system unit, still run as its unprivileged user")
parser.add_argument("--init-owner", action="store_true", help="interactive first-time enrollment before cutover")
parser.add_argument("--muse-wheel", type=Path, help="trusted local Muse SDK wheel for the new environment")
parser.add_argument("--muse-sha256", help="reviewed SHA-256 of that wheel; required with --muse-wheel")
args = parser.parse_args()
root = Path.cwd()
unit = "relaysynergy.service"
PORT = 8787
control = ["systemctl", "--system" if args.system else "--user"]
rev = args.revision.lower()


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def output(*cmd):
    return sp.check_output(cmd, text=True).strip()


def clean():
    require(output("git", "rev-parse", "HEAD") == old, "Installed revision changed; aborting.")
    require(not output("git", "status", "--porcelain", "--untracked-files=no"),
            "Commit or save tracked local changes before upgrading.")


def verify_unit():
    def prop(name):
        return output(*control, "show", "-p", name, "--value", unit)

    require(prop("WorkingDirectory") == str(root), "Unit WorkingDirectory does not match this checkout.")
    start = prop("ExecStart")
    executable = root / ".venv/bin/python"
    command = f"path={executable} ; argv[]={executable} {root}/server.py ;"
    require(start.count("argv[]=") == 1 and command in start,
            "Unsupported unit ExecStart. Review your deployment before changing it.")
    if args.system:
        require(prop("User") == pwd.getpwuid(os.geteuid()).pw_name,
                "Run as the configured, unprivileged system service user.")
    # Only the installer-style .env contract can be reproduced outside systemd.
    # Do not log environment values or assume an operator shell matches the unit.
    # systemd 259 prints "LoadCredential=[unprintable]" for an unset credential property,
    # so read the unit text, drop-ins included, for these directives instead.
    directives = ("EnvironmentFile", "LoadCredential", "LoadCredentialEncrypted",
                  "SetCredential", "SetCredentialEncrypted", "ImportCredential")
    text = output(*control, "cat", unit)
    require(not prop("EnvironmentFiles") and not any(
                line.split("=", 1)[0].strip() in directives
                for line in text.splitlines() if "=" in line),
            "External unit configuration requires a separate operator-reviewed upgrade.")
    settings = ("ORIGIN", "STATE_DIR", "AUTH_KEY_FILE", "CREDENTIALS_DIRECTORY", "DEMO")
    declared = prop("Environment") + " " + prop("PassEnvironment")
    if not args.system:
        declared += " " + output(*control, "show-environment")
    require(not any(name in os.environ or re.search(r"(?<!\w)" + name + r"(?:=|\s|$)", declared)
                    for name in settings),
            "Use the installed .env for auth, state, origin and demo settings. Refusing overrides.")
    sp.check_call([*control, "is-active", "--quiet", unit])
    # Better to refuse now than to stop a service whose readiness can never be proven here.
    require(owns_port(), f"Cannot confirm that the running unit holds loopback port {PORT}. Nothing changed.")


def owns_port():
    """The unit's own main process, and no other, listens on the loopback address."""
    pid = output(*control, "show", "-p", "MainPID", "--value", unit)
    if not pid.isdecimal() or pid == "0":
        return False
    # Columns: slot, local address, remote address, state (0A = listening), ..., inode at 9.
    rows = [line.split() for line in Path("/proc/net/tcp").read_text().splitlines()[1:]]
    listeners = {f"socket:[{row[9]}]" for row in rows
                 if row[1] == f"0100007F:{PORT:04X}" and row[3] == "0A"}
    held = set()
    try:
        for fd in Path("/proc", pid, "fd").iterdir():
            try:
                held.add(os.readlink(fd))
            except FileNotFoundError:
                pass  # closed since the listing
    except OSError:
        return False
    return bool(listeners) and listeners <= held


def healthy(legacy=False):
    for attempt in range(20):
        if sp.call([*control, "is-active", "--quiet", unit]) == 0:
            try:
                ours = owns_port()
                reply = json.loads(output(
                    "curl", "-q", "--noproxy", "*", "--max-time", "2", "-fs",
                    "-H", f"Host: {host}", f"http://127.0.0.1:{PORT}/" + ("info" if legacy else "health"),
                ))
                answered = isinstance(reply, dict) and (
                    isinstance(reply.get("oidc"), bool) if legacy else reply.get("ready") is True)
                # Around the answer: another program on the port must not pass for this unit.
                if answered and ours and owns_port():
                    return True
            except (sp.CalledProcessError, ValueError):
                pass
        elif sp.call([*control, "is-failed", "--quiet", unit]) == 0:
            return False
        time.sleep(1)
    return False


def prepare(src, venv):
    # Use only the requested tree. Never run setup or tests in the live directory.
    index = src.parent / "index"
    env = dict(os.environ, GIT_INDEX_FILE=str(index))
    sp.check_call(["git", "read-tree", rev], env=env)
    sp.check_call(["git", "checkout-index", "-a", f"--prefix={src}/"], env=env)
    require((src / "requirements-local.lock").is_file(), "Missing release lockfile.")
    require((src / "test_relay.py").is_file(), "Missing release smoke tests.")
    # Do not let dotenv walk up into an unrelated user's /tmp/.env.
    (src / ".env").write_text("DEMO=1\n")
    env = {"HOME": str(src.parent), "PATH": os.environ["PATH"], "DEMO": "1"}
    sp.check_call([sys.executable, "-I", "-m", "venv", venv], cwd=src, env=env)
    py = venv / "bin/python"
    pip = [py, "-I", "-m", "pip", "--disable-pip-version-check"]
    sp.check_call([*pip, "install", "--only-binary=:all:", "--require-hashes",
                   "-r", "requirements-local.lock"], cwd=src, env=env)
    if args.muse_wheel:
        # The very bytes that were checked, not whatever the file holds by now.
        wheel = src.parent / args.muse_wheel.name
        wheel.write_bytes(muse_content)
        sp.check_call([*pip, "install", "--no-index", "--no-deps", wheel], cwd=src, env=env)
    sp.check_call([*pip, "check"], cwd=src, env=env)
    sdk = ["-I", "-c", "import importlib.util as u;print(bool(u.find_spec('musegadget')))"]
    if output(".venv/bin/python", *sdk) == "True":
        require(output(py, *sdk) == "True", "Muse SDK missing; supply --muse-wheel.")
    sp.check_call([py, "-m", "unittest", "discover"], cwd=src, env=env)
    # Only the auth utility reads live configuration; no shell sourcing.
    auth = [py, src / "auth.py"]
    status = sp.run([*auth, "check", "--json"], stdout=sp.PIPE)
    if status.stdout:
        state_dir = Path(json.loads(status.stdout)["db"]).parent
        require(not state_dir.is_relative_to(root) or state_dir == root / "state",
                "Set STATE_DIR outside this checkout or use ./state.")
    if args.init_owner:
        with open("/dev/tty", "rb") as terminal:
            sp.check_call([*auth, "init"], stdin=terminal)
        status = sp.run([*auth, "check", "--json"], stdout=sp.PIPE)
    require(status.returncode == 0,
            "Auth not ready. Configure AUTH_KEY_FILE and run with --init-owner for first use.")
    config = json.loads(status.stdout)
    require(config.get("ready") is True, "Auth is not ready.")
    return Path(config["db"]), config["host"]


def snapshot(dest, restore=False):
    # Copy the database, SQLite sidecars, settings and stored keys as a set, while all writers are stopped.
    dest.mkdir()
    for name in ("auth.db", "auth.db-wal", "auth.db-shm", "auth.db-journal", "settings.json",
                 "keys.json", "preferences.json"):
        file = db.with_name(name)
        require(not file.is_symlink(), "Refusing a linked private state file.")
        if file.exists():
            shutil.copy2(file, dest)
        if restore:
            saved = previous / file.name
            if saved.exists():
                shutil.copy2(saved, file)
            else:
                file.unlink(missing_ok=True)


def interrupt(signum, frame):
    raise SystemExit(f"Interrupted ({signum}).")


require(os.geteuid() != 0, "Never run the updater as root.")
require(re.fullmatch(r"[a-f0-9]{40}", rev), "Expected a full 40-character commit SHA.")
require(bool(args.muse_wheel) == bool(args.muse_sha256)
        and re.fullmatch(r"[a-fA-F0-9]{64}", args.muse_sha256 or "0" * 64),
        "Give --muse-wheel together with its reviewed --muse-sha256.")
if args.muse_wheel:
    require(args.muse_wheel.suffix == ".whl" and args.muse_wheel.is_file(),
            "Expected an operator-reviewed Muse wheel.")
    muse_content = args.muse_wheel.read_bytes()
    require(hashlib.sha256(muse_content).hexdigest() == args.muse_sha256.lower(),
            "The Muse wheel does not match --muse-sha256.")
require(output("git", "rev-parse", "--show-toplevel") == str(root), "Run from the installed Git root.")
require(sys.version_info[:2] in ((3, 11), (3, 12)), "Use Python 3.11 or 3.12.")
require(shutil.which("ffmpeg"), "Install ffmpeg before upgrading.")
require((root / ".env").is_file() and (root / ".venv/bin/python").is_file(), "Not an installed checkout.")
require(not os.environ.get("VIRTUAL_ENV"), "Deactivate your virtual environment first.")
require(shutil.which("curl"), "Install curl before upgrading.")
base = root / ".relay-upgrades"
require(not base.is_symlink(), "Upgrade storage must not be a symlink.")
base.mkdir(mode=0o700, exist_ok=True)
require(base.stat().st_uid == os.geteuid() and base.stat().st_mode & 0o077 == 0,
        "Expected private upgrade storage (0700).")
lock = os.open(base, os.O_RDONLY)
try:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    raise SystemExit("Another upgrade is running.")
# Old releases may predate the runtime .gitignore rules. Keep private
# staging artifacts and local state ignored even on rollback to those releases.
exclude = Path(output("git", "rev-parse", "--git-path", "info/exclude"))
exclude.parent.mkdir(exist_ok=True)
rules = exclude.read_text().splitlines() if exclude.exists() else []
missing = [rule for rule in ("/.relay-upgrades/", "/state/", "/.venv") if rule not in rules]
if missing:
    with exclude.open("a") as stream:
        stream.write("\n" + "\n".join(missing) + "\n")
marker = base / "pending"
require(not marker.exists(), "Interrupted upgrade. Review .relay-upgrades/pending and recover before retrying.")
old = output("git", "rev-parse", "HEAD")
clean()
verify_unit()
if old == rev:
    print("Already at", rev)
    sys.exit(0)
sp.check_call(["git", "fetch", "--no-tags", "origin", rev])
require(output("git", "rev-parse", "FETCH_HEAD^{commit}") == rev, "Fetched revision mismatch.")
sp.check_call(["git", "merge-base", "--is-ancestor", old, rev])
for commit in (old, rev):
    require(not output("git", "ls-tree", "-r", "--name-only", commit, "--",
                       ".env", ".venv", "providers.json", "state", ".relay-upgrades"),
            "A release tracks private files or runtime paths.")
legacy = not (root / "auth.py").exists()
bundle = Path(tempfile.mkdtemp(dir=base, prefix=rev[:10] + "-"))
venv, previous, prior_env = bundle / "venv", bundle / "state", bundle / "prior-venv"
live = root / ".venv"
try:
    with tempfile.TemporaryDirectory(prefix="relay-review-", dir="/tmp") as tmp:
        db, host = prepare(Path(tmp) / "src", venv)
    require(db.is_absolute() and db.name == "auth.db" and db.is_file(), "Invalid state location.")
    clean()
    verify_unit()
except BaseException:
    shutil.rmtree(bundle)
    raise

for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
    signal.signal(sig, interrupt)
(bundle / "previous-commit").write_text(old + "\n")
marker.write_text(str(bundle) + "\n")
swapped = False
try:
    sp.check_call([*control, "stop", unit])
    snapshot(previous)
    sp.check_call(["git", "merge", "--ff-only", "--no-overwrite-ignore", rev])
    live.rename(prior_env)
    live.symlink_to(venv, target_is_directory=True)
    swapped = True
    sp.check_call([*control, "start", unit])
    require(healthy(), "New release failed its readiness check.")
except BaseException:
    print(f"Upgrade failed. Restoring {old}; recovery files: {bundle}", file=sys.stderr)
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, signal.SIG_IGN)
    if swapped:
        sp.check_call([*control, "stop", unit])
        snapshot(bundle / "failed-state", restore=True)
    if os.path.lexists(prior_env):
        if live.is_symlink():
            live.unlink()
        prior_env.rename(live)
    current = output("git", "rev-parse", "HEAD")
    if current == rev:
        sp.check_call(["git", "reset", "--keep", old])
    else:
        require(current == old, "Concurrent Git change; manual recovery required.")
    sp.check_call([*control, "start", unit])
    require(healthy(legacy), "Rollback readiness failed. Check service logs and recovery files.")
    marker.unlink()
    print("Previous version restored and responding.", file=sys.stderr)
    raise
marker.unlink()
print(f"Ready at {rev}. Keep {bundle} (active environment and rollback files).")
PY
