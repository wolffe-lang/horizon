"""Split the files of a group of rows in two by the count of Wolf test rows, so that each hosted job has about half of them.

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


def plan(files):
    if len(files) < 2 or len(set(files)) != len(files):
        raise ValueError('need at least two distinct files')
    inventory = {file: rows(file) for file in files}
    assigned = [set(), set()]
    load = [0, 0]
    # Keep a file intact. Give the next largest file to the lighter shard.
    # Ties preserve the input file order and prefer the first shard.
    for file in sorted(files, key=lambda f: -len(inventory[f])):
        use = 0 if load[0] <= load[1] else 1
        assigned[use].add(file)
        load[use] += len(inventory[file])
    parts = [[file for file in files if file in group] for group in assigned]
    expected = [row for file in files for row in inventory[file]]
    members = [[row for file in part for row in inventory[file]] for part in parts]
    require_exact(expected, members[0] + members[1])
    return parts, members, expected


def jobs(text):
    """The builds that the hosted jobs are made for."""
    return re.findall(r'^ +build: \[(.*)\]$', text, re.M)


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
    found, names = [], ['default']
    for group, those in groups.items():
        _, members, expected = plan(those)
        check(group, expected)
        print(f'PASS {group}.partition part1={len(members[0])} part2={len(members[1])} all={len(expected)}')
        found += members[0] + members[1]
        names += [f'release {group} 1', f'release {group} 2']
    require_exact(whole, found)
    text = Path(WORKFLOW).read_text(encoding='utf-8')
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
    parts, members, _ = plan(files)
    if part not in ('1', '2'):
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
