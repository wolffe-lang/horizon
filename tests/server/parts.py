"""Divide the rows into parts by the time that they take, so that the hosted jobs take about as long as each other.

    parts.py run GROUP PART WOLF TIER FILE...    the rows of one part; each of them has to have run, once
    parts.py list GROUP PART FILE...             its files
    parts.py check TALK_FILE... -- REST_FILE...  for each build the parts hold every row under server/ once, and the hosted jobs run
                                                 every part
    parts.py took BEGAN JOB                      how long a hosted job took, for its summary; BEGAN is the clock when it began

The rows of the default build are one group, `default`. Those of the release build are two, `talk` and `rest`.
"""

from collections import Counter
import os
from pathlib import Path
import re
import subprocess
import sys
import time


# These files use the canonical top-level, zero-argument test declarations.
DECLARED = re.compile(r'^(?:pub[ \t]+)?fn[ \t]+(test_[A-Za-z0-9_]+)[ \t]*\(\s*\)', re.M)
WORKFLOW = '.github/workflows/server-parts.yml'
# Each calls a workflow with the jobs of one system, once for Linux and once for macOS.
CALLERS = {'.github/workflows/server.yml': 'server-parts', '.github/workflows/ci.yml': 'ci-rows'}
PARTS = {'default': 4, 'talk': 3, 'rest': 5}
# Seconds for each row in the default and in the release build, on the slowest hosted Linux machine that was seen; a quick one takes little
# more than half of it. Each row is compiled as a program of its own, and nearly all of the time is the compiler's: a row that needs
# more of the server takes longer, whatever it does then. A file that is not named here counts as one of the slowest.
SECONDS = {
    'areas': (1, 2), 'box': (4, 12), 'carry': (9, 32), 'clip': (8, 29), 'closing': (10, 46), 'conn': (10, 46), 'control': (7, 27), 'desk': (9, 16),
    'dress': (4, 8),
    'floating': (1, 1), 'glass': (2, 8), 'hands': (1, 1), 'hung': (8, 37), 'keeper': (1, 1), 'keymap': (1, 1), 'keys': (1, 1), 'launch': (7, 31), 'look': (4, 8),
    'kin': (7, 34), 'menu': (1, 1), 'own': (5, 18), 'pace': (1, 1), 'panels': (10, 52), 'pixels': (10, 20), 'pool': (1, 1), 'pull': (5, 16), 'record': (1, 1),
    'room': (6, 24), 'round': (4, 16), 'said': (1, 4), 'session': (1, 1), 'session_manager': (1, 5), 'settings': (1, 2), 'shape': (1, 1), 'shell': (10, 32),
    'start': (7, 34), 'strip': (4, 7), 'surface': (1, 3), 'talk': (10, 46), 'unit': (9, 32), 'wishes': (8, 30), 'zone': (1, 1),
}
SLOWEST = (10, 52)
# What the hosted job of a group's last part does besides its rows: the build of the programs, the programs themselves and all else.
PROGRAMS = {'default': 420, 'talk': 0, 'rest': 320}
RAN = re.compile(r'^test ([^\s:]+)::(test_[A-Za-z0-9_]+) \.\.\. ')


def rows(file):
    names = DECLARED.findall(Path(file).read_text(encoding='utf-8'))
    if not names or len(set(names)) != len(names):
        raise ValueError(f'{file}: expected unique rows')
    return [(file, name) for name in names]


def require_exact(expected, seen):
    before, after = Counter(expected), Counter(seen)
    if before != after:
        def say(counts):
            return ', '.join(f'{file}::{name} ({n})' for (file, name), n in sorted(counts.items())) or 'none'

        raise ValueError(f'rows: missing {say(before - after)}; extra {say(after - before)}')


def module(file):
    return Path(file).name[:-len('_test.lu')]


def seconds(group, file):
    """How long one row of this file takes in this group's build."""
    return SECONDS.get(module(file), SLOWEST)[0 if group == 'default' else 1]


def plan(group, files):
    count = PARTS[group]
    if len(files) < count or len(set(files)) != len(files):
        raise ValueError(f'need at least {count} distinct files')
    inventory = {file: rows(file) for file in files}
    takes = {file: len(inventory[file]) * seconds(group, file) for file in files}
    assigned = [set() for _ in range(count)]
    load = [0] * count
    load[-1] = PROGRAMS[group]
    # Keep a file intact. Give the next longest file to the part that has least to do.
    # Ties preserve the input file order and prefer the first part.
    for file in sorted(files, key=lambda f: -takes[f]):
        use = load.index(min(load))
        assigned[use].add(file)
        load[use] += takes[file]
    parts = [[file for file in files if file in group_] for group_ in assigned]
    expected = [row for file in files for row in inventory[file]]
    members = [[row for file in part for row in inventory[file]] for part in parts]
    require_exact(expected, [row for part in members for row in part])
    if not all(members):
        raise ValueError(f'{group}: a part without a row: make fewer parts')
    return parts, members, expected, load


def jobs(text):
    """The builds that the hosted jobs are made for."""
    return re.findall(r'^ +build: \[(.*)\]$', text, re.M)


def minutes(text):
    """How long a hosted job of a part may take."""
    found = re.findall(r'^    timeout-minutes: (\d+)$', text, re.M)
    if len(found) != 1:
        raise ValueError(f'{WORKFLOW}: expected one limit of time, not {found}')
    return int(found[0])


