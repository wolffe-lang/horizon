"""Every row of hzgen. Run by tools/test."""
import atexit
import hashlib
import importlib.util
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import memory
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
        shutil.copytree(os.path.join(ROOT, "hzgen", "parts"), os.path.join(self.path, "hzgen", "parts"))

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
    return codes({f"G{n:02}" for n in range(7, 30)} - {"G22"})


@row("gen.refuse.all")
def _():
    return refusals(lambda n: n.startswith("all-"))


@row("gen.accepts")
def _():
    with Written() as tree:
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
            # digest applies the same rules as check and does not look at gen/.
            status, _, err = hzgen(tree, "digest")
            need((status, err) == (1 if wanted else 0, "".join(wanted)),
                 f"{new}\n    exit {status}\n      wanted {''.join(wanted)!r}\n      got    {err!r}")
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
    need(list(found) == get(ROOT, "protocol/groups").split(), f"the groups are {list(found)}")
    said = "".join(f"{group} {digest}\n" for group, digest in found.items())
    # A digest that moves shuts out every program built before. Whoever means that changes the file with it.
    need(said == get(ROOT, "tests/pinned/digests"), f"not what tests/pinned/digests says:\n{said}")
    return ", ".join(said.splitlines())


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
        need(hzgen(tree, "digest")[0] == 0, "version 0 may change freely")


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


def files(tree, under="gen"):
    """Every file under a directory, with its bytes."""
    found = {}
    for at, _, names in os.walk(os.path.join(tree, under)):
        for n in names:
            path = os.path.join(at, n)
            with open(path, "rb") as f:
                found[os.path.relpath(path, tree)] = f.read()
    return found


class Written(Tree):
    """This repository's protocol/ with what hzgen writes from it."""

    def __init__(self):
        super().__init__()
        done = hzgen(self.path, "write")
        need(done == (0, "", ""), f"write: {done}")


@row("gen.write.same")
def _():
    with Written() as one, Written() as two:
        first = files(one)
        need(len(first) > 1, "nothing is written")
        need(first == files(two), "two directories, two results")
        for path in first:
            os.remove(os.path.join(two, path))
        env = {"HOME": "/nowhere", "LC_ALL": "C", "TZ": "Asia/Tokyo", "PATH": "/usr/bin", "USER": "someone"}
        need(hzgen(two, "write", env=env) == (0, "", ""), "write in another environment")
        need(first == files(two), "another environment, another result")
        need(all(one.encode() not in text and b"\r" not in text for text in first.values()), "a path or a CR in the output")
        listed = {f"gen/{l[66:]}": l[:64] for l in get(one, "gen/MANIFEST").splitlines() if not l.startswith("#")}
        need(listed == {p: hashlib.sha256(b).hexdigest() for p, b in first.items() if p != "gen/MANIFEST"}, "the manifest")
        need(list(listed) == sorted(listed), "the manifest's order")
    return f"{len(first)} files"


@row("gen.write.whole")
def _():
    need(os.geteuid() != 0, "this row needs an ordinary user: root may write anywhere")
    with Written() as tree:
        before = files(tree)
        # A change that every kind of output shows.
        put(tree, "protocol/core.hzn", changed("text: string max 1024", "text: string max 1000", get(tree, "protocol/core.hzn")))
        # gen/ itself holds only the manifest, which is written last: by then every other new file is ready.
        for sub in [".", *sorted(os.listdir(os.path.join(tree, "gen")))]:
            closed = os.path.join(tree, "gen", sub)
            if not os.path.isdir(closed):
                continue
            os.chmod(closed, 0o555)
            status, out, err = hzgen(tree, "write")
            os.chmod(closed, 0o755)
            changed_by = "cannot write" in err
            need(status == 2 and out == "" and changed_by, f"gen/{sub} closed: exit {status}: {out + err}")
            need(files(tree) == before, f"gen/{sub} closed: something changed")
        need(hzgen(tree, "write") == (0, "", "") and files(tree) != before, "and with all of them open it is written")
        stamp = os.stat(os.path.join(tree, "gen/MANIFEST")).st_mtime_ns
        need(hzgen(tree, "write") == (0, "", ""), "a second write")
        need(os.stat(os.path.join(tree, "gen/MANIFEST")).st_mtime_ns == stamp, "an unchanged file was written again")


@row("gen.elsewhere")
def _():
    """Another project's own messages: a description with `link` and one group, and the parts from this repository."""
    parts = os.path.join(ROOT, "hzgen", "parts")
    with Tree(empty=True) as tree:
        shutil.rmtree(os.path.join(tree, "hzgen"))
        for f in ("link.hzn", "protocol.lock"):
            put(tree, "protocol/" + f, get(ROOT, "protocol/" + f))
        for f, text in (("groups", "link\nfiles\n"), ("bundles", "window link files\n"), ("paths", ""), ("samples", "")):
            put(tree, "protocol/" + f, text)
        put(tree, "protocol/files.hzn", get(ROOT, "tests/wire/files.hzn"))
        status, out, err = hzgen(tree, "write")
        need(status == 2 and "cannot read hzgen/parts" in err, f"without the parts: exit {status}: {out + err}")
        need(hzgen(tree, "write", "--parts", parts) == (0, "", ""), "it is written")
        need(hzgen(tree, "check", "--parts", parts) == (0, "", ""), "and is up to date")
        for wrong in (["write", "--parts"], ["--parts", parts], ["write", "--parts", parts, "more"], ["write", "--part", parts]):
            need(hzgen(tree, *wrong)[0] == 2, f"{wrong} is taken")
        said = []
        for side, name in (("server", "server"), ("client", "window")):
            os.makedirs(os.path.join(tree, name))
            for f in os.listdir(os.path.join(tree, "gen", side)):
                shutil.copy(os.path.join(tree, "gen", side, f), os.path.join(tree, name, f))
            said += [run("wolf", tree, f"{name}/{name}{kind}_test.lu").strip() for kind in ("", "_bad")]
    need(all(re.fullmatch(r"[1-9]\d* cases", s) for s in said), str(said))
    return ", ".join(said)


@row("gen.check.stale")
def _():
    with Written() as tree:
        good = files(tree)
        need(hzgen(tree, "check") == (0, "", ""), f"a fresh tree: {hzgen(tree, 'check')}")
        def said(want):
            before = files(tree)
            got = hzgen(tree, "check")
            need(got == (1, "", want), f"wanted {want!r}\n    got {got}")
            need(files(tree) == before, "check changed something")
        put(tree, "gen/doc/link.md", good["gen/doc/link.md"].decode() + "x")
        os.remove(os.path.join(tree, "gen/doc/core.md"))
        said("gen/doc/core.md: missing: run hzgen write\ngen/doc/link.md: not what hzgen writes: run hzgen write\n")
        need(hzgen(tree, "write") == (0, "", "") and files(tree) == good, "write repairs both")
        put(tree, "gen/doc/mine.md", "by hand\n")
        said("gen/doc/mine.md: hzgen writes no such file\n")
        need(hzgen(tree, "write") == (1, "", "gen/doc/mine.md: hzgen writes no such file\n"), "write beside a strange file")
        # A file that an older hzgen wrote, by its manifest, is removed.
        put(tree, "gen/MANIFEST", good["gen/MANIFEST"].decode() + hashlib.sha256(b"by hand\n").hexdigest() + "  doc/mine.md\n")
        need(hzgen(tree, "write") == (0, "", "") and files(tree) == good, "an old file goes")
    with Tree() as tree:
        need(hzgen(tree, "check")[0] == 1, "a tree without gen/ is stale")


@row("gen.fresh")
def _():
    got = hzgen(ROOT, "check")
    need(got == (0, "", ""), f"gen/ is not what hzgen writes: {got}")


@row("gen.doc.whole")
def _():
    with Written() as tree:
        for group in get(tree, "protocol/groups").split():
            page = get(tree, f"gen/doc/{group}.md")
            for said in re.findall(r'"([^"]*)"', re.sub(r"#[^\n]*", "", get(tree, f"protocol/{group}.hzn"))):
                need(said in page, f"{group}: the page does not say {said!r}")


WOLF = os.path.join(ROOT, ".wolf-bin", "wolf")
LUPIN = os.path.join(ROOT, ".wolf-bin", "lupin")


def compiled(tree, entry):
    """Builds a wolf program from a tree, and gives the path of what was made."""
    path = os.path.join(tree, entry)
    env = dict(os.environ, WOLF_STD=os.path.join(ROOT, ".wolf-bin", "std"))
    made = path + ".out"
    built = subprocess.run([WOLF, "build", "--deny-warnings", path, "-o", made], env=env, capture_output=True, timeout=300)
    need(built.returncode == 0, f"{entry} does not build:\n{(built.stdout + built.stderr).decode()[:3000]}")
    return made


