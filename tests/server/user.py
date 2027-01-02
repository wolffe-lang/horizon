"""The desktop that a user starts at the console, without root, and how it ends when it cannot start. The program is the real one,
unchanged; seat.c stands in for the three devices and for the account files. Run by tools/server-test after a build.

    user.py [--release]           what any user can try, on Linux and macOS: who is refused before there is a session
    user.py --root [--release]    whole sessions, on Linux: run it with sudo. They belong to a user who is nobody here: it takes
                                  the first number of NUMBERS that has no account, group, directory or process, and says which

The kernel's part, who may have the screen, is not shown here. These rows show what the server makes of its answers.
"""
import os
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ARGS = sys.argv[1:]
TIER = "release" if "--release" in ARGS else "native"
LINUX = sys.platform == "linux"
# The user of the rows as root. The next two numbers are further groups.
NUMBERS = range(4242, 4442, 10)
USER, OWN, MORE = 4242, 4242, (4243, 4244)
ENOENT, EPERM, EACCES, EBUSY, ENODEV, EINVAL = 2, 1, 13, 16, 19, 22
W, H, STRIDE, PIXELS = 320, 200, 1280, 65536
HOLD, RELEASE, PRESENT = 1, 2, 3
NOTHING_ASKED = bytes(32)
# Every desktop that starts looks for the font of its titles. Where it is not installed the server says so, once, and nothing where it is.
FONT = "/usr/share/fonts/inter/Inter-Regular.ttf"
LETTERS = "" if os.path.exists(FONT) else f"horizon: titles have other letters: {FONT}: not_found\n"


def screen(state=0, bits=32):
    """What the display answers, and room for its pixels."""
    b = bytearray(PIXELS + STRIDE * H)
    struct.pack_into("<6IQ", b, 0, 0, 1, 0, 1, 1, state, 1)
    struct.pack_into("<11I4s16s", b, 4096, 0, 0, 1, W, H, 0, 0, 0, 0, 0, 0, b"TRI", b"a file")
    struct.pack_into("<6IQQ7B", b, 8192, 0, 0, W, H, STRIDE, 1, STRIDE * H, PIXELS, bits, 16, 8, 8, 8, 0, 8)
    return bytes(b)


def keys(version=1):
    return struct.pack("<8I", 0, version, 10_000_000, 0, 32, 64, 0, 0)


class Seat:
    """The devices and accounts of one row, and a directory where a started program would leave a word."""

    def __init__(self, library, uid, gid):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="hz-", dir="/tmp"))
        os.chmod(self.dir, 0o755)
        self.library, self.uid, self.gid = library, uid, gid
        self.server, self.trial = (shutil.copy(os.path.join(ROOT, "target", TIER, n), self.dir) for n in ("horizon", "horizon-trial"))
        self.home = os.path.join(self.dir, "home")
        os.mkdir(self.home)
        if os.getuid() == 0:
            os.chown(self.home, uid, gid)
        self.file("passwd", f"root:x:0:0:root:/:/bin/sh\nada:x:{uid}:{gid}:Ada:{self.home}:/bin/sh\n".encode())
        self.file("group", (f"root:x:0:\nown:x:{gid}:\n" + "".join(f"g{g}:x:{g}:ada\n" for g in MORE)).encode())
        self.file("login.defs", b"ENV_PATH PATH=/usr/bin:/bin\n")
        self.file("display0", screen())
        self.file("keys0", keys())
        self.file("mouse0", b"")

    def path(self, name):
        return os.path.join(self.dir, name)

    def file(self, name, content):
        with open(self.path(name), "wb") as f:
            f.write(content)
        os.chmod(self.path(name), 0o666)

    def environment(self, says):
        return {"PATH": "/usr/bin:/bin", "SEAT": self.dir, "SEAT_SAYS": says,
                ("LD_PRELOAD" if LINUX else "DYLD_INSERT_LIBRARIES"): self.library}

    def start(self, *program, says="", args=(), as_root=False, server=None):
        # As a login does it: the user's own group is one of the list as well.
        who = {"user": self.uid, "group": self.gid, "extra_groups": [self.gid, *MORE]} if os.getuid() == 0 and not as_root else {}
        return subprocess.Popen([server or self.server, *args, *(["--", *program] if program else [])], env=self.environment(says),
                                cwd="/", stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **who)

    def play(self, *program, **more):
        p = self.start(*program, **more)
        try:
            out, err = p.communicate(timeout=60)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
        return p.returncode, out, err

    def clear(self):
        """Forget what the programs of an earlier session wrote."""
        for name in os.listdir(self.home):
            path = os.path.join(self.home, name)
            shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)

    def left(self, name):
        """What a program of this row wrote there, or None."""
        try:
            with open(os.path.join(self.home, name)) as f:
                return f.read()
        except FileNotFoundError:
            return None

    def asked(self):
        """What was asked of the display: [(what, how many rectangles)]."""
        with open(self.path("display0"), "rb") as f:
            b, all = f.read(4096), []
        while b[:4] == b"DPY1":
            what, _, _, n = struct.unpack_from("<4I", b, 4)
            all.append((what, n))
            b = b[32 + 16 * n:]
        return all


