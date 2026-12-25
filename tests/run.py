"""Every row of hzgen. Run by tools/test."""
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARGS = [a for a in sys.argv[1:] if a != "--release"]
HZGEN = os.path.join(ROOT, "target", "release" if "--release" in sys.argv else "native", "hzgen")
REFUSE = os.path.join(ROOT, "tests", "refuse")
SYNTAX = {"G01", "G02", "G03", "G04", "G05", "G06"}
MARK = re.compile(r"@([0-9])")
rows = []


def row(name):
    def keep(fn):
        rows.append((name, fn))
        return fn
    return keep


class Wrong(Exception):
    pass


def need(ok, text):
    if not ok:
        raise Wrong(text)


def hzgen(tree, *args, env=None):
    done = subprocess.run([HZGEN, *args], cwd=tree, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    return done.returncode, done.stdout.decode(), done.stderr.decode()


def get(tree, path):
    with open(os.path.join(tree, path), "rb") as f:
        return f.read().decode()


def put(tree, path, text):
    path = os.path.join(tree, path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(text.encode())


class Tree:
    """A temporary tree, by default holding this repository's protocol/."""

    def __init__(self, empty=False):
        self.path = tempfile.mkdtemp(prefix="hzgen-")
        if not empty:
            shutil.copytree(os.path.join(ROOT, "protocol"), os.path.join(self.path, "protocol"))

    def __enter__(self):
        return self.path

    def __exit__(self, *_):
        shutil.rmtree(self.path)


def case(name):
    """The files of a case, without their marks, and the lines hzgen must print."""
    parts = re.split(r"^== (\S+) ==\n", get(REFUSE, name), flags=re.M)
    files, marks, wanted = {}, {}, []
    need(parts[0] == "", f"{name}: a case starts with a file")
    for path, text in zip(parts[1::2], parts[2::2]):
        if path == "expect":
            wanted = text.splitlines()
            continue
        lines = []
        for number, line in enumerate(text.split("\n"), 1):
            while m := MARK.search(line):
                marks[m[1]] = f"{path}:{number}:{len(line[:m.start()].encode()) + 1}"
                line = line[:m.start()] + line[m.end():]
            lines.append(line)
        # A last line that holds only a mark is the end of the file, with no line of its own.
        if re.fullmatch(r"(?s)(.*\n)?@[0-9]\n", text):
            lines.pop()
        files[path] = "\n".join(lines)
    out = []
    for line in wanted:
        m = MARK.match(line)
        need(m and m[1] in marks, f"{name}: no mark for {line!r}")
        out.append(f"{marks[m[1]]}: {line[m.end():].strip()}\n")
    need(out, f"{name}: a case expects something")
    groups = [n[9:-4] for n in files if n.endswith(".hzn")]
    for path, text in (("groups", "".join(g + "\n" for g in groups)), ("bundles", ""), ("paths", ""), ("samples", "")):
        files.setdefault("protocol/" + path, text)
    return files, "".join(out)


def refusals(want):
    names = sorted(n for n in os.listdir(REFUSE) if want(n))
    wrong = []
    for name in names:
        files, expected = case(name)
        with Tree(empty=True) as tree:
            for path, text in files.items():
                put(tree, path, text)
            status, out, err = hzgen(tree, "check")
        if (status, out, err) != (1, "", expected):
            wrong.append(f"{name}: exit {status}\n      wanted {expected!r}\n      got    {out + err!r}")
    need(not wrong, f"{len(wrong)} of {len(names)} cases\n    " + "\n    ".join(wrong))
    return f"{len(names)} cases"


def codes(want):
    missing = want - {n[:3] for n in os.listdir(REFUSE)}
    need(not missing, f"no case for {sorted(missing)}")
    return refusals(lambda n: n[:3] in want)


@row("gen.refuse.syntax")
def _():
    return codes(SYNTAX)


@row("gen.refuse.meaning")
def _():
    return codes({f"G{n:02}" for n in range(7, 26)} - {"G22"})


@row("gen.refuse.all")
def _():
    return refusals(lambda n: n.startswith("all-"))


@row("gen.accepts")
def _():
    with Tree() as tree:
        status, out, err = hzgen(tree, "check")
        need((status, out, err) == (0, "", ""), f"exit {status}: {out + err}")
        # The same tree with one word changed must not pass, or the row proves nothing.
        text = get(tree, "protocol/core.hzn")
        need("ref buffer" in text, "core has changed; choose another word")
        put(tree, "protocol/core.hzn", text.replace("ref buffer", "ref bufer", 1))
        status, _, err = hzgen(tree, "check")
        need(status == 1 and "G07" in err, f"a wrong core passes: exit {status}: {err}")


def main():
    if not os.path.exists(HZGEN):
        sys.exit(f"no {os.path.relpath(HZGEN, ROOT)}: run tools/build")
    failed = 0
    chosen = [r for r in rows if not ARGS or r[0] in ARGS]
    if not chosen:
        sys.exit("no such row")
    for name, fn in chosen:
        try:
            note = fn()
            print(f"PASS {name}" + (f" ({note})" if note else ""))
        except Wrong as e:
            failed += 1
            print(f"FAIL {name}: {e}")
    print(f"{len(chosen) - failed} of {len(chosen)} rows pass")
    sys.exit(1 if failed else 0)


main()
