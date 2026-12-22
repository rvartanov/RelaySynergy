"""Offline release rehearsals: real Git, venv and updater; fake unit and curl."""
import hashlib
import os
from pathlib import Path
import shutil
import socket
import subprocess as sp
import sys
import tempfile
import unittest
import zipfile

SCRIPT = Path(__file__).with_name("upgrade-linux.sh").resolve()


@unittest.skipUnless(sys.platform == "linux" and os.geteuid() and shutil.which("git"),
                     "requires an unprivileged Linux user and Git")
class Upgrade(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        # The unit's process is this test runner, listening on a free port. The scripts run as
        # copies with that port, because the updater runs these tests next to a live service.
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)
        self.listener = listener
        bystander = sp.Popen([shutil.which("sleep"), "300"])
        self.addCleanup(bystander.wait)
        self.addCleanup(bystander.kill)
        self.scripts = base / "scripts"
        self.scripts.mkdir()
        for name in ("install-linux.sh", "upgrade-linux.sh", "setup.sh"):
            text = SCRIPT.with_name(name).read_text()
            text = text.replace("8787", str(listener.getsockname()[1])).replace("time.sleep(1)", "time.sleep(0.05)")
            (self.scripts / name).write_text(text)
        self.repo = base / "installed"
        self.origin = base / "source"
        self.origin.mkdir()
        self.log = base / "unit.log"
        self.env = {
            "PATH": f"{base}:{os.environ['PATH']}", "HOME": str(base),
            "LOG": str(self.log), "UNIT_PID": str(os.getpid()),
            "FOREIGN_PID": str(bystander.pid), "GIT_CONFIG_NOSYSTEM": "1",
        }
        for cmd, body in {
            "systemctl": """
echo "$@" >> "$LOG"
case "$2" in
  show) case "$4" in
      User) id -un;;
      MainPID) if [ -e foreign ]; then echo "$FOREIGN_PID"; else echo "$UNIT_PID"; fi;;
      WorkingDirectory) pwd;;
      ExecStart) echo "{ path=$PWD/.venv/bin/python ; argv[]=$PWD/.venv/bin/python $PWD/${ENTRY:-server.py} ; }";;
      Environment) echo "${CONFIG:-PATH=/usr/bin}";;
    esac;;
  start) if [ -e bad ]; then echo broken >state/auth.db; echo changed >state/settings.json; exit 1; fi;;
  is-active) [ ! -e crashed ];;
  is-failed) [ -e crashed ];;
  stop) rm -f crashed;;
  cat) [ -e .venv/bin/python ] || exit 1; printf '[Service]\nWorkingDirectory=%s\n%s\n' "$PWD" "${UNITEXTRA:-}";;
esac
""",
            "curl": """
echo "$@" >> "$LOG"
if [ -e unhealthy ]; then touch crashed; echo '{"ready":false}'; else echo '{"ready":true, "oidc":false}'; fi
""",
            "ffmpeg": "exit 0",
            "sleep": "exit 0",
        }.items():
            script = base / cmd
            script.write_text("#!/bin/sh\nset -eu\n" + body)
            script.chmod(0o700)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "Test")
        (self.origin / "server.py").write_text("version = 1")
        self.old = self.commit()
        self.git("clone", "-q", str(self.origin), str(self.repo))
        (self.repo / ".venv/bin").mkdir(parents=True)
        (self.repo / ".venv/bin/python").symlink_to(sys.executable)
        (self.repo / ".env").write_text("DEMO=1\n")
        (self.repo / "providers.json").write_text("{}")
        (self.repo / "state").mkdir()
        (self.repo / "state/auth.db").write_text("private")
        (self.repo / "state/settings.json").write_text("{}")
        (self.origin / "server.py").write_text("version = 2")
        (self.origin / "test_relay.py").write_text(
            """import os, unittest
class Smoke(unittest.TestCase):
    def test_isolation(self):
        self.assertNotIn('LOG', os.environ)
        self.assertEqual(os.getenv('DEMO'), '1')
"""
        )
        (self.origin / "requirements-local.lock").touch()
        (self.origin / "auth.py").write_text(
            """import json,sys,pathlib
assert sys.argv[1:] == ['check', '--json']
path = pathlib.Path('state/auth.db').resolve()
print(json.dumps(dict(db=str(path),host='relay.example.invalid',ready=path.exists())))
sys.exit(0 if path.exists() else 1)
"""
        )
        self.new = self.commit()

    def git(self, *args, cwd=None):
        return sp.check_output(["git", *args], cwd=cwd or self.origin, env=self.env, text=True).strip()

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "test revision")
        return self.git("rev-parse", "HEAD")

    def upgrade(self, *args, success=False):
        result = sp.run(["sh", self.scripts / "upgrade-linux.sh", *args], env=self.env, cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        self.assertEqual((self.repo / ".env").read_text(), "DEMO=1\n")
        self.assertEqual((self.repo / "providers.json").read_text(), "{}")
        return result

    def test_upgrade(self):
        self.upgrade(self.new, success=True)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.repo), self.new)
        self.assertIn("Host: relay.example.invalid", self.log.read_text())
        self.assertEqual(self.git("check-ignore", ".venv", cwd=self.repo), ".venv")
        self.assertTrue((self.repo / ".venv/bin/python").is_file())
        self.upgrade(self.new, success=True)
        self.assertEqual(self.log.read_text().count("stop relaysynergy.service"), 1)

    def test_rollback(self):
        (self.origin / "bad").touch()
        result = self.upgrade(self.commit())
        self.assertIn("Previous version restored and responding.", result.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.repo), self.old)
        self.assertIn("/info", self.log.read_text())
        self.assertEqual((self.repo / "state/auth.db").read_text(), "private")
        self.assertFalse((self.repo / ".venv").is_symlink())
        self.assertEqual((self.repo / "state/settings.json").read_text(), "{}")

    def test_bad_health_on_second_upgrade(self):
        self.upgrade(self.new, "--system", success=True)
        venv = (self.repo / ".venv").resolve()
        (self.origin / "unhealthy").touch()
        result = self.upgrade(self.commit(), "--system")
        self.assertIn("Previous version restored and responding.", result.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.repo), self.new)
        self.assertEqual((self.repo / ".venv").resolve(), venv)
        self.assertIn("--system stop", self.log.read_text())
        self.assertNotIn("/info", self.log.read_text())

    def test_answer_from_another_process_is_not_ready(self):
        # The port answers "ready", but the unit's main process does not hold it.
        (self.origin / "foreign").touch()
        result = self.upgrade(self.commit())
        self.assertIn("failed its readiness check", result.stderr)
        self.assertIn("Previous version restored and responding.", result.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.repo), self.old)

    def test_refuse_before_stopping_if_the_port_cannot_be_confirmed(self):
        self.listener.close()
        self.assertIn("Nothing changed", self.upgrade(self.new).stderr)
        self.assertNotIn("stop ", self.log.read_text())

    def test_installer_needs_a_listener(self):
        self.listener.close()
        self.assertIn("Startup failed", self.install().stderr)

    def test_installer(self):
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Host: relay.example.invalid", self.log.read_text())
        self.assertIn("/health", self.log.read_text())
        self.assertIn("enable --now", self.log.read_text())
        unit = self.unit_file().read_text()
        for line in ("UMask=0077", "NoNewPrivileges=yes", "LockPersonality=yes", "RestrictRealtime=yes",
                     "RestrictSUIDSGID=yes", "SystemCallArchitectures=native",
                     "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK"):
            self.assertIn(line + "\n", unit)

    def test_installer_refuses_another_process_on_the_port(self):
        (self.repo / "foreign").touch()
        result = self.install()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Startup failed", result.stderr)
        self.assertIn("disable --now", self.log.read_text())
        self.assertFalse(self.unit_file().exists())

    def unit_file(self):
        return self.repo.parent / ".config/systemd/user/relaysynergy.service"

    def install(self):
        base = self.repo.parent
        for script in ("install-linux.sh", "setup.sh"):
            shutil.copyfile(self.scripts / script, self.repo / script)
        (self.repo / "requirements-local.lock").touch()
        (self.repo / "auth.py").write_text(
            "print('{\"ready\":true,\"host\":\"relay.example.invalid\"}')"
        )
        # Never contend with the existing service for its loopback port.
        helper = base / "python3"
        helper.write_text(
            '#!/bin/sh\nif [ "$1" = "-" ]; then cat >/dev/null; exit 0; fi\n'
            f'exec "{sys.executable}" "$@"\n'
        )
        helper.chmod(0o700)
        # Use a fresh venv; do not install dependencies into the test runner.
        (self.repo / ".venv/bin/python").unlink()
        return sp.run(["sh", "install-linux.sh"], cwd=self.repo, env=self.env, capture_output=True, text=True)

    def test_unprovisioned(self):
        (self.repo / "state/auth.db").unlink()
        result = self.upgrade(self.new)
        self.assertIn("--init-owner", result.stderr)
        self.assertNotIn("stop ", self.log.read_text())
        self.assertFalse((self.repo / "state/auth.db").exists())

    def test_muse_wheel_needs_its_digest(self):
        wheel = self.repo.parent / "sdk-1-py3-none-any.whl"
        wheel.write_bytes(b"not the reviewed wheel")
        self.assertIn("--muse-sha256", self.upgrade(self.new, "--muse-wheel", str(wheel)).stderr)
        result = self.upgrade(self.new, "--muse-wheel", str(wheel), "--muse-sha256", "0" * 64)
        self.assertIn("does not match", result.stderr)
        self.assertFalse(self.log.exists())
        with zipfile.ZipFile(wheel, "w") as z:
            z.writestr("sdk.py", "")
            z.writestr("sdk-1.dist-info/METADATA", "Metadata-Version: 2.1\nName: sdk\nVersion: 1\n")
            z.writestr("sdk-1.dist-info/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
            z.writestr("sdk-1.dist-info/RECORD", "")
        digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
        self.upgrade(self.new, "--muse-wheel", str(wheel), "--muse-sha256", digest, success=True)
        self.assertEqual(len(list((self.repo / ".venv/lib").glob("*/site-packages/sdk.py"))), 1)

    def test_reject_dirty_or_floating(self):
        self.upgrade("main")
        (self.repo / "server.py").write_text("local edits")
        self.upgrade(self.new)
        self.assertFalse(self.log.exists())
        self.assertEqual((self.repo / "server.py").read_text(), "local edits")

    def test_refuse_tracked_private_files_and_rewinds(self):
        (self.origin / "providers.json").write_text("{}")
        self.assertIn("private files", self.upgrade(self.commit()).stderr)
        self.git("checkout", "-q", "--detach", self.old)
        (self.origin / "other").touch()
        other = self.commit()
        self.git("fetch", "-q", "origin", self.new, cwd=self.repo)
        self.git("merge", "-q", "--ff-only", self.new, cwd=self.repo)
        self.upgrade(other)
        self.upgrade(self.old)
        self.assertNotIn("stop ", self.log.read_text())
        self.assertEqual(self.git("rev-parse", "HEAD", cwd=self.repo), self.new)


    def test_refuse_wrong_unit_or_overrides(self):
        self.env["ENTRY"] = "other.py"
        self.assertIn("ExecStart", self.upgrade(self.new).stderr)
        del self.env["ENTRY"]
        self.env["CONFIG"] = "STATE_DIR=/wrong-state"
        self.assertIn("overrides", self.upgrade(self.new).stderr)
        del self.env["CONFIG"]
        for line in ("LoadCredential=auth.key:/etc/relay/auth.key", "EnvironmentFile=/etc/relay.env"):
            self.env["UNITEXTRA"] = line
            self.assertIn("External unit", self.upgrade(self.new).stderr)
        self.assertNotIn("stop ", self.log.read_text())