def is_(got, want):
    assert got == want, f"got {got!r}, wanted {want!r}"


def refused(seat, status, word, says="", args=()):
    """One status and one line; no program, and nothing asked of the display."""
    with open(seat.path("display0"), "rb") if os.path.exists(seat.path("display0")) else open(os.devnull, "rb") as f:
        before = f.read()
    got, out, err = seat.play("/bin/sh", "-c", f"echo started > {seat.home}/started; echo started", says=says, args=args)
    is_((got, out, err.count("\n")), (status, "", 1))
    assert err.startswith("horizon: ") and word in err, err
    is_(seat.left("started"), None)
    if before:
        with open(seat.path("display0"), "rb") as f:
            assert f.read() == before, "something was asked of the display, or drawn"


def no_screen(seat):
    refused(seat, 69, "there is no /dev/display0", says=f"display={ENODEV}")
    os.remove(seat.path("display0"))
    refused(seat, 69, "there is no /dev/display0")


def screen_denied(seat):
    for number in (EACCES, EPERM):
        refused(seat, 77, "not from here", says=f"display={number}")


def screen_busy(seat):
    refused(seat, 75, "another program has the screen", says=f"display={EBUSY}")
    seat.file("display0", screen(state=2))
    refused(seat, 75, "another program has the screen")


def screen_odd(seat):
    for odd in (screen(bits=24), bytes(20)):
        seat.file("display0", odd)
        refused(seat, 69, "cannot be drawn on")


def no_keyboard(seat):
    refused(seat, 69, "there is no keyboard", says=f"keys={ENODEV}")
    os.remove(seat.path("keys0"))
    refused(seat, 69, "there is no keyboard")


def keyboard_denied(seat):
    for number in (EACCES, EPERM):
        refused(seat, 77, "not from here", says=f"keys={number}")
    refused(seat, 75, "another program", says=f"keys={EBUSY}")


def keyboard_strange(seat):
    seat.file("keys0", keys(version=9))
    refused(seat, 69, "keyboard")


def other_failure(seat):
    """What is neither of the three is not called one of them."""
    refused(seat, 1, "horizon: ", says=f"display={EINVAL}")


def trial(seat, number, word):
    """The hold itself, refused, on every system: nothing is asked again and nothing drawn."""
    before = screen()
    seat.file("display0", before)
    p = subprocess.run([seat.trial, seat.path("display0")], env=seat.environment(f"hold={number}"), stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=60)
    is_((p.returncode, p.stdout.splitlines()[1:], p.stderr), (1, [word], ""))
    with open(seat.path("display0"), "rb") as f:
        assert f.read() == before, "something was asked of the display, or drawn"


def hold_busy(seat):
    trial(seat, EBUSY, "busy")


def hold_denied(seat):
    for number in (EPERM, EACCES):
        trial(seat, number, "denied")


