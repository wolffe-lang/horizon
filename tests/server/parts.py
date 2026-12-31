"""Split the files of a group of rows into parts by the time that they take, so that the hosted jobs take about as long as each other.

    parts.py run GROUP PART WOLF TIER FILE...    the rows of one part; each of them has to have run, once
    parts.py list GROUP PART FILE...             its files
    parts.py check TALK_FILE... -- REST_FILE...  the parts hold every row under server/ once, and the hosted jobs run every part
"""

from collections import Counter
from pathlib import Path
import re
import subprocess
import sys


# These files use the canonical top-level, zero-argument test declarations.
DECLARED = re.compile(r'^(?:pub[ \t]+)?fn[ \t]+(test_[A-Za-z0-9_]+)[ \t]*\(\s*\)', re.M)
WORKFLOW = '.github/workflows/server.yml'
PARTS = 3
# Seconds for each row in the release build, as measured on a hosted Linux machine. Each row is compiled as a program of its own,
# and nearly all of the time is the compiler's: a row that needs more of the server takes longer, whatever it does then. A file that
# is not named here counts as one of the slowest.
SECONDS = {
    'box': 12, 'clip': 29, 'conn': 40, 'control': 26, 'desk': 16, 'dress': 7, 'hung': 35, 'launch': 26, 'look': 7, 'own': 12, 'panels': 40,
    'pixels': 20, 'pull': 12, 'room': 13, 'round': 10, 'session_manager': 5, 'shell': 31, 'start': 27, 'strip': 7, 'talk': 41,
    'areas': 1, 'floating': 1, 'hands': 1, 'keeper': 1, 'keymap': 1, 'keys': 1, 'menu': 1, 'pace': 1, 'pool': 1, 'record': 1, 'said': 2,
    'session': 1, 'shape': 1, 'surface': 2, 'zone': 1,
}
SLOWEST = 41
# What the hosted job of the last part of `rest` does besides its rows: the build of the programs, and the programs themselves.
PROGRAMS = 300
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


def plan(group, files):
    if len(files) < PARTS or len(set(files)) != len(files):
        raise ValueError(f'need at least {PARTS} distinct files')
    inventory = {file: rows(file) for file in files}
    takes = {file: len(inventory[file]) * SECONDS.get(module(file), SLOWEST) for file in files}
    assigned = [set() for _ in range(PARTS)]
    load = [0] * PARTS
    if group == 'rest':
        load[-1] = PROGRAMS
    # Keep a file intact. Give the next longest file to the part that has least to do.
    # Ties preserve the input file order and prefer the first part.
    for file in sorted(files, key=lambda f: -takes[f]):
        use = load.index(min(load))
        assigned[use].add(file)
        load[use] += takes[file]
    parts = [[file for file in files if file in group] for group in assigned]
    expected = [row for file in files for row in inventory[file]]
    members = [[row for file in part for row in inventory[file]] for part in parts]
    require_exact(expected, [row for part in members for row in part])
    return parts, members, expected, load


def jobs(text):
    """The builds that the hosted jobs are made for."""
    return re.findall(r'^ +build: \[(.*)\]$', text, re.M)


def minutes(text):
    """How long a hosted job may take."""
    found = re.findall(r'^    timeout-minutes: (\d+)$', text, re.M)
    if len(found) != 1:
        raise ValueError(f'{WORKFLOW}: expected one limit of time, not {found}')
    return int(found[0])


def in_time(group, load, limit):
    """A part that is expected to need more than four fifths of the limit is to be divided before it is stopped in the middle."""
    for i, seconds in enumerate(load):
        if seconds > limit * 60 * 4 // 5:
            raise ValueError(f'{group}-{i + 1} would take about {seconds // 60} of {limit} minutes: make more parts')


def check(group, expected):
    for kind, wrong in (('missing', expected[1:]), ('doubled', expected + expected[:1])):
        try:
            require_exact(expected, wrong)
        except ValueError as exc:
            print(f'PASS {group}.control.{kind}: {exc}')
        else:
            raise ValueError(f'{kind} row was not rejected')


def run(group, wolf, tier, files, expected):
    seen = []
    with subprocess.Popen([wolf, 'test', '--deny-warnings', '--error-limit=6', tier, *files],
                          stdout=subprocess.PIPE, text=True, encoding='utf-8', errors='replace') as proc:
        for line in proc.stdout:
            print(line, end='', flush=True)
            match = RAN.match(line)
            if match:
                seen.append(match.groups())
        code = proc.wait()
    if code:
        return code
    require_exact(expected, seen)
    print(f'PASS {group}.executed rows={len(seen)}')
    return 0


def check_all(files):
    middle = files.index('--')
    groups = {'talk': files[:middle], 'rest': files[middle + 1:]}
    whole = [row for file in sorted(map(str, Path('server').glob('*_test.lu'))) for row in rows(file)]
    unknown = sorted(set(SECONDS) - {module(file) for file, _ in whole})
    if unknown:
        raise ValueError(f'no such files, but a time for each row: {unknown}')
    text = Path(WORKFLOW).read_text(encoding='utf-8')
    limit = minutes(text)
    found, names = [], ['default']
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
            names.append(f'release {group} {i + 1}')
    require_exact(whole, found)
    if jobs(text) != [', '.join(names)]:
        raise ValueError(f'{WORKFLOW}: the builds are {jobs(text)} and should be {names}')
    print(f'PASS parts.all rows={len(whole)}, and a hosted job for each part')


def main(args):
    mode, *rest = args
    if mode == 'check':
        check_all(rest)
        return 0
    if mode == 'run':
        group, part, wolf, tier, *files = rest
    elif mode == 'list':
        group, part, *files = rest
    else:
        raise ValueError(f'unknown mode: {mode}')
    parts, members, *_ = plan(group, files)
    if part not in [str(i + 1) for i in range(PARTS)]:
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
