"""Separate processes: authenticated End Session, application Cancel, timed owner cleanup, and the time a shell gets at the end.

    managed.py [--release] [ROW...]
"""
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
# Three seconds and a clock step: what a program gets after it is told to terminate.
INTERVAL = 3.01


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


def shell(kind):
    """The shell hears the farewell, is told to terminate, and is ended only when its interval is over."""
    with tempfile.TemporaryDirectory(prefix='hz-') as where:
        place = Path(where)
        (place / 'apps').mkdir()
        shutil.copy(ROOT / 'server/app_table/hollow.aurora-app', place / 'apps')
        manager = place / 'manager'
        if kind == 'both':
            # It never ends by itself. The real one would do its work while the shell has its time.
            executable(manager, '/bin/sleep', '60')
        else:
            executable(manager, BIN / 'horizon-manager', '--catalogue', place / 'apps', '--programs', place)
        output = place / 'output'
        with output.open('w') as log:
            server = subprocess.Popen([BIN / 'horizon-headless', '--manager', manager, '--shell',
                                       f'{BIN / "horizon-close-probe"} shell {place} {kind}', place / 'screen'],
                                      stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                      env={'HOME': where, 'SHELL': '/bin/sh', 'PATH': '/usr/bin:/bin'})
            try:
                limit = time.monotonic() + 10
                while not contents(place / 'panel-ready') or kind != 'both' and 'horizon-manager: ready' not in contents(output):
                    assert server.poll() is None and time.monotonic() < limit, ('no shell or no manager', contents(output))
                    time.sleep(0.02)
                pid = int(contents(place / 'panel-ready'))
                began = time.monotonic()
                if kind == 'signal':
                    server.terminate()
                else:
                    (place / 'start').touch()
                status = server.wait(timeout=15)
                took = time.monotonic() - began
            finally:
                if server.poll() is None:
                    server.kill()
                    server.wait()
        said = contents(output)
        late = 'the shell did not end in time and is ended' in said
        assert status == 0, (status, said)
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            pass
        else:
            raise AssertionError(f'the shell is still there: {said}')
        if kind in ('saves', 'signal'):
            assert contents(place / 'saved') == 'goodbye', f'the shell had no time to save: {took:.2f} s, {said}'
            assert not late and took < INTERVAL, (took, said)
        elif kind == 'prompt':
            assert not late and took < INTERVAL - 1, f'a shell that left at once was waited for: {took:.2f} s, {said}'
        elif kind == 'stays':
            assert contents(place / 'term') == 'TERM', f'the shell was not told to terminate: {took:.2f} s, {said}'
            assert late and INTERVAL <= took < INTERVAL + 2, (took, said)
        else:
            assert 2 * INTERVAL <= took < 2 * INTERVAL + 2, f'the shell and the manager together: {took:.2f} s, {said}'
    print(f'PASS managed.{kind} ({took:.2f} s)', flush=True)


ROWS = {'decline': case, 'silent': case, 'saves': shell, 'signal': shell, 'stays': shell, 'prompt': shell, 'both': shell}


def main():
    asked = [a for a in sys.argv[1:] if a != '--release']
    unknown = [a for a in asked if a not in ROWS]
    if unknown:
        sys.exit(f'managed: no such row: {unknown}')
    bad = 0
    for name in asked or ROWS:
        try:
            ROWS[name](name)
        except (AssertionError, subprocess.TimeoutExpired) as e:
            print(f'FAIL managed.{name}: {e!r}', flush=True)
            bad += 1
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