# From here on whole sessions, for a user of our own, as root on Linux.

MINE = f"/run/user/{USER}"
FACTS = """cat /proc/self/status > ids-{0}; cat /proc/$PPID/status > ids-server-{0}; ls -l /proc/self/fd > files-{0}
env | sort > env-{0}; mv env-{0} all-{0}"""


def ids(text):
    said = dict(l.split(":", 1) for l in text.splitlines() if ":" in l)
    return [said[k].split() for k in ("Uid", "Gid")] + [sorted(map(int, said["Groups"].split()))]


def alive(user=None):
    """The processes of the row's user, or of another."""
    all = []
    for n in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{n}/status") as f:
                text = f.read()
        except OSError:
            continue
        if f"\nUid:\t{USER if user is None else user}\t" in text and "\nState:\tZ" not in text:
            all.append(n)
    return all


def somebody(n, passwd, group):
    """Why these rows cannot be user n with the groups n, n + 1 and n + 2: whose each of them is already."""
    whose = []
    for kind, text, columns in (("account", passwd, (2, 3)), ("group", group, (2,))):
        for line in text.splitlines():
            words = line.split(":")
            if any(len(words) > c and words[c] in (str(n), str(n + 1), str(n + 2)) for c in columns):
                whose.append(f"{kind} {words[0]}")
    if os.path.lexists(f"/run/user/{n}"):
        whose.append("directory in /run/user")
    if alive(n):
        whose.append("process")
    return whose


def nobody(passwd, group, numbers=NUMBERS):
    """The first number that is free, or None, and why each before it is not."""
    why = {}
    for n in numbers:
        why[n] = somebody(n, passwd, group)
        if not why[n]:
            return n, why
    return None, why


def gone():
    """Nobody of the user's is left, a moment after the server's end."""
    limit = time.monotonic() + 5
    while alive() and time.monotonic() < limit:
        time.sleep(0.02)
    is_(alive(), [])


def panel(seat):
    path = seat.path("panel")
    with open(path, "w") as f:
        f.write(f"#!/bin/sh\ncd {seat.home}\n{FACTS.format('panel')}\nexec sleep 60\n")
    os.chmod(path, 0o755)
    return ["--panel", path]


def session(seat, status=0, says="", args=(), as_root=False, end="exit 0"):
    """A panel and a program, which waits for the panel's word before it ends."""
    seat.clear()
    # A session's requests are written over the display's answers, which the next one reads. The device keeps the two apart.
    seat.file("display0", screen())
    script = f"cd {seat.home}; {FACTS.format('program')}; n=0; until [ -e all-panel ] || [ $n = 200 ]; do n=$((n+1)); sleep 0.05; done; {end}"
    is_(seat.play("/bin/sh", "-c", script, says=says, args=[*args, *panel(seat)], as_root=as_root), (status, "", LETTERS))
    want = [[str(USER)] * 4, [str(OWN)] * 4, sorted([OWN, *MORE])]
    for who in ("program", "panel"):
        # The login's own user and groups, in the program and in the server it came from.
        is_((who, ids(seat.left(f"ids-{who}"))), (who, want))
        is_((who, ids(seat.left(f"ids-server-{who}"))), (who, want))
        files = seat.left(f"files-{who}")
        assert "display0" not in files and "keys0" not in files and "mouse0" not in files, files
        assert "SEAT" not in seat.left(f"all-{who}")
        assert f"XDG_RUNTIME_DIR={MINE}\n" in seat.left(f"all-{who}") and f"HOME={seat.home}\n" in seat.left(f"all-{who}")
    asked = seat.asked()
    assert asked[0] == (HOLD, 0) and asked[-1] == (RELEASE, 0) and {a for a, _ in asked[1:-1]} == {PRESENT}, asked
    is_(sorted(os.listdir(os.path.join(MINE, "horizon"))), ["mem"])
    is_(os.listdir(os.path.join(MINE, "horizon", "mem")), [])
    gone()