def in_time(group, load, limit):
    """A part that is expected to need more than four fifths of the limit is to be divided before it is stopped in the middle."""
    for i, takes in enumerate(load):
        if takes > limit * 60 * 4 // 5:
            raise ValueError(f'{group}-{i + 1} would take about {takes // 60} of {limit} minutes: make more parts')


def check(group, expected):
    for kind, wrong in (('missing', expected[1:]), ('doubled', expected + expected[:1])):
        try:
            require_exact(expected, wrong)
        except ValueError as exc:
            print(f'PASS {group}.control.{kind}: {exc}')
        else:
            raise ValueError(f'{kind} row was not rejected')


def summary(text):
    """For the page of a hosted run. Elsewhere nobody reads it."""
    path = os.environ.get('GITHUB_STEP_SUMMARY')
    if path:
        with open(path, 'a', encoding='utf-8') as f:
            f.write(text)


def run(group, wolf, tier, files, expected):
    seen, took, last = [], Counter(), time.monotonic()
    with subprocess.Popen([wolf, 'test', '--deny-warnings', '--error-limit=6', tier, *files],
                          stdout=subprocess.PIPE, text=True, encoding='utf-8', errors='replace') as proc:
        for line in proc.stdout:
            print(line, end='', flush=True)
            match = RAN.match(line)
            if match:
                seen.append(match.groups())
                now = time.monotonic()
                took[match[1]] += now - last
                last = now
        code = proc.wait()
    ran = Counter(file for file, _ in seen)
    summary('| file | rows | seconds | a row | counted with |\n|---|---|---|---|---|\n' + ''.join(
        f'| {module(file)} | {ran[file]} | {s:.0f} | {s / ran[file]:.1f} | {seconds(group, file)} |\n' for file, s in took.most_common()) + '\n')
    if code:
        return code
    require_exact(expected, seen)
    print(f'PASS {group}.executed rows={len(seen)}')
    return 0


def took(began, job):
    """The line for a job's summary. It never fails a job."""
    limit = minutes(Path(WORKFLOW).read_text(encoding='utf-8'))
    spent = (time.time() - int(began)) / 60
    line = f'{job}: {spent:.0f} of {limit} minutes' + (', more than half of what it may take' if spent > limit / 2 else '')
    summary(line + '\n')
    print(line)


def check_all(files):
    middle = files.index('--')
    talk, rest = files[:middle], files[middle + 1:]
    whole = [row for file in sorted(map(str, Path('server').glob('*_test.lu'))) for row in rows(file)]
    unknown = sorted(set(SECONDS) - {module(file) for file, _ in whole})
    if unknown:
        raise ValueError(f'no such files, but a time for each row: {unknown}')
    text = Path(WORKFLOW).read_text(encoding='utf-8')
    limit = minutes(text)
    names = []
    for build, groups in (('default', {'default': sorted(talk + rest)}), ('release', {'talk': talk, 'rest': rest})):
        found = []
        for group, those in groups.items():
            _, members, expected, load = plan(group, those)
            check(group, expected)
            in_time(group, load, limit)
            try:
                in_time(group, [limit * 60], limit)
            except ValueError as exc:
                print(f'PASS {group}.control.time: {exc}')
            else:
                raise ValueError('a part that is too long was not rejected')
            for i, part in enumerate(members):
                print(f'PASS {group}.partition part{i + 1}={len(part)} of {len(expected)} rows, about {load[i] // 60} of {limit} minutes')
                found += part
                names.append(f'{group} {i + 1}' if build == group else f'{build} {group} {i + 1}')
        require_exact(whole, found)
        print(f'PASS {build}.all rows={len(whole)}')
    if jobs(text) != [', '.join(names)]:
        raise ValueError(f'{WORKFLOW}: the builds are {jobs(text)} and should be {names}')
    print(f'PASS parts.all {len(names)} parts, and a hosted job for each')
    for caller, called in CALLERS.items():
        gate(caller, called, Path(caller).read_text(encoding='utf-8'))


def gate(caller, called, text):
    """One job says whether everything is green on Linux, and does not wait for the others."""
    for what, want in (
            (f'it does not call {called} for Linux', rf'^  linux:\n    uses: \./\.github/workflows/{called}\.yml\n    with:\n      os: ubuntu-24\.04$'),
            ('all-linux has to need linux alone, and to run always', r'^  all-linux:\n(?:    .*\n)*?    needs: \[linux\]\n(?:    .*\n)*?    if: \$\{\{ always\(\) \}\}$'),
            ('all-linux has to be red unless linux ended green', r'^          ENDED: \$\{\{ needs\.linux\.result \}\}\n        run: test "\$ENDED" = success$')):
        if len(re.findall(want, text, re.M)) != 1:
            raise ValueError(f'{caller}: {what}')
    print(f'PASS parts.gate {caller}: one job for all of Linux')


def main(args):
    mode, *rest = args
    if mode == 'check':
        check_all(rest)
        return 0
    if mode == 'took':
        took(*rest)
        return 0
    if mode == 'run':
        group, part, wolf, tier, *files = rest
    elif mode == 'list':
        group, part, *files = rest
    else:
        raise ValueError(f'unknown mode: {mode}')
    parts, members, *_ = plan(group, files)
    if part not in [str(i + 1) for i in range(PARTS[group])]:
        raise ValueError(f'unknown part: {part}')
    index = int(part) - 1
    if mode == 'list':
        print('\n'.join(parts[index]))
        return 0
    print(f'PART {group}-{part} expected={len(members[index])}', flush=True)
    return run(group, wolf, tier, parts[index], members[index])


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError) as exc:
        print(f'FAIL parts: {exc}', file=sys.stderr)
        sys.exit(1)
