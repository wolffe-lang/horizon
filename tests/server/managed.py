"""Separate processes: authenticated End Session, application Cancel and timed owner cleanup."""
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
TIER = 'release' if '--release' in sys.argv else 'native'
BIN = ROOT / 'target' / TIER


def contents(path):
    try:
        return path.read_text()
    except FileNotFoundError:
        return ''


def executable(path, *args):
    path.write_text('#!/bin/sh\nexec ' + shlex.join(map(str, args)) + '\n')
    path.chmod(0o700)


def case(kind):
    with tempfile.TemporaryDirectory(prefix='hz-') as where:
        place = Path(where)
        apps = place / 'apps'
        apps.mkdir()
        programs = place / 'programs'
        programs.mkdir()
        shutil.copy(ROOT / 'server/app_table/hollow.aurora-app', apps)
        manager = place / 'manager'
        probe = BIN / 'horizon-close-probe'
        executable(manager, BIN / 'horizon-manager', '--catalogue', apps, '--programs', programs)
        executable(programs / 'hollow', probe, 'app', place, kind)
        output = place / 'output'
        shelf = place / '.local/state/aurora/programs/hollow.log'
        with output.open('w') as log:
            server = subprocess.Popen([BIN / 'horizon-headless', '--manager', manager, '--shell',
                                       f'{probe} panel {place} {kind}', place / 'screen'],
                                      stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                      env={'HOME': where, 'SHELL': '/bin/sh', 'PATH': '/usr/bin:/bin'})

            def wait_for(test, description):
                end = time.monotonic() + 10
                while not test():
                    assert server.poll() is None, (description, server.returncode, contents(output), contents(shelf))
                    assert time.monotonic() < end, (description, contents(output), contents(shelf))
                    time.sleep(0.02)

            def connected(pid):
                try:
                    os.kill(pid, 0)
                    return True
                except ProcessLookupError:
                    return False

            try:
                wait_for(lambda: contents(place / 'panel-ready') and 'horizon-manager: ready' in contents(output),
                         'panel and manager authenticate')
                assert not (place / 'app-ready').exists() and not shelf.exists(), 'startup ran a program'
                (place / 'start').touch()
                wait_for(lambda: contents(place / 'app-ready'), 'manager starts the fixture and it paints')
                pid = int(contents(place / 'app-ready'))
                wait_for(lambda: contents(place / 'waiting-1') == 'Close probe', 'session asks the fixture to close')
                if kind == 'decline':
                    wait_for(lambda: contents(place / 'cancelled') == 'Close probe', 'bar receives the cancelling app name')
                    assert server.poll() is None and connected(pid), 'Cancel ended the server or the program'
                    (place / 'again').touch()
                    wait_for(lambda: contents(place / 'waiting-2') == 'Close probe', 'bar can ask again')
                    (place / 'force').touch()
                else:
                    wait_for(lambda: contents(place / 'term') == 'TERM', 'unresponsive owned app was told to terminate')
                status = server.wait(timeout=12)
                assert status == 0 and not connected(pid), (status, pid, contents(output), contents(shelf))
                assert not (place / 'screen/display-1').exists(), 'server left its socket'
                if kind == 'silent':
                    assert 'ended by signal 9' in contents(shelf), contents(shelf)
            finally:
                if server.poll() is None:
                    server.terminate()
                    try:
                        server.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.wait()
    print(f'PASS managed.{kind}', flush=True)


if __name__ == '__main__':
    for mode in ('decline', 'silent'):
        case(mode)