def run(machine, tree, entry):
    """Runs a wolf program from a tree, compiled or interpreted, and gives what it printed."""
    path = os.path.join(tree, entry)
    env = dict(os.environ, WOLF_STD=os.path.join(ROOT, ".wolf-bin", "std"), LUPIN_STD=os.path.join(ROOT, ".wolf-bin", "std"))
    if machine == "wolf":
        command = [compiled(tree, entry)]
    else:
        command = [LUPIN, "run", path]
    done = subprocess.run(command, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=300)
    text = (done.stdout + done.stderr).decode()
    need(done.returncode == 0, f"{entry} by {machine}: exit {done.returncode}:\n{text[:3000]}")
    return text


def counter():
    spec = importlib.util.spec_from_file_location("count", os.path.join(ROOT, "tests", "count.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sides():
    """The generated files: the directory, the name, and the groups. The server's holds every group, a client's those of its bundle."""
    bundles = [l.split() for l in get(ROOT, "protocol/bundles").splitlines() if l and not l.startswith("#")]
    return [("server", "server", get(ROOT, "protocol/groups").split())] + [("client", name, held) for name, *held in bundles]


class Wired(Tree):
    """The generated files as modules, with the programs of tests/wire beside them."""

    def __init__(self):
        super().__init__(empty=True)
        for side, name, _ in sides():
            os.makedirs(os.path.join(self.path, name))
            source = os.path.join(ROOT, "gen", side)
            need(os.path.exists(os.path.join(source, name + ".lu")), f"there is no gen/{side}/{name}.lu")
            for f in os.listdir(source):
                if f.startswith(name) and f.endswith(".lu"):
                    shutil.copy(os.path.join(source, f), os.path.join(self.path, name, f))
            for f in os.listdir(os.path.join(ROOT, "tests", "wire")):
                if f.startswith(name + "_"):
                    shutil.copy(os.path.join(ROOT, "tests", "wire", f), os.path.join(self.path, name))
        for f in ("talk.lu", "panel.lu"):
            shutil.copy(os.path.join(ROOT, "tests", "wire", f), self.path)


@row("gen.file.alone")
def _():
    for side, name, _ in sides():
        with Tree(empty=True) as tree:
            put(tree, f"{name}/{name}.lu", get(ROOT, f"gen/{side}/{name}.lu"))
            put(tree, "main.lu", f"use {name}\n\nfn main() {{\n    print(\"{{{name}.LARGEST}}\")\n}}\n")
            need(run("wolf", tree, "main.lu") == "65536\n", f"{name} alone")
    return f"{len(sides())} files"


@row("gen.file.clean")
def _():
    for path, body in files(ROOT).items():
        if path.endswith(".lu"):
            code = re.sub(r"//[^\n]*", "", body.decode())
            need(not re.search(r"\b(unsafe|extern|spawn)\b", code), f"{path} holds unsafe, extern or spawn")
            # A test program may read its arguments; what a program imports may reach nothing.
            need(path.endswith("_test.lu") or not re.search(r"\b(fs|net|os|env|time)_[a-z]", code), f"{path} reaches the system")
            need(not re.findall(r"^use (?!std\.)", code, flags=re.M), f"{path} imports more than std")
    need(any(p.endswith(".lu") for p in files(ROOT)), "no wolf file is generated")


@row("wire.pinned")
def _():
    with Wired() as tree:
        run("wolf", tree, "server/server_pins_test.lu")
        run("wolf", tree, "app/app_pins_test.lu")


@row("wire.golden")
def _():
    def messages(held):
        return sum(len(re.findall(r"^  (?:request|event) ", get(ROOT, f"protocol/{g}.hzn"), flags=re.M)) for g in held)
    cases = len(re.findall(r"^golden ", get(ROOT, "gen/fixtures/golden"), flags=re.M))
    out = []
    with Wired() as tree:
        for _, name, held in sides():
            wanted = 3 * messages(held)
            need(name != "server" or wanted == cases, f"{cases} golden cases for {wanted // 3} messages")
            said = run("wolf", tree, f"{name}/{name}_test.lu")
            need(said == f"{wanted} cases\n", f"{name}: {wanted} cases wanted: {said[:3000]}")
            out.append(f"{name} {wanted}")
    return f"cases written and read: {', '.join(out)}"


@row("wire.sent")
def _():
    """Every function that sends puts its own arguments on the wire, whatever they are called."""
    done = 0
    with Wired() as tree:
        for side, name, _ in sides():
            public = set(re.findall(r"^pub fn (\w+)\(mut (?:s: Server, object: int|c: Client, \w+_: \w+Id)\b", get(ROOT, f"gen/{side}/{name}.lu"), flags=re.M))
            public -= {"move_to", "fault"}
            tried = {}
            for m in re.finditer(r"^    ok = (\w+)\(mut [sc], ", get(ROOT, f"gen/{side}/{name}_sent_test.lu"), flags=re.M):
                tried[m[1]] = tried.get(m[1], 0) + 1
            need(public and public == set(tried), f"{name}: functions not tried, or unknown: {sorted(public ^ set(tried))}")
            need(min(tried.values()) >= 3, f"{name}: a function is tried with fewer than three sets of values")
            said = run("wolf", tree, f"{name}/{name}_sent_test.lu")
            m = re.fullmatch(r"(\d+) cases\n", said)
            need(m and int(m[1]) == sum(tried.values()), f"{name}: {said[:3000]}")
            done += int(m[1])
    return f"{done} cases"


@row("wire.split")
def _():
    with Wired() as tree:
        got = run("wolf", tree, "talk.lu")
    wanted = get(ROOT, "tests/wire/talk.expected")
    need(got == wanted, f"wanted\n{wanted}\ngot\n{got}")


@row("wire.panel")
def _():
    """What only the shell may do, between its own client and the server: a panel, a popup on it, a menu, a choice, the window list."""
    with Wired() as tree:
        got = run("wolf", tree, "panel.lu")
    wanted = get(ROOT, "tests/wire/panel.expected")
    need(got == wanted, f"wanted\n{wanted}\ngot\n{got}")


@row("wire.start_receipt")
def _():
    """Predict exact packets for the three receipt messages, independently of hzgen."""
    with Written() as tree:
        fixture = get(tree, "gen/fixtures/golden")
        for group in ("commands", "launch"):
            need(get(tree, f"protocol/{group}.hzn").startswith(f"group {group} version 0 granted "),
                 f"{group} is not granted")
        bundles = {name: groups for name, *groups in
                   (line.split() for line in get(tree, "protocol/bundles").splitlines()
                    if line and not line.startswith("#"))}
        need([name for name, groups in bundles.items() if "launch" in groups] == ["manager"],
             "only the manager's client file should hold launch")

        def packet(name, mode, opcode, body):
            match = re.search(rf"^golden {re.escape(name)} {mode}\nobject (\d+)\nsequence (\d+)\n"
                              r"(?:arg [^\n]*\n)*hex ([^\n]+)$", fixture, re.M)
            need(match, f"missing {name} {mode}")
            obj, seq = map(int, match.groups()[:2])
            got = b"".join(bytes.fromhex(word.split("*")[0]) *
                           (int(word.split("*")[1]) if "*" in word else 1)
                           for word in match[3].split())
            body += bytes(-len(body) % 8)
            expected = struct.pack("<IIII", 16 + len(body), obj, opcode, seq) + body
            need(got == expected, f"{name} {mode}: wanted {expected.hex()}, got {got.hex()}")

        packet("control.started", "smallest", 10, struct.pack("<II", 0, 0))
        packet("control.started", "largest", 10, struct.pack("<II", 2**32 - 1, 4))
        packet("launch.start_wanted", "smallest", 3, struct.pack("<QI", 0, 0))
        packet("launch.start_finished", "largest", 3, struct.pack("<QI", 2**64 - 1, 4))
    return "4 receipt packets; granted groups"


@row("wire.clip")
def _():
    """A copy and a paste in pieces, and a refusal that crosses with pieces that are on their way."""
    with Wired() as tree:
        shutil.copy(os.path.join(ROOT, "tests", "wire", "clip.lu"), tree)
        got = run("wolf", tree, "clip.lu")
    wanted = get(ROOT, "tests/wire/clip.expected")
    need(got == wanted, f"wanted\n{wanted}\ngot\n{got}")


@row("wire.paths")
def _():
    """Files that are cut, pasted and moved, by their paths, and what crosses with word that they are gone."""
    with Wired() as tree:
        shutil.copy(os.path.join(ROOT, "tests", "wire", "paths.lu"), tree)
        got = run("wolf", tree, "paths.lu")
    wanted = get(ROOT, "tests/wire/paths.expected")
    need(got == wanted, f"wanted\n{wanted}\ngot\n{got}")


def with_pieces(tree, bundle, text):
    """Another project's tree with one group beside link, written by hzgen, its code as the modules `server` and the bundle's name."""
    shutil.rmtree(os.path.join(tree, "hzgen"))
    for f in ("link.hzn", "protocol.lock"):
        put(tree, "protocol/" + f, get(ROOT, "protocol/" + f))
    for f, held in (("groups", "link\npieces\n"), ("bundles", bundle + " link pieces\n"), ("paths", ""), ("samples", "")):
        put(tree, "protocol/" + f, held)
    put(tree, "protocol/pieces.hzn", text)
    got = hzgen(tree, "write", "--parts", os.path.join(ROOT, "hzgen", "parts"))
    need(got == (0, "", ""), f"it is not written: {got}")
    for side, name in (("server", "server"), ("client", bundle)):
        os.makedirs(os.path.join(tree, name))
        for f in os.listdir(os.path.join(tree, "gen", side)):
            shutil.copy(os.path.join(tree, "gen", side, f), os.path.join(tree, name, f))


@row("wire.lane")
def _():
    """Messages on a stream of their own beside a link, by bytes worked out by hand; and the generated tests of a description that has
    some. What the rest of the repository generates knows nothing of them."""
    with Tree(empty=True) as tree:
        with_pieces(tree, "window", get(ROOT, "tests/wire/pieces.hzn"))
        said = [run("wolf", tree, f"{name}/{name}{kind}_test.lu").strip() for name in ("server", "window") for kind in ("", "_bad", "_sent")]
        need(all(re.fullmatch(r"[1-9]\d* cases", s) for s in said), str(said))
        shutil.copy(os.path.join(ROOT, "tests", "wire", "lane.lu"), tree)
        got = run("wolf", tree, "lane.lu")
    wanted = get(ROOT, "tests/wire/lane.expected")
    need(got == wanted, f"wanted\n{wanted}\ngot\n{got}")
    with_lanes = [f for side, name, _ in sides() for f in [f"gen/{side}/{name}.lu"] if "Lane" in get(ROOT, f)]
    need(not with_lanes, f"lanes where nobody asked for them: {with_lanes}")


@row("wire.lane.builds")
def _():
    """Two builds of a group at version 0 whose descriptions differ in the word `lane` alone. The group is refused, and only the group: the
    link is ready all the same, so a program must look for the root it asked for."""
    text = get(ROOT, "tests/wire/pieces.hzn")
    need(text.count(") lane ") == 2, "two messages on a lane")
    with Tree(empty=True) as tree, Tree(empty=True) as other:
        with_pieces(tree, "window", text)
        with_pieces(other, "plain", text.replace(") lane ", ") "))
        shutil.copytree(os.path.join(other, "plain"), os.path.join(tree, "plain"))
        shutil.copy(os.path.join(ROOT, "tests", "wire", "builds.lu"), tree)
        got = run("wolf", tree, "builds.lu")
    wanted = "server: greeted\nclient: pieces refused, another build: true\nclient: link.ready\nroots 0 and 0\nmade 0, waiting 0\nserver: waits for 2\n"
    need(got == wanted, f"wanted\n{wanted}\ngot\n{got}")


@row("wire.strip")
def _():
    """A window that draws its own strip and names its controls there, and the desktop's look."""
    with Wired() as tree:
        shutil.copy(os.path.join(ROOT, "tests", "wire", "strip.lu"), tree)
        got = run("wolf", tree, "strip.lu")
    wanted = get(ROOT, "tests/wire/strip.expected")
    need(got == wanted, f"wanted\n{wanted}\ngot\n{got}")


@row("wire.drag")
def _():
    """Something dragged from one program to another: packed, over a surface, dropped and read; and what may not be dragged."""
    with Wired() as tree:
        shutil.copy(os.path.join(ROOT, "tests", "wire", "drag.lu"), tree)
        got = run("wolf", tree, "drag.lu")
    wanted = get(ROOT, "tests/wire/drag.expected")
    need(got == wanted, f"wanted\n{wanted}\ngot\n{got}")


@row("grant.sequence")
def _():
    """What the starter says first is not of the program's conversation: the message after `admit` is number 1 again."""
    with Wired() as tree:
        shutil.copy(os.path.join(ROOT, "tests", "wire", "admit.lu"), tree)
        got = run("wolf", tree, "admit.lu")
    wanted = get(ROOT, "tests/wire/admit.expected")
    need(got == wanted, f"wanted\n{wanted}\ngot\n{got}")


@row("link.serves")
def _():
    with Wired() as tree:
        run("wolf", tree, "server/server_serves_test.lu")


def groups():
    return [get(ROOT, f"protocol/{g}.hzn") for g in get(ROOT, "protocol/groups").split()]


@row("gen.bad.count")
def _():
    wanted = counter().count(groups())
    text = get(ROOT, "gen/fixtures/bad")
    said = {m[1]: int(m[2]) for m in re.finditer(r"^# (\w+) (\d+)$", text, flags=re.M)}
    there = {}
    for m in re.finditer(r"^bad \S+ (\w+)", text, flags=re.M):
        there[m[1]] = there.get(m[1], 0) + 1
    need(there == wanted, "cases " + str({k: (there.get(k), wanted.get(k)) for k in {*there, *wanted} if there.get(k) != wanted.get(k)}))
    need(said == wanted, f"the file says {said}")
    return f"{sum(wanted.values())} cases in {len(wanted)} classes"


@row("wire.bad")
def _():
    # Who reads each message: a request the server, an event every client whose bundle holds its group.
    home = {}
    for group, decls in map(counter().read, groups()):
        for name, d in decls.items():
            if d[0] == "interface":
                home |= {f"{name}.{own}": (group, what) for what, own, *_ in d[3]}
    cases = [home[m] for m in re.findall(r"^bad (\S+) ", get(ROOT, "gen/fixtures/bad"), flags=re.M)]
    out = []
    with Wired() as tree:
        for side, name, held in sides():
            wanted = sum(group in held and what == ("request" if side == "server" else "event") for group, what in cases)
            said = run("wolf", tree, f"{name}/{name}_bad_test.lu")
            need(said == f"{wanted} cases\n", f"{name}: {wanted} cases wanted: {said[:3000]}")
            out.append(f"{name} {wanted}")
    return f"cases read: {', '.join(out)}"


@row("wire.order")
def _():
    with Wired() as tree:
        run("wolf", tree, "server/server_order_test.lu")


@row("id.crossed")
def _():
    with Wired() as tree:
        run("wolf", tree, "server/server_crossed_test.lu")
        run("wolf", tree, "app/app_crossed_test.lu")
        run("lupin", tree, "app/app_crossed_test.lu")


@row("wire.unwritten")
def _():
    """The server remembers the first event that it could not write and why, and none that merely had nowhere to go."""
    with Wired() as tree:
        run("wolf", tree, "server/server_unwritten_test.lu")


@row("client.unwritten")
def _():
    """A client remembers the first request that it could not write, and why, compiled and interpreted."""
    with Wired() as tree:
        run("wolf", tree, "app/app_unwritten_test.lu")
        run("lupin", tree, "app/app_unwritten_test.lu")


def areas(which):
    """What tests/wire/areas.lu prints, built once beside the server's own modules, some of which are links to the generated files."""
    if not areas.program:
        tree = tempfile.mkdtemp(prefix="areas-")
        atexit.register(shutil.rmtree, tree)
        shutil.copytree(os.path.join(ROOT, "server"), os.path.join(tree, "server"))
        shutil.copy(os.path.join(ROOT, "tests", "wire", "areas.lu"), os.path.join(tree, "server"))
        out = os.path.join(tree, "areas")
        done = subprocess.run([WOLF, "build", "--deny-warnings", os.path.join(tree, "server", "areas.lu"), "-o", out],
                              env=dict(os.environ, WOLF_STD=os.path.join(ROOT, ".wolf-bin", "std")), capture_output=True, timeout=300)
        need(done.returncode == 0, f"areas.lu does not build:\n{(done.stdout + done.stderr).decode()[:3000]}")
        areas.program = out
    done = subprocess.run([areas.program, which], capture_output=True, text=True, timeout=120)
    need(done.returncode == 0, f"exit {done.returncode}: {done.stdout + done.stderr}")
    return done.stdout


areas.program = None


@row("real.damage")
def _():
    """Damage of more than one request's 64 rectangles adds up, and the server draws all of it, however many there are."""
    got = areas("damage")
    need(got == "65 dots, drawn 65\n3000 dots, drawn 3000\none dot, drawn 1\n", got)


@row("real.input")
def _():
    """Where the pointer can hit: requests before one commit add up exactly, the next commit starts anew, and everywhere is everywhere."""
    got = areas("input")
    need(got == "before the commit everywhere still counts: true\ntwo requests: 100 of 100, and 0 gaps\n"
                "the next commit starts anew: 1 of 100, and 0 gaps\neverywhere and a piece: 100 of 100, and 100 gaps\n"
                "nowhere: 0 of 100, and 0 gaps\n", got)


@row("real.opaque")
def _():
    got = areas("opaque")
    need(got == "two requests: true, true, beside false\nthe next commit starts anew: false, true, beside false\n"
                "a hundred: some true, more than was said false\n", got)


@row("real.budget")
def _():
    """A client may have 65,536 rectangles of input, those not yet committed and those in force together, on all its surfaces."""
    got = areas("budget")
    need(got == "all of it: 0\nnone more: 0\na fault\none more while all are in force: 9\n"
                "all but one: 0\nthe last: 0\na fault\none more before the commit: 9\n"
                "half beside the half in force: 0\nand again: 0\nall once nothing is in force: 0\nall once everywhere is: 0\na fault\nand one more: 9\n"
                "a fault\none more than half beside the half in force: 9\n"
                "half on one surface: 0\nhalf on another: 0\nhalf again when that one is ended: 0\na fault\none more on a third: 9\n", got)


@row("real.beside")
def _():
    """Those rectangles, 32 bytes each, take from what a client's pools may have, and nothing else about areas does."""
    got = areas("beside")
    need(got == "255 MiB beside all rectangles: 0\nbeside all in force: 0\n253 MiB: 1\n"
                "255 MiB once none is in force: 1\nall rectangles beside it: 0\n255 MiB beside 70400 of damage and of opaque: 1\n", got)


@row("wire.renew")
def _():
    """A used connection made new is in every part what a new one is, and holds none of the last client's grants."""
    with Wired() as tree:
        test = get(ROOT, "tests/wire/server_renew_test.lu")
        source = get(ROOT, "gen/server/server.lu")
        for struct, at in (("Server", r"s\."), ("Writer", r"s\.out\.")):
            body = re.search(r"^(?:pub )?struct " + struct + r" \{\n(.*?)^\}", source, flags=re.M | re.S)[1]
            for field in re.findall(r"^    (\w+): ", body, flags=re.M):
                need(field == "out" or re.search(r"\{" + at + field + r"\b", test), f"{struct}.{field} is not looked at")
        run("wolf", tree, "server/server_renew_test.lu")


@row("wire.renew.memory")
def _():
    """A connection made new for 500,000 clients, one after another, grows by nothing for any of them. The first four rounds show
    what one needs; the other 16 are held against each other, half against half, 200,000 clients apart. 16 bytes that stay for each
    would be 3 MiB."""
    seen = []
    with Wired() as tree:
        shutil.copy(os.path.join(ROOT, "tests", "wire", "clients.lu"), tree)
        made = compiled(tree, "clients.lu")
        p = subprocess.Popen([made], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True)
        try:
            for round in range(20):
                said = p.stdout.readline()
                need(said == f"round {round}\n", f"round {round}: {said!r}")
                # The last reading may come when the program has ended.
                if round < 19:
                    seen.append(memory.size(p.pid))
            need(p.wait(timeout=60) == 0, "it ends")
        finally:
            p.kill()
            p.wait()
    more = memory.grown(seen[3:])
    said = f"{more:.0f} KiB more after 200,000 clients; readings from {min(seen)} to {max(seen)}"
    need(more < 1024, said)
    return said


@row("wire.replace")
def _():
    with Wired() as tree:
        run("wolf", tree, "server/server_replace_test.lu")


@row("wire.trap")
def _():
    turns = 500000 if "--release" in sys.argv else 50000
    out = []
    with Wired() as tree:
        for _, name, _ in sides():
            path = os.path.join(tree, name, f"{name}_bad_test")
            flags = ["--release"] if "--release" in sys.argv else []
            done = subprocess.run([WOLF, "build", "--deny-warnings", *flags, path + ".lu", "-o", path],
                                  env=dict(os.environ, WOLF_STD=os.path.join(ROOT, ".wolf-bin", "std")), capture_output=True, timeout=300)
            need(done.returncode == 0, done.stderr.decode()[:2000])
            ran = subprocess.run([path, "trap", str(turns)], capture_output=True, text=True, timeout=300)
            m = re.fullmatch(r"random (\d+) taken (\d+) refused (\d+) waiting\ndamaged (\d+) taken (\d+) refused (\d+) waiting\n", ran.stdout)
            need(ran.returncode == 0 and m, f"{name}: exit {ran.returncode}: {(ran.stdout + ran.stderr)[:600]}")
            n = [int(x) for x in m.groups()]
            need(sum(n[:3]) == sum(n[3:]) == turns, f"{name}: {n} for {turns} turns")
            need(min(n[0], n[1], n[3], n[4]) > turns // 100, f"{name}: some outcome hardly happens: {n}")
            out.append(f"{name} {n}")
    return ", ".join(out)


@row("gen.interp")
def _():
    with Wired() as tree:
        run("lupin", tree, "app/app_pins_test.lu")
        said = run("lupin", tree, "app/app_test.lu")
        need(said == run("wolf", tree, "app/app_test.lu"), f"the interpreter says {said[:2000]}")


class Served(Wired):
    """A program of tests/wire/conn.lu and a server in Python, which knows only the documented bytes."""

    def __init__(self):
        super().__init__()
        shutil.copy(os.path.join(ROOT, "client", "conn.lu"), os.path.join(self.path, "app"))
        shutil.copy(os.path.join(ROOT, "tests", "wire", "conn.lu"), self.path)
        built = subprocess.run([WOLF, "build", "--deny-warnings", os.path.join(self.path, "conn.lu"), "-o", os.path.join(self.path, "conn")],
                               env=dict(os.environ, WOLF_STD=os.path.join(ROOT, ".wolf-bin", "std")), capture_output=True, timeout=300)
        need(built.returncode == 0, f"conn.lu does not build:\n{(built.stdout + built.stderr).decode()[:3000]}")
        # The path of a unix socket is short on macOS.
        self.dir = tempfile.mkdtemp(prefix="hz", dir="/tmp")
        self.at = os.path.join(self.dir, "s")
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(self.at)
        self.server.listen(1)
        self.server.settimeout(20)
        self.sequence = 0
        self.peer = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.server.close()
        shutil.rmtree(self.dir)
        shutil.rmtree(self.path)

    def start(self, which, *more, handed=False, **env):
        """Handed, the program is started with a connection, and nobody listens where it would dial."""
        self.sequence, keep = 0, ()
        if handed:
            self.peer, theirs = socket.socketpair(socket.AF_UNIX)
            keep = (theirs.fileno(),)
            more = [m.replace("FD", str(keep[0])) for m in more]
            env = {"HORIZON_SOCKET": self.at + "x", "HORIZON_FD": str(keep[0]), **env}
        program = subprocess.Popen([which if "/" in which else os.path.join(self.path, "conn"), *([] if "/" in which else [which]), *more],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, pass_fds=keep,
                                   env={"HORIZON_SOCKET": self.at, **env}, text=True)
        if handed:
            theirs.close()
        return program

    def message(self, number, body, to=1):
        self.sequence += 1
        body += b"\0" * (-len(body) % 8)
        return struct.pack("<IIHBBI", 16 + len(body), to, number, 0, 0, self.sequence) + body

    def greet(self):
        """Takes the client's hello and gives it core."""
        peer, self.peer = self.peer or self.server.accept()[0], None
        peer.settimeout(20)
        first = peer.recv(4, socket.MSG_WAITALL)
        need(len(first) == 4, "it says no hello")
        size = struct.unpack("<I", first)[0]
        peer.recv(size - 4, socket.MSG_WAITALL)
        return peer, (self.message(1, struct.pack("<I4sII", 4, b"core", 0, 0x80000000))
                      + self.message(3, struct.pack("<IIQII", 4096, 16, 1 << 28, 256, 1 << 20)))


def finish(program, given=""):
    try:
        out, _ = program.communicate(given, timeout=20)
    except subprocess.TimeoutExpired:
        program.kill()
        raise Wrong(f"it hangs; so far it said {program.communicate()[0]!r}")
    return program.returncode, out


@row("gen.interp.cost")
def _():
    with Wired() as tree:
        times = int(run("lupin", tree, "app/app_cost_test.lu"))
        need(times < 3, f"the same work takes {times} times as long when 19,200 bytes wait")
    return f"{times} times"


@row("conn.open")
def _():
    with Served() as s:
        program = s.start("plain")
        peer, welcome = s.greet()
        # ready and what follows arrive in one piece: nothing may be lost.
        peer.sendall(welcome + s.message(4, struct.pack("<Q", 9)) + s.message(4, struct.pack("<Q", 10)))
        peer.close()
        got = finish(program)
        need(got == (0, "core 2147483648 nothing 0\nlink.synced\nlink.synced\nclosed\n"), str(got))


@row("conn.last_words")
def _():
    with Served() as s:
        program = s.start("plain")
        peer, welcome = s.greet()
        said = b"a rule was broken"
        peer.sendall(welcome + s.message(6, struct.pack("<IIII", 7, 5, 100, len(said)) + said))
        peer.close()
        got = finish(program)
        need(got == (0, "core 2147483648 nothing 0\nfault 100: a rule was broken\nclosed\n"), str(got))


@row("conn.none")
def _():
    with Served() as s:
        for env, said in [({"HORIZON_SOCKET": s.at + "x"}, "no_server"), ({"HORIZON_SOCKET": "", "HORIZON_FD": "3"}, "inherited")]:
            got = finish(s.start("plain", **env))
            need(got == (0, f"no connection: {said}\n"), f"{env}: {got}")
        program = s.start("plain")
        peer, _ = s.server.accept()
        peer.close()
        got = finish(program)
        need(got == (0, "no connection: closed\n"), f"a server that closes at once: {got}")
        s.sequence = 0
        program = s.start("plain")
        peer, _ = s.greet()
        s.sequence = 0
        peer.sendall(s.message(7, struct.pack("<I", 1)))
        got = finish(program)
        need(got == (0, "no connection: turned_away\n"), f"goodbye: {got}")
        peer.close()


@row("conn.unsaid")
def _():
    """A first word that cannot be written is told at once. The server would never answer what it never got."""
    with Served() as s:
        got = finish(s.start("mute"))
        need(got == (0, "no connection: broken\n"), str(got))


@row("conn.handed")
def _():
    """A program started with a connection takes it over: nobody else finds it afterwards, and the server's end is not the program's."""
    with Served() as s:
        program = s.start("handed", "FD", handed=True)
        peer, welcome = s.greet()
        peer.sendall(welcome + s.message(4, struct.pack("<Q", 9)))
        said = [program.stdout.readline() for _ in range(3)]
        need(said == ["core 2147483648, named no more\n", "shut below\n", "link.synced\n"], f"{said}, exit {program.poll()}")
        peer.close()
        got = finish(program)
        need(got == (0, "closed, writes false, broken pipes ignored false\n"), str(got))


@row("conn.not_handed")
def _():
    """A number that is no connection is an error. The program must not dial instead: it would lose its grants and not know why."""
    with Served() as s, tempfile.TemporaryFile() as file:
        ends = os.pipe()
        ours, theirs = socket.socketpair(socket.AF_UNIX)
        # That one is a connection, but no starter writes its number so.
        n = theirs.fileno()
        try:
            for given in ("0", "1", "2", "-1", "", f" {n}", f"+{n}", f"0{n}", "x", "99999999999", "77", str(ends[0]), str(file.fileno())):
                program = subprocess.Popen([os.path.join(s.path, "conn"), "plain"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                           pass_fds=(ends[0], file.fileno(), n), env={"HORIZON_SOCKET": s.at + "x", "HORIZON_FD": given}, text=True)
                got = finish(program, None)
                # An empty name is none, so that one dials.
                need(got == (0, f"no connection: {'inherited' if given else 'no_server'}\n"), f"{given!r}: {got}")
        finally:
            for end in ends:
                os.close(end)
            ours.close()
            theirs.close()


@row("conn.handing")
def _():
    """The starter's side in wolf: a connection that it dialled goes to the program that it starts, and to nobody else."""
    with Served() as s:
        program = s.start(built(s.path, "hand"), os.path.join(s.path, "conn"), "plain")
        peer, welcome = s.greet()
        peer.sendall(welcome + s.message(4, struct.pack("<Q", 9)))
        # Both lines before the end: `finish` does not see what was read ahead with the first.
        said = [program.stdout.readline() for _ in range(2)]
        need(said == ["core 2147483648 nothing 0\n", "link.synced\n"], f"{said}, exit {program.poll()}")
        peer.close()
        got = finish(program)
        need(got == (0, "closed\nended 0\n"), str(got))


@row("conn.two_waits")
def _():
    for handed in (False, True):
        two_waits(handed)


def two_waits(handed):
    with Served() as s:
        program = s.start("both", handed=handed)
        peer, welcome = s.greet()
        peer.sendall(welcome)
        need(program.stdout.readline() == "ready\n", "ready")
        for _ in range(3):
            program.stdin.write("typed")
            program.stdin.flush()
            need(program.stdout.readline() == "input: typed\n", "input while the display is quiet")
            peer.sendall(s.message(4, struct.pack("<Q", 1)))
            need(program.stdout.readline() == "display: link.synced\n", "an event while the input is quiet")
        peer.close()
        need(finish(program) == (0, ""), "it ends when the server closes")


@row("conn.never_waits")
def _():
    for handed in (False, True):
        never_waits(handed)


def never_waits(handed):
    with Served() as s:
        program = s.start("quiet", handed=handed)
        peer, welcome = s.greet()
        peer.sendall(welcome)
        watch = threading.Timer(20, program.kill)
        watch.start()
        said = [program.stdout.readline() for _ in range(4)]
        watch.cancel()
        need(said == ["read nothing, open true\n", "still to write true\n", "no more goes true\n", "go on\n"], str(said))
        total = 0
        while piece := peer.recv(65536):
            total += len(piece)
        got = finish(program)
        # Two creations of 24 bytes, and 2,000 titles of 16 + 4 + 1000 bytes and padding.
        need(got == (0, "all written\n") and total == 2 * 24 + 2000 * 1024, f"{got}, {total} bytes")


@row("conn.poll")
def _():
    """std.poll waits for the display, a pseudo-terminal and the end of a program at once, and sleeps while nothing comes."""
    for handed in (False, True):
        polls(handed)


def polls(handed):
    with Served() as s:
        program = s.start(built(s.path, "waits"), handed=handed)
        watch = threading.Timer(40, program.kill)
        watch.start()
        peer, welcome = s.greet()
        peer.sendall(welcome)
        need(program.stdout.readline() == "waiting\n", f"it waits; exit {program.poll()}")
        def used():
            return subprocess.run(["ps", "-o", "time=", "-p", str(program.pid)], capture_output=True, text=True).stdout.strip()
        time.sleep(0.5)
        before = used()
        time.sleep(2)
        need(used() == before != "", f"two idle seconds took processor time: {before} to {used()}")
        peer.sendall(s.message(4, struct.pack("<Q", 1)))
        said = program.stdout.readline()
        need(said == "the program said got hello: true, and ended with 3\n", said)
        need(program.stdout.readline() == "full: true\n", "more is written than the socket takes")
        total = 0
        while total < 2 * 24 + 2000 * 1024:
            piece = peer.recv(65536)
            need(piece, f"it closed after {total} bytes")
            total += len(piece)
        need(program.stdout.readline() == "all written\n", "all is written")
        peer.close()
        got = finish(program)
        watch.cancel()
        need(got == (0, "closed\n"), str(got))


@row("conn.idle")
def _():
    with Served() as s:
        program = s.start("plain")
        peer, welcome = s.greet()
        peer.sendall(welcome)
        need(program.stdout.readline().startswith("core"), "it opens")
        def used():
            done = subprocess.run(["ps", "-o", "time=", "-p", str(program.pid)], capture_output=True, text=True)
            return done.stdout.strip()
        time.sleep(0.5)
        before = used()
        time.sleep(3)
        need(used() == before != "", f"three idle seconds took processor time: {before} to {used()}")
        peer.close()
        need(finish(program)[0] == 0, "it ends")


def built(tree, entry, *flags):
    """Compiles a program of tests/wire in a Wired tree that holds the client's own files too."""
    for f in os.listdir(os.path.join(ROOT, "client")):
        shutil.copy(os.path.join(ROOT, "client", f), os.path.join(tree, "app"))
    shutil.copy(os.path.join(ROOT, "tests", "wire", entry + ".lu"), tree)
    out = os.path.join(tree, entry)
    done = subprocess.run([WOLF, "build", "--deny-warnings", *flags, out + ".lu", "-o", out],
                          env=dict(os.environ, WOLF_STD=os.path.join(ROOT, ".wolf-bin", "std")), capture_output=True, timeout=300)
    need(done.returncode == 0, f"{entry}.lu does not build:\n{(done.stdout + done.stderr).decode()[:3000]}")
    return out


@row("memory.write")
def _():
    with Wired() as tree:
        program = built(tree, "memory")
        pool = os.path.join(tree, "pool")
        with open(pool, "wb") as f:
            f.write(b"\xEE" * 4096)
        done = subprocess.run([program, "small", pool], capture_output=True, text=True, timeout=20)
        need(done.stdout == "inner: ok\nrow: ok\nnothing: ok\ntoo wide: outside\ntoo low: outside\nnegative: outside\n"
             "past the pool: outside\ntoo few pixels: outside\n", done.stdout + done.stderr)
        want = bytearray(b"\xEE" * 4096)
        for y, xs in ((1, range(1, 4)), (2, range(1, 4)), (3, range(5))):
            for x in xs:
                n = y * 5 + x
                at = 64 + y * 32 + x * 4
                want[at:at + 4] = bytes([n, n, n, 255])
        with open(pool, "rb") as f:
            got = f.read()
        need(len(got) == 4096, f"the pool is {len(got)} bytes long now")
        wrong = [i for i in range(4096) if got[i] != want[i]]
        need(not wrong, f"{len(wrong)} bytes are wrong, the first at {wrong[:1]}")
        with open(pool, "wb") as f:
            f.write(b"\xEE" * 409600)
        done = subprocess.run([program, "joined", pool], capture_output=True, text=True, timeout=20)
        need(done.stdout == "joined: ok\n", done.stdout + done.stderr)
        want = b"\xEE" * 2048 + b"".join(struct.pack("<I", 0xFF000000 + i) for i in range(512, 512 * 199)) + b"\xEE" * 2048
        with open(pool, "rb") as f:
            need(f.read() == want, "rows that touch each other are written wrong")


@row("memory.place")
def _():
    with Wired() as tree:
        program = built(tree, "memory")
        done = subprocess.run([program, "places"], capture_output=True, text=True, timeout=20)
        need(done.stdout == f"whole: 64\ninner: {64 + 2 * 32 + 1 * 4}\ntoo wide: outside\ntoo low: outside\nnegative: outside\n"
             "past the pool: outside\nrows too short: outside\n", done.stdout + done.stderr)


@row("memory.open")
def _():
    with Wired() as tree:
        program = built(tree, "memory")
        gone, short, link = (os.path.join(tree, n) for n in ("gone", "short", "link"))
        with open(short, "wb") as f:
            f.write(b"x" * 100)
        os.symlink(short, link)
        for path, said in ((gone, "cannot_open"), (short, "wrong_size"), (link, "cannot_open"), (tree, "cannot_open")):
            done = subprocess.run([program, "small", path], capture_output=True, text=True, timeout=20)
            need(done.stdout == f"open: {said}\n", f"{os.path.basename(path)}: {done.stdout + done.stderr}")
        need(not os.path.exists(gone), "a file that was gone was made again")
        need(os.path.getsize(short) == 100, "a file of the wrong size was changed")


class Desktop:
    """The real server without a screen, as a process of its own, and tests/wire/window.lu with the client's own files."""

    programs = {}

    def __init__(self, scenario=None, program="window"):
        if program not in Desktop.programs:
            tree = Wired()
            atexit.register(shutil.rmtree, tree.path)
            Desktop.programs[program] = built(tree.path, program, *(["--release"] if "--release" in sys.argv else []))
        self.program = Desktop.programs[program]
        server = os.path.join(os.path.dirname(HZGEN), "horizon-headless")
        need(os.path.exists(server), "there is no horizon-headless: run tools/server-build")
        self.dir = tempfile.mkdtemp(prefix="hz", dir="/tmp")
        self.at = os.path.join(self.dir, "display-1")
        hands = []
        if scenario:
            put(self.dir, "hands", scenario)
            hands = ["--scenario", os.path.join(self.dir, "hands")]
        self.log = open(os.path.join(self.dir, "log"), "w+")
        self.server = subprocess.Popen([server, *hands, self.dir], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=self.log, env={"PATH": "/usr/bin:/bin"})
        self.running = [self.server]

    def __enter__(self):
        end = time.monotonic() + 20
        while not os.path.exists(self.at):
            need(self.server.poll() is None and time.monotonic() < end, "the server does not listen")
            time.sleep(0.02)
        return self

    def __exit__(self, *_):
        for p in self.running:
            if p.poll() is None:
                p.kill()
            p.wait()
        self.log.close()
        shutil.rmtree(self.dir)

    def start(self, *args):
        p = subprocess.Popen([self.program, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             env={"HORIZON_SOCKET": self.at}, text=True)
        self.running.append(p)
        return p

    def played(self):
        """The scenario is over, and every step of it was done."""
        status = self.server.wait(timeout=60)
        self.log.seek(0)
        said = self.log.read()
        need(status == 0, f"the scenario: {said}")

    def whole(self, *args):
        """Runs the program to its end. The server must still be there afterwards, and hold no memory for it."""
        got = finish(self.start(*args))
        need(self.server.poll() is None, f"the server ended: {got}")
        end = time.monotonic() + 5
        while self.pools() and time.monotonic() < end:
            time.sleep(0.02)
        need(not self.pools(), f"pools are left behind: {self.pools()}")
        return got

    def pools(self):
        return os.listdir(os.path.join(self.dir, "mem"))


@row("real.window")
def _():
    """From the first word to the last: connect, window, pool, pictures, frames, release, end."""
    with Desktop() as d:
        got = d.whole("life")
        need(got == (0, "connected\nsized\nmemory\nfirst frame\nsecond frame\nfirst picture released\n100 frames more\nended\n"), str(got))


@row("real.hold")
def _():
    """A window that nothing happens to: its pool has no name any more, and its program sleeps."""
    with Desktop() as d:
        p = d.start("hold")
        need([p.stdout.readline() for _ in range(4)] == ["connected\n", "sized\n", "memory\n", "first frame\n"], "it shows its window")
        need(p.stdout.readline() == "holding\n", "it holds")
        need(not d.pools(), f"the pool still has a name: {d.pools()}")
        def used():
            return subprocess.run(["ps", "-o", "time=", "-p", str(p.pid)], capture_output=True, text=True).stdout.strip()
        time.sleep(0.5)
        before = used()
        time.sleep(3)
        need(used() == before != "", f"three idle seconds took processor time: {before} to {used()}")
        need(finish(p) == (0, "ended\n"), "it ends")


@row("real.sync")
def _():
    """The answer to sync does not wait for the zeros of a large pool, and neither does the window."""
    with Desktop() as d:
        got = d.whole("large")
        need(got == (0, "connected\nsized\nmemory\nfirst frame\nsynced before the large pool\nthe large pool is all zeros\nended\n"), str(got))


@row("real.pools")
def _():
    with Desktop() as d:
        got = d.whole("pools")
        need(got == (0, "connected\n16 pools given\n1 refused\nstill connected\nended\n"), str(got))


@row("real.many")
def _():
    """65,536 separate pieces of input before one commit cost the server little memory and time, as they come and when they count."""
    most, line = 96, 0.5
    with Desktop() as d:
        p = d.start("many")
        # A server that needs too much is stopped, before it takes the machine's memory.
        seen, over = [0], threading.Event()
        def watch():
            while d.server.returncode is None and p.poll() is None and not over.is_set():
                said = subprocess.run(["ps", "-o", "rss=", "-p", str(d.server.pid)], capture_output=True, text=True).stdout.strip()
                seen[0] = max(seen[0], int(said or 0) // 1024)
                if seen[0] > most:
                    over.set()
                    d.server.kill()
                time.sleep(0.01)
        watcher = threading.Thread(target=watch)
        watcher.start()
        # It must not wait for ever either: a slow server is stopped too.
        slow = threading.Timer(60, d.server.kill)
        slow.start()
        at = {}
        for said in p.stdout:
            at[said.strip()] = time.monotonic()
        slow.cancel()
        watcher.join()
        need(not over.is_set(), f"the server holds {seen[0]} MiB, more than {most}, after: {', '.join(at)}")
        need(list(at) == ["connected", "sized", "memory", "first frame", "all pieces sent", "in force", "ended"], f"it says: {', '.join(at)}")
        come, count = at["all pieces sent"] - at["first frame"], at["in force"] - at["all pieces sent"]
        need(max(come, count) < line, f"{come:.2f} s as they come, {count:.2f} s to the next frame, more than {line}")
        # Between two looks more may have been held: the system knows the most there ever was.
        d.server.kill()
        _, status, used = os.wait4(d.server.pid, 0)
        d.server.returncode = -9
        peak = used.ru_maxrss // (1048576 if sys.platform == "darwin" else 1024)
        need(peak <= most, f"the server held {peak} MiB once, more than {most}")
        return f"{peak} MiB, {come:.2f} s as they come, {count:.2f} s to the next frame"


@row("real.rounds")
def _():
    """What a client's memory grows by in 100,000 questions and answers, plain and with each turn in a region, and in sending 20 MiB.
    It does twice as much, in twenty parts, and its size is read after each."""
    grown = {}
    for kind, most in (("plain", 20), ("wrapped", 2), ("heap", 8)):
        with Desktop() as d:
            p = d.start("rounds", kind)
            seen = []
            for part in range(20):
                while (line := p.stdout.readline()) != "part\n":
                    need(line, f"{kind}: the program ended before part {part}")
                seen.append(memory.size(p.pid))
                p.stdin.write(".")
                p.stdin.flush()
            need(finish(p)[0] == 0, f"{kind}: it ends")
            grown[kind] = memory.grown(seen) / 1024, most
    said = ", ".join(f"{kind} {n:.1f} MiB" for kind, (n, _) in grown.items())
    need(all(n <= most for n, most in grown.values()), f"{said}; at most " + ", ".join(str(most) for _, most in grown.values()))
    return said


@row("real.fault")
def _():
    """A broken rule ends this program and no other."""
    with Desktop() as d:
        other = d.start("hold")
        while (line := other.stdout.readline()) != "holding\n":
            need(line, "the other program ended")
        got = finish(d.start("fault"))
        need(got[0] == 0 and re.fullmatch(r"connected\nsized\nfault 7 on the surface: \S.*\nclosed\n", got[1]), str(got))
        need(other.poll() is None and finish(other) == (0, "ended\n"), "the other program goes on")


@row("real.popup")
def _():
    """A popup beside a point in the window: `placed` comes before the size that belongs to it, and one too wide is cut to the screen."""
    with Desktop() as d:
        got = d.whole("popup")
        need(got == (0, "connected\nsized\nmemory\nfirst frame\nplaced at 20 20, side 0\nconfigured 40 by 30, exact true, after 1 placed\n"
                        "cut to 1280 by 30\nended\n"), str(got))


# What tests/wire/copier.lu copies, so many times.
PATTERN = 'plain text, h\u00f6llow w\u00f6lf, \u20ac and \U0001f43a; line\n\ttab "quote" \\ end.ab'
SPELLED = PATTERN.replace("\\", "\\\\").replace("\n", "\\n").replace("\t", "\\t")
SIZE = len(PATTERN.encode())
PIECE = 65512


def says(p, pattern):
    line = p.stdout.readline()
    m = re.fullmatch(pattern + r"\n", line)
    need(m, f"not {pattern}: {line!r}")
    return m


@row("clip.round")
def _():
    """One program copies and another pastes the same: nothing, one letter, one whole message, one letter more, and characters
    of several bytes at the seams."""
    for times, extra in ((0, 0), (0, 1), (0, 65512), (0, 65513), (5000, 3)):
        hands = "limit 20000\nwait windows 1\nwait title ready\nkey c\nwait title kept\nwait windows 2\nwait title ready\nkey v\nwait title pasted\n"
        with Desktop(hands, "copier") as d:
            whole = times * SIZE + extra
            says(d.start("copy", str(times), str(extra), "kept"), rf"kept {whole} in \d+ ms")
            says(d.start("paste", str(times), str(extra), "fast"), rf"{whole} bytes, the same, in \d+ ms" if whole else "ended 0")
            d.played()


@row("clip.outlives")
def _():
    """A program that ends right after its last piece leaves its text. One that is killed half way leaves the old one."""
    with Desktop("limit 20000\ncopy old\nwait windows 1\nwait title ready\nkey c\nwait windows 0\nwait clipboard " + SPELLED * 3 + "\n", "copier") as d:
        need(finish(d.start("copy", "3", "0", "leave")) == (0, ""), "it copies and ends")
        d.played()
    with Desktop("limit 20000\ncopy old\nwait windows 1\nwait title ready\nkey c\nwait windows 0\nwait clipboard old\n", "copier") as d:
        p = d.start("copy", "5000", "0", "half")
        says(p, "half")
        p.kill()
        d.played()


@row("clip.changed")
def _():
    """A new copy while one reads slowly: that one gets the old text whole, and another one the new text meanwhile."""
    hands = "limit 20000\nwait windows 1\nwait title ready\nkey c\nwait title kept\nwait windows 2\nwait title ready\nkey v\nwait title holding\n" \
            "copy a\nwait windows 3\nwait title ready\nkey v\nwait title pasted\nwait windows 2\n"
    with Desktop(hands, "copier") as d:
        first = d.start("copy", "4000", "0", "kept")
        says(first, r"kept \d+ in \d+ ms")
        slow = d.start("paste", "4000", "0", "slow")
        says(slow, r"holding 655\d\d")
        other = d.start("paste", "0", "1", "fast")
        says(other, r"1 bytes, the same, in \d+ ms")
        # It waits for a letter after each piece but the last.
        whole = 4000 * SIZE
        for left in range((whole - 1) // PIECE, 0, -1):
            slow.stdin.write(".")
            slow.stdin.flush()
            says(slow, r"holding \d+" if left > 1 else rf"{whole} bytes, the same, in \d+ ms")
        need(finish(slow) == (0, ""), "it ends")
        d.played()


@row("clip.too_large")
def _():
    """More than a program may have in memory is refused at once, while its pieces are on their way, and the program goes on."""
    with Desktop("limit 20000\ncopy old\nwait windows 1\nwait title ready\nkey c\nwait title refused\nwait clipboard old\n", "copier") as d:
        p = d.start("copy", str(300 * 1048576 // SIZE), "0", "kept")
        says(p, "refused 1 after a part")
        need(p.poll() is None, "it goes on")
        d.played()


@row("clip.large")
def _():
    """32 MiB between two programs, while a third draws: the same text, frames that go on, and the text once in the server's memory
    and not twice. That is 32 or 64 MiB, so the most is what lies halfway between, 48; the rest is what the server and the system
    keep for themselves. Each size is the middle one of eight."""
    times = 32 * 1048576 // SIZE + 1
    hands = "limit 60000\nwait windows 2\nwait title ready\nkey c\nwait title kept\nwait windows 3\nwait title ready\nkey v\nwait title pasted\nwait windows 0\n"
    with Desktop(hands, "copier") as d:
        draws = d.start("draw")
        says(draws, "drawing")
        sizes = lambda: [memory.size(d.server.pid) for _ in range(8)]
        before = sizes()
        one = d.start("copy", str(times), "0", "kept")
        kept = says(one, r"kept \d+ in (\d+) ms")
        held = memory.grown(before + sizes()) / 1024
        two = d.start("paste", str(times), "0", "fast")
        pasted = says(two, rf"{times * SIZE} bytes, the same, in (\d+) ms")
        read = memory.grown(before + sizes()) / 1024
        code, out = finish(draws)
        m = re.fullmatch(r"(\d+) frames, the longest (\d+) ms\n", out)
        need(code == 0 and m, f"the third: {out}")
        for p in (one, two):
            finish(p)
        d.played()
    said = f"copied in {kept[1]} ms, pasted in {pasted[1]} ms, {m[1]} frames, the longest {m[2]} ms, the server grew by {held:.1f} and {read:.1f} MiB"
    need(held <= 48 and read <= 48, said)
    need(int(m[2]) <= 100, said)
    return said


@row("clip.files")
def _():
    """Files cut in one program and moved by another: the same paths in the same order, though their names are no text. Then none are
    there, and the first program hears that they were moved, behind another window."""
    hands = "limit 20000\nwait windows 1\nwait title ready\nkey c\nwait title kept\nwait windows 2\nwait title ready\nkey v\nwait title taken\n" \
            "wait windows 1\nwait files\n"
    for count in (1, 20000):
        with Desktop(hands, "copier") as d:
            first = d.start("cut", str(count))
            says(first, r"kept \d+")
            says(d.start("take", str(count)), rf"{count} files, 0 wrong, cut true, ended -1")
            says(first, "gone 1")
            need(finish(first) == (0, ""), "the first ends")
            d.played()


@row("clip.again")
def _():
    """100 copies of 8 MiB, each by a program of its own: the room of an old text is used again. The first four show how much a text
    and the next one need. The other 96 are held against each other, half against half, 48 copies apart. A loss of 1 MiB a copy is
    48 MiB then, of which macOS has shown as little as 29, for it does not charge a program for all it holds. Without a loss it is
    up to 3 MiB, however far apart. The most lies between: 12, a quarter of the loss."""
    times, seen, copies = 8 * 1048576 // SIZE, [], 100
    hands = "limit 20000\n" + "wait windows 1\nwait title ready\nkey c\nwait title kept\nwait windows 0\n" * copies
    with Desktop(hands, "copier") as d:
        for _ in range(copies):
            p = d.start("copy", str(times), "0", "kept")
            says(p, r"kept \d+ in \d+ ms")
            seen.append(memory.size(d.server.pid))
            need(finish(p) == (0, ""), "it ends")
        d.played()
    more = memory.grown(seen[4:]) / 1024
    said = f"{more:.1f} MiB more after 48 copies; readings from {min(seen) / 1024:.1f} to {max(seen) / 1024:.1f}"
    need(more < 12, said)
    return said


@row("real.gone")
def _():
    """A killed program takes only its own with it, and a server that goes is noticed by a program that sleeps."""
    with Desktop() as d:
        one, two = d.start("hold"), d.start("hold")
        for p in (one, two):
            while (line := p.stdout.readline()) != "holding\n":
                need(line, "a program ended")
        one.kill()
        got = d.whole("life")
        need(got[0] == 0 and got[1].endswith("ended\n"), f"after the kill: {got}")
        d.server.kill()
        # Its standard input stays open: only the server's end can wake it.
        need(two.wait(timeout=20) == 0 and two.stdout.read() == "the server is gone\n", "it notices")


CASES = os.path.join(ROOT, "tests", "cases")
TABLES = ["halves", "spots", "panels", "sizes", "changes", "choices", "popups", "focus", "title", "edges", "switch", "double_click"]


def against(table, program, *more):
    done = subprocess.run([sys.executable, "-I", os.path.join(CASES, "check.py"), *more, os.path.join(CASES, table), "--", *program],
                          capture_output=True, text=True, timeout=300)
    return done.returncode, done.stdout + done.stderr


@row("cases.hand")
def _():
    """The answers worked out by hand are those of the reference, which was written from the rules."""
    said = []
    # Changes are judged by what they lead to, and popups by what can never be right, so there made-up cases try the reference too.
    # Elsewhere it would only agree with itself.
    made_up = {"changes": ["--random", "1000"], "popups": ["--random", "3000"]}
    for table in TABLES:
        status, text = against(table, [sys.executable, "-I", os.path.join(CASES, "reference.py"), table], *made_up.get(table, []))
        need(status == 0, f"{table}: {text}")
        said.append(f"{table} {text.split()[0]}")
    return ", ".join(said)


# One mistake each in the reference, and the table that must find it with the cases worked out by hand alone.
MISTAKES = [
    ("halves", 'width - 1: "right"', 'width - 2: "right"'),
    ("halves", 'side = {0: "left"', 'side = {1: "left"'),
    ("halves", 'if side is None or w < 2:', 'if side is None:'),
    ("halves", '"left": (x, w // 2)', '"left": (0, width // 2)'),
    ("halves", '"right": (x + w // 2, (w + 1) // 2)', '"right": (x + w // 2, w // 2)'),
    ("halves", 'divmod(free_w * dx, spans[args[0]][1])[0]', 'dx'),
    ("halves", 'dy if dy < under_strip else', 'dy if dy <= under_strip else'),
    ("halves", 'under_strip = scale(2) + scale(40)', 'under_strip = 42'),
    ("halves", 'divmod(free_h * dy, h)[0]', 'dy'),
    ("spots", 'keep > 0 and edge not in', 'keep > 9 and edge not in'),
    ("spots", "good = w > 0 and h > 0", "good = w > 0"),
    ("panels", "if p.keep:", "if False:"),
    ("panels", "(whole + 1) // 2", "whole // 2"),
    ("panels", "(whole + 1) // 2", "0"),
    ("panels", "return start + (room - size) // 2 + inset", "return start + int((room - size) / 2) + inset"),
    ("panels", "return start + (room - size) // 2 + inset", "return start + (room - size + 1) // 2 + inset"),
    ("panels", "max(1, room - 2 * inset)", "room - 2 * inset"),
    ("panels", "max(1, room - 2 * inset)", "max(1, room - inset)"),
    ("panels", "return end - size - inset", "return end - size + inset"),
    ("panels", "where[p.name] = place(p, room)  # what is left", "where[p.name] = place(p, whole)"),
    ("sizes", "newest = pending or place", "newest = place"),
    ("sizes", "configure = accepts or accepted", "configure = accepted"),
    ("sizes", "chosen or given", "given"),
    ("changes", "if gone(id) and not gone(was[id][0])", "if gone(id) and False"),
    ("changes", "after != before or", "False or"),
    ("changes", "size + more > 65536 or", "False or"),
    ("choices", "born[id] = revision", "pass"),
    ("choices", "or fresh", "or False"),
    ("choices", "or kind != old[1]", "or False"),
    ("choices", "or danger and not old[3]", "or False"),
    ("choices", "or danger and not old[3]", "or danger != old[3]"),
    ("choices", "since <= asked <= revision", "since <= asked"),
    ("choices", "since <= asked <= revision", "asked <= revision"),
    ("popups", "length <= space[wanted]", "length < space[wanted]"),
    ("popups", "length <= space[other]", "False"),
    ("popups", "space[other] > space[wanted]", "space[other] >= space[wanted]"),
    ("popups", "space[other] > space[wanted]", "False"),
    ("popups", "4 * space[side] < whole", "4 * space[side] <= whole"),
    ("popups", "4 * space[side] < whole", "4 * space[side] < whole - 4"),
    ("popups", "4 * space[side] < whole", "False"),
    ("popups", "if length <= space[wanted]:", "if length <= space[wanted] and 4 * space[wanted] >= whole:"),
    ("popups", "side, length = wanted, min(length, whole)", "length = min(length, whole)"),
    ("popups", "side, length = wanted, min(length, whole)", "side = wanted"),
    ("popups", "length = space[side]", "pass"),
    ("popups", "into(anchor + size + gap, low, high)", "anchor + size + gap"),
    ("popups", "into(anchor - gap, low, high)", "anchor - gap"),
    ("popups", "into(anchor - gap, low, high)", "into(anchor + gap, low, high)"),
    ("popups", "anchor + (size - breadth) // 2", "anchor + int((size - breadth) / 2)"),
    ("popups", "anchor + size - breadth", "anchor + size"),
    ("popups", "breadth = min(breadth, high - low)", "pass"),
    ("popups", "at = into(at, low, high - length)", "pass"),
    ("popups", "return into(at, low, high - breadth), breadth", "return at, breadth"),
    ("popups", "x - parent[0], y - parent[1]", "x, y"),
    ("focus", "due = t + 100", "due = t + 101"),
    ("focus", 'elif what == "move" and due:', "elif False:"),
    ("focus", "if due and due <= t:", "if due and due < t:"),
    ("focus", "if on in (0, focused):", "if on == focused:"),
    ("focus", "if on in (0, focused):", "if on == 0:"),
    ("title", 'if y >= h:', 'if y > h:'),
    ("title", 'if x < left or x >= w - right:', 'if x <= left or x >= w - right:'),
    ("title", 'if x < left or x >= w - right:', 'if x < left or x > w - right:'),
    ("title", 'if x < left or x >= w - right:', 'if False:'),
    ("title", 'cx <= x < cx + cw and cy <= y < cy + ch and whose', 'cx <= x <= cx + cw and cy <= y < cy + ch and whose'),
    ("title", 'cx <= x < cx + cw and cy <= y < cy + ch and whose', 'cx <= x < cx + cw and cy <= y <= cy + ch and whose'),
    ("title", 'cx <= x < cx + cw and cy <= y < cy + ch and whose', 'cx < x < cx + cw and cy < y < cy + ch and whose'),
    ("title", ' and whose == "own" and not hung:', ' and not hung:'),
    ("title", ' and whose == "own" and not hung:', ' and whose == "own":'),
    ("title", '"ends" if hung or rest else "asks"', '"ends" if hung else "asks"'),
    ("title", '"ends" if hung or rest else "asks"', '"ends" if rest else "asks"'),
    ("title", 'x, y, *_ = map(int, rest)', '*_, x, y = map(int, rest)'),
    ("edges", 'if not start - beyond <= at < start + size + beyond:', 'if not start <= at < start + size:'),
    ("edges", 'if not start - beyond <= at < start + size + beyond:', 'if not start - beyond <= at <= start + size + beyond:'),
    ("edges", 'part = min(corner, size // 2)', 'part = corner'),
    ("edges", '0 if at - start < part else', '0 if at - start <= part else'),
    ("edges", 'if start + size - at <= part else None', 'if start + size - at < part else None'),
    ("edges", 'if not 0 < high <= low else None', 'if not 0 < high < low else None'),
    ("edges", 'if not 0 < high <= low else None', 'if not high <= low else None'),
    ("edges", '0 if 2 * (at - start) < size else 2', '0 if 2 * (at - start) <= size else 2'),
    ("edges", 'to = max(to, min(top, first))', 'to = max(to, top)'),
    ("edges", 'to = max(to, min(top, first))', 'pass'),
    ("edges", 'max(min(s, high[i]) if high[i] else s, low[i])', 'min(max(s, low[i]), high[i] or s)'),
    ("edges", 'first = last - n[i]', 'last = first + n[i]'),
    ("edges", 'last = first + limit(size + far)', 'last = first + limit(size - far)'),
]


@row("cases.catch")
def _():
    text = get(ROOT, "tests/cases/reference.py")
    missed = []
    with tempfile.TemporaryDirectory() as there:
        path = os.path.join(there, "wrong.py")
        for table, right, wrong in MISTAKES:
            need(text.count(right) == 1, f"{right!r} stands {text.count(right)} times in the reference")
            put(there, "wrong.py", text.replace(right, wrong))
            status, said = against(table, [sys.executable, "-I", path, table])
            if status != 1 or "wrong in" not in said or "ended with" in said:
                missed.append(f"{table}: {right!r} as {wrong!r}: {said[:300]}")
    # A program that repeats its table finds no answers there, and one that says nothing has not agreed.
    for table in TABLES:
        for program in ("cat", "true"):
            if against(table, [program])[0] != 1:
                missed.append(f"{table}: {program} passes")
    need(not missed, "not found:\n    " + "\n    ".join(missed))
    return f"{len(MISTAKES)} mistakes"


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
        except (Wrong, OSError, subprocess.TimeoutExpired) as e:
            failed += 1
            print(f"FAIL {name}: {e}")
    print(f"{len(chosen) - failed} of {len(chosen)} rows pass")
    sys.exit(1 if failed else 0)


main()
