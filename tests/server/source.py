"""What the display server's source may not contain. Run by tools/server-test.

The core decides everything and touches nothing: it is given the time and typed input, and answers with values. These checks
hold that, and keep unsafe code in one place. `--self-test` plants each fault in a copy of the rules' input and requires it to
be found."""
import hashlib
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SERVER = os.path.join(ROOT, "server")
# Only the program for PAX may come near the device calls, and one program that tries them with a file in the device's place.
DEVICE = ("horizon.lu", "trial.lu")
# The toolkit's copied table of widths has one setting for the whole process, which wolf calls unsafe; nothing here sets it.
UNSAFE = {"backend/pax/device.lu", "kin/kin.lu", "timber/unicode/width.lu"}
# The directories that meet the world. Every other one is part of the core.
WORLD = ("backend/", "conn/", "control/", "pixels/", "start/", "store/", "cases.lu", "headless.lu", "horizon.lu",
         "steady.lu", "bar.lu", "managed_probe.lu", "trial.lu", "far/", "dress/", "theme/", "timber/", "manager/",
         "session_manager.lu", "app_table/", "catalogue/", "said/", "kin/", "settings/")
# The toolkit's reading of a theme and its letters, copied; both use pigment.
COPIED = ("theme/", "timber/")
# Only admission and the shared owned-child launcher can give a program panels.
GRANTS = re.compile(r"\b(?:await_shell|grant_shell)\s*\(")
# Whoever serves clients carries out in each turn whom the user has ended.
SERVES, PARTS = re.compile(r"\bconn\.work\("), re.compile(r"\bstart\.part_with\(")
MAY_GRANT = {"start/panel.lu", "talk/talk.lu"}
MANAGER_GRANTS = re.compile(r"\b(?:await_manager|grant_manager)\s*\(")
MAY_GRANT_MANAGER = {"start/manager.lu", "talk/launch.lu", "talk/talk.lu"}
# `os.users` only reads text that it is given.
CORE_STD = {"math", "list", "map", "str", "option", "cmp", "os.users", "x.crypto.sha2"}
REACH = re.compile(r"\b(fs|net|os|time|env|random)_[a-z_]+\s*\(")
USE = re.compile(r"^use\s+([a-z0-9_.]+)", re.M)


def code(text):
    """The text without comments and without what stands in strings."""
    out = []
    for line in text.split("\n"):
        kept, quoted, i = "", False, 0
        while i < len(line):
            if quoted and line[i] == "\\":
                i += 1
            elif line[i] == '"':
                quoted = not quoted
                kept += '"'
            elif not quoted:
                if line.startswith("//", i):
                    break
                kept += line[i]
            i += 1
        out.append(kept)
    return "\n".join(out)


def reached(files, start, barred):
    """The program or row file `start`, followed through everything it uses, must not come to a barred directory."""
    found, seen, todo = [], set(), [start]
    while todo:
        path = todo.pop()
        if path in seen:
            continue
        seen.add(path)
        for u in USE.findall(code(files[path])):
            directory = u.replace(".", "/") + "/"
            if directory.startswith(barred):
                found.append(f"{start} must not reach {u}, which {path} uses")
            todo += [p for p in files if p.startswith(directory) and "/" not in p[len(directory):] and not p.endswith("_test.lu")]
    return found