def number(seat):
    """The user of these rows is nobody else: not in the files of accounts, and not by a process or a directory either."""
    here = "root:x:0:0:root:/:/bin/sh\n"
    # What was running when these rows began may end at any moment, so the numbers before this one are left alone.
    free = [n for n in NUMBERS if n > USER and not somebody(n, "", "")]
    first, second, third = free[:3]
    is_(nobody(here, "root:x:0:\n", free), (first, {first: []}))
    is_(nobody(f"{here}ada:x:{first}:100::/:/bin/sh\n", "", free), (second, {first: ["account ada"], second: []}))
    is_(nobody(f"{here}ada:x:500:{first}::/:/bin/sh\n", f"games:x:{second + 2}:\n", free),
        (third, {first: ["account ada"], second: ["group games"], third: []}))
    p = subprocess.Popen(["/bin/sleep", "60"], user=first, group=first, extra_groups=[], stdin=subprocess.DEVNULL)
    try:
        is_(nobody(here, "", free), (second, {first: ["process"], second: []}))
    finally:
        p.kill()
        p.wait()
    # The user of this row has a directory by now.
    is_(somebody(USER, here, ""), ["directory in /run/user"])
    is_(nobody("".join(f"u{n}:x:{n}:{n}::/:/bin/sh\n" for n in NUMBERS), "")[0], None)


def whole(seat):
    """Started by the user, and the user's from beginning to end; back at the console with 0, whatever the program says."""
    session(seat)
    session(seat, end="exit 3")


def said(seat):
    """What the first program says is in the user's own file, not at the console. Without a file it starts all the same."""
    is_(seat.play("/bin/sh", "-c", "echo heard; echo wrong >&2; exit 3"), (0, "", LETTERS))
    name = ".local/state/aurora/programs/sh.log"
    text = seat.left(name) or ""
    assert text.startswith("-- /bin/sh, started 20") and "Z\nheard\nwrong\n\n-- ended with 3 after " in text, text
    about = os.stat(os.path.join(seat.home, name))
    is_((about.st_uid, about.st_gid, about.st_mode & 0o777), (USER, OWN, 0o600))
    seat.clear()
    os.chmod(seat.home, 0o500)
    seat.file("display0", screen())
    got, out, err = seat.play("/bin/sh", "-c", "echo heard; exit 3")
    is_((got, "heard\n" in out, (out + err).count("not kept"), os.listdir(seat.home)), (0, True, 1, []))


def short(seat):
    """A home in memory that is more than half full: what has ended keeps its last words, and when that does not help the next
    program starts without a file."""
    subprocess.run(["mount", "-t", "tmpfs", "-o", f"size=4m,mode=755,uid={USER},gid={OWN}", "none", seat.home], check=True)
    try:
        is_(seat.play("/bin/sh", "-c", "yes a line of many | head -c 3000000; echo; echo words; exit 3"), (0, "", LETTERS))
        text = seat.left(".local/state/aurora/programs/sh.log") or ""
        assert len(text) < 70000 and "bytes are left out here" in text.split("\n")[1] and "\nwords\n\n-- ended with 3 after " in text, (len(text), text[:200])
        with open(os.path.join(seat.home, "other"), "wb") as f:
            f.write(bytes(3000000))
        seat.file("display0", screen())
        got, out, err = seat.play("/bin/sh", "-c", "echo heard; exit 3")
        is_((got, "heard\n" in out, (out + err).count("more than half full")), (0, True, 1))
    finally:
        subprocess.run(["umount", "-l", seat.home], check=True)


def no_mouse(seat):
    os.remove(seat.path("mouse0"))
    session(seat)


