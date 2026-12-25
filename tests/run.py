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


def unmarked(path, text):
    """The text without its marks, and where each mark stood."""
    marks, lines = {}, []
    for number, line in enumerate(text.split("\n"), 1):
        while m := MARK.search(line):
            marks[m[1]] = f"{path}:{number}:{len(line[:m.start()].encode()) + 1}"
            line = line[:m.start()] + line[m.end():]
        lines.append(line)
    return "\n".join(lines), marks


def case(name):
    """The files of a case, without their marks, and the lines hzgen must print."""
    parts = re.split(r"^== (\S+) ==\n", get(REFUSE, name), flags=re.M)
    files, marks, wanted = {}, {}, []
    need(parts[0] == "", f"{name}: a case starts with a file")
    for path, text in zip(parts[1::2], parts[2::2]):
        if path == "expect":
            wanted = text.splitlines()
            continue
        body, here = unmarked(path, text)
        marks |= here
        # A last line that holds only a mark is the end of the file, with no line of its own.
        if re.fullmatch(r"(?s)(.*\n)?@[0-9]\n", text):
            body = body.removesuffix("\n")
        files[path] = body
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


# A small group, locked at version 1 by the rows below.
DEMO = """group demo version 1 open "Demo."
enum colour "Colours." { red = 0 "Red." blue = 1 "Blue." }
record spot "A place." { x: i32 range 0..9 c: colour }
interface top made by server root "Root." {
  states shut, wide
  request paint = 1 (s: spot) from shut to wide faults wet "Paint."
  event dry = 1 (t: u64) "Dry."
  fault wet = 100 "Still wet."
}
"""


class Demo(Tree):
    def __init__(self, text=DEMO):
        super().__init__(empty=True)
        for path, body in (("groups", "demo\n"), ("bundles", ""), ("paths", ""), ("samples", ""), ("demo.hzn", text)):
            put(self.path, "protocol/" + path, body)


def digests(tree):
    status, out, err = hzgen(tree, "digest")
    need(status == 0 and err == "", f"digest: exit {status}: {err}")
    found = dict(line.split(" ") for line in out.splitlines())
    need(all(re.fullmatch("[0-9a-f]{16}", d) for d in found.values()), f"digest: {out!r}")
    return found


def changed(old, new, text=DEMO):
    need(text.count(old) == 1, f"{old!r} is there {text.count(old)} times")
    return text.replace(old, new)


def after_lock(edits):
    """Locks DEMO, applies each edit, and compares what check says; an empty list means it is accepted."""
    for new, expected in edits:
        with Demo() as tree:
            status, out, err = hzgen(tree, "lock", "demo")
            need((status, out, err) == (0, "", ""), f"lock: exit {status}: {out + err}")
            lock = get(tree, "protocol/protocol.lock").splitlines()
            text, marks = unmarked("protocol/demo.hzn", new)
            put(tree, "protocol/demo.hzn", text)
            wanted = []
            for line in expected:
                at, _, rest = line.partition(" ")
                if at == "lock":
                    # "lock LINE-START|message": where that line stands in the lock file.
                    start, rest = rest.split("|")
                    where = [n for n, l in enumerate(lock, 1) if l.startswith(start)]
                    need(len(where) == 1, f"{start!r} is not one line of the lock")
                    place = f"protocol/protocol.lock:{where[0]}:1"
                else:
                    place = marks[at[1:]]
                wanted.append(f"{place}: G22: {rest}\n")
            status, out, err = hzgen(tree, "check")
            need((status, out, err) == (1 if wanted else 0, "", "".join(wanted)),
                 f"{new}\n    exit {status}\n      wanted {''.join(wanted)!r}\n      got    {out + err!r}")
    return f"{len(edits)} edits"


@row("gen.canon.link")
def _():
    with Tree() as tree:
        lock = os.path.join(tree, "protocol", "protocol.lock")
        if os.path.exists(lock):
            os.remove(lock)
        status, out, err = hzgen(tree, "lock", "link")
        need((status, out, err) == (0, "", ""), f"exit {status}: {out + err}")
        need(get(tree, "protocol/protocol.lock") == get(ROOT, "tests/pinned/link.lock"), "other lines than the pinned ones")


