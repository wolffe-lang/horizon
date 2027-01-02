"""further_windows.py HOLLOW [--release]: every window of the terminal has its unit, also when the first has gone.

This row needs both parts: a terminal that opens a further window in its own session, and a server that keeps a session's unit after
its first program has ended. With only one of them it is red, so it is no part of tools/server-test. HOLLOW is the terminal's program.

The manager starts the terminal. Ctrl+Shift+N opens a second window, the first is closed, and the second opens a third. The shell must be
told `hollow` for each. Without that the dock shows the terminal as not running though its windows are there."""
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STEPS = """limit 90000
wait windows 1
pause 700
key ctrl+shift+n
wait windows 2
pause 700
close 1
wait windows 1
pause 700
key ctrl+shift+n
wait windows 2
pause 700
"""


def main():
    hollow = os.path.abspath(sys.argv[1])
    at = os.path.join(ROOT, "target", "release" if "--release" in sys.argv[2:] else "native")
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        def put(name, text, mode=0o600):
            os.makedirs(os.path.dirname(os.path.join(there, name)), exist_ok=True)
            with open(os.path.join(there, name), "x") as f:
                f.write(text)
            os.chmod(os.path.join(there, name), mode)

        def text(name):
            try:
                with open(os.path.join(there, name)) as f:
                    return f.read()
            except FileNotFoundError:
                return ""
        put("apps/hollow.aurora-app", "aurora-app 1\nunit = hollow\nname = Hollow\n")
        put("bin/hollow", f"#!/bin/sh\nexec {shlex.quote(hollow)}\n", 0o700)
        manager = shlex.join([os.path.join(at, "horizon-manager"), "--catalogue", f"{there}/apps", "--programs", f"{there}/bin"])
        put("manager", f"#!/bin/sh\nexec {manager} > {there}/words 2>&1\n", 0o700)
        put("steps", STEPS)
        server = subprocess.Popen([os.path.join(at, "horizon-headless"), "--scenario", f"{there}/steps", "--manager", f"{there}/manager",
                                   "--shell", f"{at}/horizon-bar start-unit hollow {there}/ready {there}/windows", f"{there}/screen"],
                                  env={"PATH": "/usr/bin:/bin", "HOME": there, "SHELL": "/bin/sh"}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.PIPE, text=True)
        try:
            limit = time.monotonic() + 20
            while text("words") != "horizon-manager: ready\n":
                assert time.monotonic() < limit and server.poll() is None, "the manager is not ready"
                time.sleep(0.02)
            put("ready", "")
            _, err = server.communicate(timeout=100)
        finally:
            if server.poll() is None:
                server.kill()
                server.wait()
        # The last word about each window.
        told = {int(m[1]): m[2] for m in re.finditer(r"^(\d+) \[(.*)\] ", text("windows"), re.M)}
        ok = server.returncode == 0 and len(told) == 3 and set(told.values()) == {"hollow"}
        print(f"{'PASS' if ok else 'FAIL'} windows.further: {told}" + ("" if ok else f", status {server.returncode}: {err.strip()[-300:]}"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