def faults(files):
    """files: {path under server/: text} -> [fault]"""
    found = []
    for path, text in sorted(files.items()):
        body = code(text)
        uses = USE.findall(body)
        if path not in UNSAFE and re.search(r"\bunsafe\b|\bextern\b|\bimport\s+c\b", body):
            found.append(f"{path}: unsafe code belongs in {', '.join(sorted(UNSAFE))}")
        if not path.startswith(("pixels/", *COPIED)) and any(u.split(".")[0] == "pigment" for u in uses):
            found.append(f"{path}: only pixels/ may use pigment")
        if path not in MAY_GRANT and not path.endswith("_test.lu") and GRANTS.search(body):
            found.append(f"{path}: only {', '.join(sorted(MAY_GRANT))} may give a program panels")
        if path not in MAY_GRANT_MANAGER and not path.endswith("_test.lu") and MANAGER_GRANTS.search(body):
            found.append(f"{path}: only {', '.join(sorted(MAY_GRANT_MANAGER))} may admit the manager")
        if "/" not in path and not path.endswith("_test.lu") and SERVES.search(body) and not PARTS.search(body):
            found.append(f"{path}: it serves clients and never calls start.part_with")
        if "std.os.random" in uses:
            found.append(f"{path}: std.os.random refuses every draw on PAX (wolffe-lang/wolf-std#257), start.secret does not")
        if any(u == "pigment.rows" or u.startswith("pigment.rows.") for u in uses):
            found.append(f"{path}: pigment.rows is private to pigment")
        if path.startswith(WORLD) or path.endswith("_test.lu"):
            continue
        for u in uses:
            if u.startswith("std.") and u[4:] not in CORE_STD:
                found.append(f"{path}: the core may not use {u}")
            if u.split(".")[0] in ("backend", "conn", "control", "pixels", "start", "store", "dress", "theme", "timber"):
                found.append(f"{path}: the core may not use {u}")
        call = REACH.search(body)
        if call:
            found.append(f"{path}: the core may not call {call.group(0).rstrip('( ')}")
    for path in sorted(files):
        if path == "horizon.lu":
            found += reached(files, path, ("control/", "backend/headless/"))
        # Every other program, and every file with rows.
        if path not in DEVICE and "/" not in path:
            found += reached(files, path, ("backend/pax/",))
    return found


def copied(where, pin, files):
    """pin: the text of server/WHERE/PIN; files: {name: bytes} beside it and below -> [fault]"""
    want = dict(reversed(line.split("  ")) for line in pin.split("\n") if re.fullmatch(r"[0-9a-f]{64}  \S+", line))
    found = [f"{where}/{name}: it is not in the PIN" for name in sorted(set(files) - set(want))]
    found += [f"{where}/{name}: the PIN has it, and it is not there" for name in sorted(set(want) - set(files))]
    found += [f"{where}/{name}: it is not the toolkit's file" for name in sorted(set(want) & set(files))
              if hashlib.sha256(files[name]).hexdigest() != want[name]]
    return found if want else found + [f"{where}/PIN: it names no file"]


def parted(parts, every):
    """parts: {part: its files with rows}; every: all such files -> [fault]"""
    named = [f for files in parts.values() for f in files]
    found = [f"{f}: it is in no part of tools/server-test" for f in sorted(set(every) - set(named))]
    found += [f"{f}: it is in two parts of tools/server-test" for f in sorted({f for f in named if named.count(f) > 1})]
    return found + [f"{f}: a part of tools/server-test names it, and it is not there" for f in sorted(set(named) - set(every))]


def parts():
    tool = os.path.join(ROOT, "tools", "server-test")
    told = {p: subprocess.run([tool, "--part", p, "--list"], capture_output=True, text=True, check=True).stdout.split()
            for p in ("talk", "rest")}
    return told, [f"server/{name}" for name in os.listdir(SERVER) if name.endswith("_test.lu")]


def copy(where):
    here, files = os.path.join(SERVER, where), {}
    for base, inside, names in os.walk(here):
        # What the compiler keeps beside its sources is nobody's file.
        inside[:] = [n for n in inside if n != ".lu-cache"]
        for name in names:
            with open(os.path.join(base, name), "rb") as f:
                files[os.path.relpath(os.path.join(base, name), here)] = f.read()
    return where, files.pop("PIN").decode("ascii"), files


def tree():
    files = {}
    for base, _, names in os.walk(SERVER):
        for name in names:
            if name.endswith(".lu"):
                full = os.path.join(base, name)
                with open(full, encoding="utf-8") as f:
                    files[os.path.relpath(full, SERVER)] = f.read()
    return files