@row("gen.digest.pinned")
def _():
    with Tree() as tree:
        found = digests(tree)
    need(list(found) == ["link", "core"], f"the groups are {list(found)}")
    need(found["link"] == get(ROOT, "tests/pinned/link.digest").strip(), f"link is {found['link']}")


@row("gen.digest.moves")
def _():
    moves = [
        ("range 0..9", "range 0..8"), ("dry = 1", "dry = 2"), ("event dry", "event dried"), ("states shut, wide", "states shut, wide, ajar"),
        ("(t: u64)", "(t: i64)"), ("(t: u64)", "(when: u64)"), ("red = 0", "crimson = 0"), (" from shut to wide", " to wide"),
        ("wet = 100 \"", "wet = 100 unprompted \""), ("open", "granted"),
        ("version 1", "version 2"), ("x: i32 range 0..9 c: colour", "c: colour x: i32 range 0..9"),
    ]
    stays = [
        ("\"Paint.\"", "\"Paint it all.\""), ("record spot", "# a comment\nrecord   spot"),
        ("(s: spot) from shut", "(\n s : spot )\n from shut"), ("red = 0 \"Red.\" blue = 1 \"Blue.\"", "blue = 1 \"Blue.\" red = 0 \"Red.\""),
        (" faults wet", ""),
    ]
    with Demo() as tree:
        before = digests(tree)["demo"]
        for (old, new), moved in [(e, True) for e in moves] + [(e, False) for e in stays]:
            text = changed(old, new)
            if new == "states shut, wide, ajar":
                put(tree, "protocol/paths", "demo.top ajar: by hand\n")
            if (old, new) == (" faults wet", ""):
                text = changed("wet = 100 \"", "wet = 100 unprompted \"", text)
                put(tree, "protocol/demo.hzn", changed("wet = 100 \"", "wet = 100 unprompted \""))
                before = digests(tree)["demo"]
            put(tree, "protocol/demo.hzn", text)
            after = digests(tree)["demo"]
            put(tree, "protocol/paths", "")
            need((after != before) == moved, f"{old!r} to {new!r}: the digest {'stays' if moved else 'moves'}")
        # Types of another group count, and only those that are used.
        side = 'group side version 0 open "Side."\ninterface top made by server root "Root." {{ request a = 1 (b: demo.spot) "A." }}\n{}'
        put(tree, "protocol/groups", "demo\nside\n")
        put(tree, "protocol/side.hzn", side.format(""))
        put(tree, "protocol/demo.hzn", DEMO)
        before = digests(tree)["side"]
        put(tree, "protocol/demo.hzn", changed("red = 0", "crimson = 0"))
        need(digests(tree)["side"] != before, "a type used through a record does not count")
        put(tree, "protocol/demo.hzn", changed("(t: u64)", "(t: i64)"))
        need(digests(tree)["side"] == before, "what is not used counts")
    return f"{len(moves)} move it, {len(stays)} do not"


@row("gen.lock.keeps")
def _():
    was = "has changed since version 1 was locked"
    return after_lock([
        (DEMO, []),
        (changed("\"Paint.\"", "\"Paint it all.\""), []),
        (changed(' blue = 1 "Blue."', ""), ['lock value demo.colour 1|"value demo.colour 1 blue" is gone']),
        (changed("blue = 1", "@1azure = 1"), [f'@1 "value demo.colour 1" {was}']),
        (changed("t: u64", "t: i64").replace("event dry", "event @1dry"), [f'@1 "event demo.top 1" {was}']),
        (changed("0..9 c", "0..99 c").replace("{ x", "{ @1x"), [f'@1 "field demo.spot 0" {was}']),
        (changed("shut, wide", "wide, shut").replace("shut to wide", "wide to shut").replace(" top", " @1top").replace(" paint", " @2paint"),
         [f'@1 "interface demo.top" {was}', f'@2 "request demo.top 1" {was}']),
        (changed("c: colour", "c: colour @1d: bool"), ["@1 a locked record takes no new fields"]),
        (changed("dry = 1", "@1dry = 2"), ['@1 "event demo.top 2" is new and needs since 2',
                                          'lock event demo.top 1|"event demo.top 1 dry" is gone']),
        (changed("open", "granted").replace("demo", "@1demo", 1), ["@1 the group was open"]),
        (changed("version 1", "version @13"), ["@1 the version may stay at 1 or become 2"]),
        (changed("version 1", "version @10"), ["@1 the version may stay at 1 or become 2"]),
    ])