def settings(seat):
    """The real server reads what the user has set, as that user, and names what is wrong in it."""
    steady = shutil.copy(os.path.join(ROOT, "target", TIER, "horizon-steady"), seat.dir)
    there = seat.home
    for name in (".config", "aurora"):
        there = os.path.join(there, name)
        os.mkdir(there)
        os.chown(there, seat.uid, seat.gid)
    file = os.path.join(there, "settings")
    for text, scheme, says in (("look = light\n", "0", ""), ("look = pink\n", "1", f"horizon: settings: {file}: line 1: look is light or dark\n")):
        with open(file, "w") as f:
            f.write(text)
        os.chmod(file, 0o600)
        os.chown(file, seat.uid, seat.gid)
        seat.file("display0", screen())
        got, out, err = seat.play("/bin/sh", "-c", f"{steady} told {seat.home}/told; {steady} scale > {seat.home}/scale")
        # What the server says of how long it took to start is not of interest here.
        is_((got, out, "".join(l + "\n" for l in err.splitlines() if "settings" in l)), (0, "", says))
        is_(seat.left("told").split()[0], scheme)
        assert "at 1/1" in seat.left("scale"), seat.left("scale")
    # And once more when a program asks, in a process of its own.
    seat.file("display0", screen())
    got, out, _ = seat.play("/bin/sh", "-c", f"echo 'look = light' > {file}; echo | {steady} settings > {seat.home}/asked; {steady} told {seat.home}/told")
    is_((got, out, seat.left("asked")), (0, "", f"file {file}\nwrong 1 look is light or dark\ntaken 0 1 400 30 0 1\ntaken 1 0 400 30 0 0\n"))
    is_(seat.left("told").split()[0], "0")


def as_root(seat):
    """Root's form, for a named user, does what it did."""
    session(seat, args=["--session", "ada"], as_root=True)


def hold_refused(seat, says, status, word):
    refused(seat, status, word, says=says, args=panel(seat))
    is_(seat.left("all-panel"), None)
    # There never was a session: not even its directory was made.
    is_(os.listdir(MINE), [])
    gone()


def user_hold_busy(seat):
    hold_refused(seat, f"hold={EBUSY}", 75, "another program has the screen")


def user_hold_denied(seat):
    for number in (EPERM, EACCES):
        hold_refused(seat, f"hold={number}", 77, "not from here")


def map_denied(seat):
    """The seat is lost between the hold and the mapping: it is given back, and that is all."""
    got, out, err = seat.play("/bin/echo", "started", says=f"map={EPERM}")
    is_((got, out, err.count("\n")), (77, "", 1))
    is_(seat.asked(), [(HOLD, 0), (RELEASE, 0)])
    is_(os.listdir(MINE), [])


def session_fails(seat):
    """A session that cannot be made after the hold: the console has the screen again."""
    os.mkdir(os.path.join(MINE, "horizon"))
    os.chown(os.path.join(MINE, "horizon"), USER, OWN)
    os.chmod(os.path.join(MINE, "horizon"), 0o777)
    got, out, err = seat.play("/bin/echo", "started")
    is_((got, out), (1, ""))
    assert "is open to others" in err, err
    is_(seat.asked(), [(HOLD, 0), (RELEASE, 0)])
    is_(os.listdir(os.path.join(MINE, "horizon")), [])


def signals(seat):
    """A server that is told to end says by whom, and leaves nothing behind."""
    for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT, signal.SIGQUIT):
        seat.file("display0", screen())
        seat.clear()
        p = seat.start("/bin/sh", "-c", f"cd {seat.home}; echo up > up; exec sleep 60 > /dev/null 2>&1", args=panel(seat))
        limit = time.monotonic() + 20
        while (seat.left("up") is None or seat.left("all-panel") is None) and p.poll() is None and time.monotonic() < limit:
            time.sleep(0.02)
        p.send_signal(number)
        try:
            out, err = p.communicate(timeout=20)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
        is_((number, p.returncode, out, err), (number, 128 + number, "", LETTERS))
        is_(seat.asked()[-1], (RELEASE, 0))
        is_(sorted(os.listdir(os.path.join(MINE, "horizon"))), ["mem"])
        # The panel went with the server. The program is no client, so it notices nothing, and is ended here.
        limit = time.monotonic() + 5
        while len(alive()) > 1 and time.monotonic() < limit:
            time.sleep(0.02)
        left = alive()
        is_(len(left), 1)
        os.kill(int(left[0]), signal.SIGKILL)
        gone()