def self_test():
    good = {
        "scene/scene.lu": '/// unsafe in a comment is fine\nuse std.math\npub fn f() -> str { "// unsafe".trim() }\n',
        "backend/pax/device.lu": 'extern "c" fn ioctl() -> i32\n',
        "horizon.lu": "use scene\nuse backend.pax\nfn main() {}\n",
        "backend/backend.lu": "pub fn h() {}\n",
        "scene_test.lu": "use scene\nuse backend\n",
        "headless.lu": "use control\nuse std.fs\nfn main() {}\n",
        "control/control.lu": "pub fn g() {}\n",
        "pixels/pixels.lu": "use pigment\npub fn p() {}\n",
        "trial.lu": "use backend.pax\nfn main() {}\n",
        "steady.lu": "fn main() {}\n",
    }
    assert faults(good) == [], faults(good)
    plants = [
        ("scene/scene.lu", "fn f() { unsafe { } }", "unsafe code"),
        ("conn/conn.lu", 'extern "c" fn x()', "unsafe code"),
        ("scene/scene.lu", "use std.fs", "may not use std.fs"),
        ("scene/scene.lu", "fn f() -> int { os_clock_ns() }", "may not call os_clock_ns"),
        ("scene/scene.lu", "use control", "may not use control"),
        ("pixels/pixels.lu", "use pigment.rows", "private to pigment"),
        ("backend/backend.lu", "use pigment", "only pixels/ may use pigment"),
        ("headless.lu", "use pigment", "only pixels/ may use pigment"),
        ("scene/scene.lu", "use pixels", "may not use pixels"),
        ("headless.lu", "use backend.pax", "must not reach backend.pax"),
        ("headless.lu", "use std.os.random", "refuses every draw on PAX"),
        ("start/start.lu", "use std.os.random", "refuses every draw on PAX"),
        ("backend/backend.lu", "use backend.pax", "scene_test.lu must not reach backend.pax, which backend/backend.lu uses"),
        ("steady.lu", "use backend.pax", "steady.lu must not reach backend.pax"),
        ("trial_test.lu", "use backend.pax", "trial_test.lu must not reach backend.pax"),
        ("horizon.lu", "use control", "must not reach control"),
        ("horizon.lu", "fn f() { conn.work(mut d) }", "never calls start.part_with"),
        ("headless.lu", "fn f() { conn.work(mut d) }", "never calls start.part_with"),
        ("horizon.lu", "fn f() { talk.await_shell(mut t, 1, 2) }", "may give a program panels"),
        ("conn/conn.lu", "fn f() { talk.grant_shell(mut d.talk, 0) }", "may give a program panels"),
        ("conn/conn.lu", "fn f() { talk.await_manager(mut d.talk, 1, 2) }", "may admit the manager"),
        ("horizon.lu", "use backend.headless", "must not reach backend.headless"),
        ("scene/scene.lu", "use theme", "may not use theme"),
        ("scene/scene.lu", "use dress", "may not use dress"),
        ("dress/dress.lu", "use pigment", "only pixels/ may use pigment"),
    ]
    for path, text, want in plants:
        found = faults({**good, path: text + "\n"})
        assert any(want in f for f in found), (path, text, found)
    _, pin, there = copy("theme")
    assert copied("theme", pin, there) == [], copied("theme", pin, there)
    names = there["names.lu"]
    spoiled = [
        ({**there, "names.lu": names[:-1] + bytes([names[-1] ^ 1])}, "not the toolkit's file"),
        ({**there, "more.lu": b""}, "not in the PIN"),
        ({n: b for n, b in there.items() if n != "names.lu"}, "not there"),
    ]
    for files, want in spoiled:
        found = copied("theme", pin, files)
        assert len(found) == 1 and want in found[0], (want, found)
    assert copied("theme", "", {}) == ["theme/PIN: it names no file"]
    split = [
        ({"talk": ["a"], "rest": []}, "b: it is in no part"),
        ({"talk": ["a"], "rest": ["a", "b"]}, "a: it is in two parts"),
        ({"talk": ["a", "c"], "rest": ["b"]}, "c: a part of tools/server-test names it"),
    ]
    assert parted({"talk": ["a"], "rest": ["b"]}, ["a", "b"]) == []
    for these, want in split:
        found = parted(these, ["a", "b"])
        assert len(found) == 1 and found[0].startswith(want), (want, found)
    print(f"PASS source.self-test ({len(plants) + len(spoiled) + len(split) + 1} planted faults found)")


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        self_test()
        sys.exit(0)
    bad = faults(tree()) + copied(*copy("theme")) + copied(*copy("timber")) + parted(*parts())
    for line in bad:
        print(f"FAIL source {line}")
    if bad:
        sys.exit(1)
    print("PASS source")