@row("gen.lock.adds")
def _():
    two = changed("version 1", "version 2")
    more = 'event wind = 2 () since 2 "Wind."\n  fault wet'
    late = f"{two}enum size \"Sizes.\" {{ big = 0 \"Big.\" }}\nrecord box \"A box.\" {{ s: size }}\n"
    return after_lock([
        (two, []),
        (changed("fault wet", more, two), []),
        (changed("blue = 1 \"Blue.\"", "blue = 1 \"Blue.\" green = 2 since 2 \"Green.\"", two), []),
        (late, []),
        (changed("fault wet", 'event @1wind = 2 () "Wind."\n  fault wet', two), ['@1 "event demo.top 2" is new and needs since 2']),
        (changed("fault wet", 'event @1wind = 2 () since 1 "Wind."\n  fault wet', two), ['@1 "event demo.top 2" is new and needs since 2']),
        (changed("version 1", "version @11") + 'enum size "Sizes." { big = 0 "Big." }\n',
         ["@1 the group has new parts, so its version must become 2"]),
    ])


@row("gen.lock.zero")
def _():
    with Demo(changed("version 1", "version 0")) as tree:
        said = "protocol/demo.hzn:1:20: G22: a group at version 0 cannot be locked\n"
        need(hzgen(tree, "lock", "demo") == (1, "", said), f"locking version 0: {hzgen(tree, 'lock', 'demo')}")
        need(not os.path.exists(os.path.join(tree, "protocol/protocol.lock")), "a lock file was written")
        put(tree, "protocol/demo.hzn", changed("version 1", "version 0").replace("dry = 1", "dry = 7"))
        need(hzgen(tree, "check") == (0, "", ""), "version 0 may change freely")


@row("gen.lock.whole")
def _():
    with Demo() as tree:
        need(hzgen(tree, "lock", "demo")[0] == 0, "lock demo")
        good = get(tree, "protocol/protocol.lock")
        lines = good.splitlines(keepends=True)
        for text, line, said in [
            (good.replace("horizon-lock 1", "horizon-lock 2"), 1, 'expected "horizon-lock 1"'),
            ("".join(lines[:2] + [lines[3], lines[2]] + lines[4:]), 4, "this line is out of order"),
            (good + "request other.top 1 a since 1 ()\n", len(lines) + 1, "this line belongs to no group"),
        ]:
            put(tree, "protocol/protocol.lock", text)
            got = hzgen(tree, "check")
            need(got == (1, "", f"protocol/protocol.lock:{line}:1: G22: {said}\n"), f"{said}: {got}")
        # Locking a second version keeps the rules, and leaves only the new lines.
        put(tree, "protocol/protocol.lock", good)
        put(tree, "protocol/demo.hzn", changed("dry = 1", "dry = 2"))
        need(hzgen(tree, "lock", "demo")[0] == 1 and get(tree, "protocol/protocol.lock") == good, "lock took a broken change")
        put(tree, "protocol/demo.hzn", changed("version 1", "version 2"))
        need(hzgen(tree, "lock", "demo") == (0, "", ""), "lock version 2")
        need(get(tree, "protocol/protocol.lock") == good.replace("group demo 1", "group demo 2"), "version 2 is not in the lock")
        need(sorted(os.listdir(os.path.join(tree, "protocol"))) ==
             ["bundles", "demo.hzn", "groups", "paths", "protocol.lock", "samples"], "something is left behind")
    with Tree() as tree:
        lock = os.path.join(tree, "protocol", "protocol.lock")
        if os.path.exists(lock):
            os.remove(lock)
        got = hzgen(tree, "check")
        need(got == (1, "", "protocol/link.hzn:1:7: G22: link must be locked: run hzgen lock link\n"), f"link not locked: {got}")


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