def program_killed(seat):
    """A program that crashed did not end the desktop as the user would."""
    for number in (9, 11):
        seat.file("display0", screen())
        got, out, err = seat.play("/bin/sh", "-c", f"kill -{number} $$")
        assert err.startswith(LETTERS), err
        is_((got, out, err[len(LETTERS):].count("\n")), (128 + number, "", 1))
        is_(seat.asked()[-1], (RELEASE, 0))


ANY = [("user.no-screen", no_screen), ("user.screen-denied", screen_denied), ("user.screen-busy", screen_busy), ("user.screen-odd", screen_odd),
       ("user.no-keyboard", no_keyboard), ("user.keyboard-denied", keyboard_denied), ("user.keyboard-strange", keyboard_strange),
       ("user.other-failure", other_failure), ("hold.busy", hold_busy), ("hold.denied", hold_denied)]
AS_ROOT = [*ANY, ("user.number", number), ("user.whole", whole), ("user.said", said), ("user.short", short), ("user.no-mouse", no_mouse), ("user.hold-busy", user_hold_busy),
           ("user.hold-denied", user_hold_denied), ("user.map-denied", map_denied), ("user.session-fails", session_fails), ("user.signals", signals), ("user.settings", settings),
           ("user.program-killed", program_killed), ("root.whole", as_root)]


def main():
    root = "--root" in ARGS
    if root != (os.getuid() == 0) or root and not LINUX:
        sys.exit("user.py: --root is for root on Linux, and root needs it")
    if root:
        global USER, OWN, MORE, MINE
        texts = []
        for name in ("passwd", "group"):
            with open(f"/etc/{name}", encoding="utf-8", errors="replace") as f:
                texts.append(f.read())
        found, why = nobody(*texts)
        if found is None:
            sys.exit(f"user.py: no number from {NUMBERS[0]} to {NUMBERS[-1]} is free here: {why}")
        USER, OWN, MORE, MINE = found, found, (found + 1, found + 2), f"/run/user/{found}"
        print(f"user.py: these rows are user {USER}" + "".join(f", not {n}: {', '.join(w)}" for n, w in why.items() if w), flush=True)
    uid, gid = (USER, OWN) if root else (os.getuid(), os.getgid())
    # What starts these rows may ignore some signals, and a server would inherit that.
    for number in (signal.SIGHUP, signal.SIGINT, signal.SIGQUIT, signal.SIGTERM):
        signal.signal(number, signal.SIG_DFL)
    bad = 0
    with tempfile.TemporaryDirectory(prefix="hz-seat-") as there:
        os.chmod(there, 0o755)
        library = os.path.join(there, "seat.so")
        how = ["-shared", "-fPIC"] if LINUX else ["-dynamiclib"]
        # Plainly: some systems harden these very calls when a compiler optimises, and warn of what is meant here.
        subprocess.run(["cc", "-O0", "-U_FORTIFY_SOURCE", *how, "-o", library, os.path.join(ROOT, "tests", "server", "seat.c"),
                        *(["-ldl"] if LINUX else [])], check=True)
        for name, row in AS_ROOT if root else ANY:
            seat = Seat(library, uid, gid)
            try:
                if root:
                    # As login makes it.
                    os.makedirs(MINE)
                    os.chown(MINE, USER, OWN)
                    os.chmod(MINE, 0o700)
                row(seat)
                print(f"PASS {name}", flush=True)
            except (AssertionError, OSError, subprocess.SubprocessError, LookupError, TypeError, AttributeError) as e:
                bad += 1
                print(f"FAIL {name}: {str(e) or repr(e)}"[:700], flush=True)
            finally:
                if root:
                    # Whatever a red row left running must not spoil the next one.
                    for n in alive():
                        os.kill(int(n), signal.SIGKILL)
                    gone()
                    shutil.rmtree(MINE, ignore_errors=True)
                shutil.rmtree(seat.dir)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
