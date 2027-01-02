"""The start of a session, with the real headless server and account files of our own.

    session.py [--release] [--plants]           what an ordinary user can try, on Linux and macOS
    session.py --root [--release] [--plants]    what needs root: run it with sudo

As root on Linux the server becomes a user that has no account on the machine, so nothing of anybody's is touched. On macOS no
process can change its user the way the server wants it, and the one row there shows that it refuses. With --plants every
mistake in PLANTS is made in a copy of the server, and each must be found.
"""
import ctypes
import os
import resource
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ARGS = sys.argv[1:]
TIER = "release" if "--release" in ARGS else "native"
LINUX = sys.platform == "linux"
USER, OWN, MORE = 4242, 4242, (4243, 4244)
OTHER = 4299


class Place:
    """A directory for one row: account files, a home, and `run`, which stands for /run/user."""

    def __init__(self, uid, gid, programs):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="hz-", dir="/tmp"))
        os.chmod(self.dir, 0o755)
        self.uid, self.gid = uid, gid
        self.home, self.run, self.etc = (os.path.join(self.dir, n) for n in ("home", "run", "etc"))
        for d in (self.home, self.run, self.etc):
            os.mkdir(d)
            os.chmod(d, 0o755)
        self.own(self.home)
        self.mine = os.path.join(self.run, str(uid))
        self.at = os.path.join(self.mine, "horizon", "display-1")
        # The programs, where every user can start them.
        self.server, self.steady = (shutil.copy(p, os.path.join(self.dir, os.path.basename(p))) for p in programs)
        self.write("passwd", f"root:x:0:0:root:/:/bin/sh\nada:x:{uid}:{gid}:Ada:{self.home}:/bin/sh\n")
        self.write("group", f"root:x:0:\nown:x:{gid}:\n" + "".join(f"g{g}:x:{g}:ada\n" for g in MORE) + "none:x:4245:eve\n")
        self.write("login.defs", "ENV_PATH PATH=/usr/bin:/bin\n")

    def write(self, name, text):
        with open(os.path.join(self.etc, name), "w") as f:
            f.write(text)

    def own(self, path):
        if os.getuid() == 0:
            os.lchown(path, self.uid, self.gid)

    def make(self, path, mode=0o700):
        os.mkdir(path)
        os.chmod(path, mode)
        self.own(path)

    def as_the_system_does(self):
        """The user's own directory, which only root could make here. As root the server is left to do it."""
        if os.getuid() != 0:
            self.make(self.mine)

    def command(self, *program, name="ada", scenario=None):
        return [self.server, *(["--scenario", scenario] if scenario else []), "--session", name, "--accounts", self.etc, self.run,
                *(["--", *program] if program else [])]

    def play(self, *program, env=None, fds=(), **more):
        """Runs the server until its program ends. Gives its status, and what was written on both outputs without its last word."""
        done = subprocess.run(self.command(*program, **more), env={"PATH": "/usr/bin:/bin", "HOME": "/", **(env or {})}, cwd="/",
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=60, pass_fds=fds, umask=0)
        err = "".join(l + "\n" for l in done.stderr.decode(errors="backslashreplace").splitlines() if not l.startswith("horizon-headless: woke "))
        return done.returncode, done.stdout.decode(errors="backslashreplace"), err

    def client(self, *args):
        """A client of the user's."""
        as_user = {"user": self.uid, "group": self.gid, "extra_groups": []} if os.getuid() == 0 else {}
        return subprocess.run([self.steady, *args], env={"HORIZON_SOCKET": self.at}, stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, timeout=30, **as_user)


# A program that only waits, as long as the server is there. It is no client, so nobody tells it. It writes down its number first.
# The slow disk is the server's alone: a system's own shell may not even start with a library that is made for the server.
WAITS = "[ -z \"${SLOW:-}\" ] || { echo 'the program is on the slow disk as well' >&2; exit 9; }; echo $$ > waits; while kill -0 $PPID 2>/dev/null; do sleep 0.05; done"


class Running:
    """A server with a program that only waits. It is gone soon after the server: the next rows may be the same user's."""

    def __init__(self, place, env=None):
        self.place, self.env = place, {"PATH": "/usr/bin:/bin", **(env or {})}

    def __enter__(self):
        said = os.path.join(self.place.dir, "said")
        with open(said, "wb") as f:
            self.p = subprocess.Popen(self.place.command("/bin/sh", "-c", WAITS), env=self.env, stdin=subprocess.DEVNULL, stdout=f, stderr=f)
        limit = time.monotonic() + 20
        while not (os.path.exists(self.place.at) and self.waiting()):
            if self.p.poll() is not None or time.monotonic() > limit:
                ended = self.p.poll()
                self.__exit__()
                with open(said, errors="backslashreplace") as f:
                    raise AssertionError(f"the server does not listen, or its program does not start: status {ended}, said {f.read()[-400:]!r}")
            time.sleep(0.02)
        return self.p

    def waiting(self):
        """The number of the program, or None."""
        try:
            with open(os.path.join(self.place.home, "waits")) as f:
                return int(f.read() or 0) or None
        except FileNotFoundError:
            return None

    def __exit__(self, *_):
        if self.p.poll() is None:
            self.p.send_signal(signal.SIGTERM)
        self.p.wait(timeout=20)
        program, limit = self.waiting(), time.monotonic() + 5
        while program and there(program):
            assert time.monotonic() < limit, "the program outlives the server"
            time.sleep(0.02)


def there(pid):
    """Whether there is such a process."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def processes():
    """The parent and the state of every process. Not every system that runs these rows has ps."""
    if not LINUX:
        said = subprocess.run(["ps", "-A", "-o", "ppid=", "-o", "stat="], capture_output=True, text=True, check=True).stdout
        return [(int(l.split()[0]), l.split()[1]) for l in said.splitlines()]
    all = []
    for n in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{n}/stat", errors="replace") as f:
                state, parent = f.read().rsplit(")", 1)[1].split()[:2]
        except (FileNotFoundError, ProcessLookupError):
            continue
        all.append((int(parent), state))
    return all


def is_(got, want):
    assert got == want, f"got {got!r}, wanted {want!r}"


def variables(place):
    return sorted([f"HOME={place.home}", "SHELL=/bin/sh", "PATH=/usr/bin:/bin", "LOGNAME=ada", "USER=ada", "MAIL=/var/mail/ada",
                   f"XDG_RUNTIME_DIR={place.mine}", f"HORIZON_SOCKET={place.at}", *(["ENV=/etc/shrc"] if os.path.exists("/etc/shrc") else [])])


def environment(place):
    """The program finds its user's environment and nothing of the server's, not even what is no text."""
    place.as_the_system_does()
    odd = {b"ODD": b"\xff\xfe"} if LINUX else {}
    status, out, err = place.play("/usr/bin/env", env={"SECRET": "1", "EMPTY": "", "TWO": "a=b", **odd})
    is_((status, err), (0, ""))
    is_(sorted(out.splitlines()), variables(place))
    # It begins at home, and what it makes is not everybody's.
    is_(place.play("/bin/sh", "-c", "pwd -P; umask"), (0, f"{place.home}\n0022\n", ""))


def inherit(place):
    """The program has no descriptor but its three standard ones, whatever the server was started with."""
    place.as_the_system_does()
    a, b = os.pipe()
    os.dup2(a, 9)
    try:
        look = "for n in 3 4 5 6 7 8 9; do if (eval \"true >&$n\") 2>/dev/null; then echo $n; fi; done; echo looked"
        is_(place.play("/bin/sh", "-c", look, fds=(9,)), (0, "looked\n", ""))
    finally:
        for fd in (a, b, 9):
            os.close(fd)


def link(place):
    """A link where the server makes its files leads it nowhere: it ends, and the target is as it was."""
    target = os.path.join(place.dir, "target")
    place.make(target)
    inside = os.path.join(place.mine, "horizon")
    for case in ("own directory", "horizon", "mem", "others may enter", "others may write"):
        for d in ("mem", "horizon", "horizon/mem"):
            place.make(os.path.join(target, d))
        for d in ("mem", "horizon", "horizon/mem"):
            canary = os.path.join(target, d, "canary")
            with open(canary, "w"):
                pass
            place.own(canary)
        if case == "own directory":
            os.symlink(target, place.mine)
        else:
            place.make(place.mine, 0o755 if case == "others may enter" else 0o700)
        if case == "horizon":
            os.symlink(target, inside)
        if case == "mem":
            place.make(inside)
            os.symlink(os.path.join(target, "mem"), os.path.join(inside, "mem"))
        if case == "others may write":
            place.make(inside, 0o777)
        before = sorted(os.walk(target))
        status, out, err = place.play("/bin/echo", "started")
        why = "is open to others" if case.startswith("others") else "is a link"
        assert (status, out) == (1, "") and err.startswith("horizon-headless: ") and err.endswith(f" {why}\n"), (case, status, out, err)
        is_(sorted(os.walk(target)), before)
        if os.path.islink(place.mine):
            os.unlink(place.mine)
        else:
            shutil.rmtree(place.mine)
        for d in ("mem", "horizon"):
            shutil.rmtree(os.path.join(target, d))


def names(place):
    """Who is refused is refused before anything is made."""
    is_(place.play("/bin/echo", "started", name="eve"), (1, "", "horizon-headless: there is no account eve\n"))
    if os.getuid() == 0:
        is_(place.play("/bin/echo", "started", name=""), (1, "", "horizon-headless: started as root: say whose desktop it is, with --session NAME\n"))
    else:
        is_(place.play("/bin/echo", "started", name="root"), (1, "", "horizon-headless: only root can start root's desktop\n"))
    is_(os.listdir(place.run), [])


def whole(place):
    """A real client in a real session, from the first window to the end."""
    place.as_the_system_does()
    scenario = os.path.join(place.dir, "scenario")
    shutil.copy(os.path.join(ROOT, "tests", "server", "scenarios", "hands"), scenario)
    is_(place.play(place.steady, "echo", scenario=scenario), (0, "typed\nresized\nended\n", ""))
    is_(os.listdir(os.path.join(place.mine, "horizon")), ["mem"])
    is_(os.listdir(os.path.join(place.mine, "horizon", "mem")), [])


def settings(place):
    """What the user has set in a file of their own: it holds in this session and in the next, and an option goes before it."""
    place.as_the_system_does()
    told, there = os.path.join(place.home, "told"), place.home
    for name in (".config", "aurora"):
        there = os.path.join(there, name)
        place.make(there)

    def write(name, text):
        with open(os.path.join(there, name), "w") as f:
            f.write(text)
        place.own(os.path.join(there, name))

    def play(*options):
        """What a program is told of the look, whether the theme is the user's, the scale, and what the server says."""
        scale = os.path.join(place.home, "scale")
        command = place.command("/bin/sh", "-c", f"{place.steady} told {told}; {place.steady} scale > {scale}")
        done = subprocess.run([command[0], *options, *command[1:]], env={"PATH": "/usr/bin:/bin", "HOME": "/"}, cwd="/",
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        assert (done.returncode, done.stdout) == (0, ""), done
        with open(told) as f, open(scale) as g:
            look = f.read()
            return look.split()[0], "#123456" in look, "3/2" in g.read(), \
                [l for l in done.stderr.splitlines() if not l.startswith("horizon-headless: woke ")]

    dark, light = "1", "0"
    is_(play(), (dark, False, False, []))
    write("mine.conf", "[dark]\nstrip = #123456\n")
    write("settings", "look = light\nscale = 3/2\ntheme = mine.conf\n")
    for _ in range(2):
        is_(play(), (light, True, True, []))
    is_(play("--look", "dark", "--scale", "1/1"), (dark, True, False, []))
    file = os.path.join(there, "settings")
    write("settings", "look = pink\nscale = 3/2\n")
    is_(play(), (dark, False, True, [f"horizon-headless: settings: {file}: line 1: look is light or dark"]))
    # They are the server's to read and nobody's to change.
    with open(file) as f:
        is_(f.read(), "look = pink\nscale = 3/2\n")
    # Nobody writes into this pipe: who opened it to read would wait for good.
    os.unlink(file)
    os.mkfifo(file)
    place.own(file)
    is_(play(), (dark, False, False, [f"horizon-headless: settings: {file}: it is not an ordinary file"]))


def settings_again(place):
    """A program asks, and what the user has written meanwhile holds at once, for it and for everybody. Before that it does not: nobody
    looks at the file. What cannot be used changes nothing."""
    place.as_the_system_does()
    there = place.home
    for name in (".config", "aurora"):
        there = os.path.join(there, name)
        place.make(there)
    file = os.path.join(there, "settings")

    def write(text):
        with open(file, "w") as f:
            f.write(text)
        place.own(file)

    def told(p):
        lines = []
        while not lines or not lines[-1].startswith("taken "):
            line = p.stdout.readline()
            assert line, lines
            lines.append(line.rstrip("\n"))
        return lines

    def look():
        """What a program is told that starts now: dark is 1."""
        out = os.path.join(place.home, "look")
        is_(place.client("told", out).returncode, 0)
        with open(out) as f:
            return f.read().split()[0]

    as_user = {"user": place.uid, "group": place.gid, "extra_groups": []} if os.getuid() == 0 else {}
    with Running(place):
        both = [subprocess.Popen([place.steady, what], env={"HORIZON_SOCKET": place.at}, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 text=True, **as_user) for what in ("settings", "hears")]
        # A client that is told nothing would be waited for without end.
        late = threading.Timer(30, lambda: [p.kill() for p in both])
        late.start()
        try:
            one, other = both

            def again():
                one.stdin.write("\n")
                one.stdin.flush()
                return told(one), told(other)

            for p in both:
                is_(told(p), [f"file {file}", "taken 0 1 400 30 0 0"])
            write("look = light\nrepeat_delay = 250\nlok = 1\nglade.view = icons\n")
            is_(look(), "1")
            is_(again(), (["wrong 3 nothing is known of lok", "taken 1 0 250 30 0 1"], ["wrong 3 nothing is known of lok", "taken 0 0 250 30 0 1"]))
            is_(look(), "0")
            write("look = pink\nrepeat_interval = 60\n")
            is_(again()[0], ["wrong 1 look is light or dark", "taken 2 0 400 60 0 1"])
            # Nobody writes into this pipe: who opened it to read would stop the desktop.
            os.unlink(file)
            os.mkfifo(file)
            place.own(file)
            is_(again()[0], ["wrong 0 it is not an ordinary file", "taken 3 0 400 60 0 1"])
            is_(look(), "0")
            os.unlink(file)
            is_(again()[0], ["taken 4 1 400 30 0 0"])
            # More than a pipe holds at once.
            write("# a line of no use\n" * 50000 + "look = light\n")
            is_(again()[0], ["taken 5 0 400 30 0 0"])
        finally:
            late.cancel()
            both[0].stdin.close()
            codes = [both[0].wait(timeout=20)]
            # The other one would hear as long as the server is there.
            both[1].kill()
            both[1].wait()
            both[1].stdin.close()
            for p in both:
                p.stdout.close()
        is_(codes, [0])


class Disk:
    """A session whose disk does not answer for the user's settings as long as it is held, and programs that ask for them."""

    def __init__(self, place):
        self.place, self.asking = place, []
        place.as_the_system_does()
        there = place.home
        for name in (".config", "aurora"):
            there = os.path.join(there, name)
            place.make(there)
        self.file, self.when, self.log, library = os.path.join(there, "settings"), *(os.path.join(place.home, n) for n in ("when", "log", "slow.so"))
        how = ["-shared", "-fPIC", "-ldl"] if LINUX else ["-dynamiclib"]
        subprocess.run(["cc", "-O0", "-U_FORTIFY_SOURCE", "-o", library, os.path.join(ROOT, "tests", "server", "slow.c"), *how], check=True)
        self.env = {"LD_PRELOAD" if LINUX else "DYLD_INSERT_LIBRARIES": library, "SLOW": self.file, "SLOW_WHEN": self.when, "SLOW_LOG": self.log, "SLOW_IN": place.server}

    def __enter__(self):
        # Whoever waits without end for an answer is ended, and the row fails.
        self.late = threading.Timer(40, lambda: [p.kill() for p in self.asking])
        self.late.start()
        return self

    def __exit__(self, *_):
        self.late.cancel()
        self.answer()
        for p in self.asking:
            p.kill()
            p.wait()
            p.stdin.close()
            p.stdout.close()

    def write(self, text):
        """As the program does that writes them: the new file takes the place of the old one."""
        with open(self.file + ".new", "w") as f:
            f.write(text)
        self.place.own(self.file + ".new")
        os.replace(self.file + ".new", self.file)

    def hold(self):
        with open(self.when, "w"):
            pass

    def answer(self):
        if os.path.exists(self.when):
            os.unlink(self.when)

    def readers(self, number):
        """The processes that have opened the file, once there are so many."""
        limit = time.monotonic() + 10
        while True:
            try:
                with open(self.log) as f:
                    pids = [int(l) for l in f.read().split()]
            except FileNotFoundError:
                pids = []
            if len(pids) >= number or time.monotonic() > limit:
                is_(len(pids), number)
                return pids
            time.sleep(0.01)

    def asker(self):
        """A program that may ask. It was told what holds."""
        as_user = {"user": self.place.uid, "group": self.place.gid, "extra_groups": []} if os.getuid() == 0 else {}
        p = subprocess.Popen([self.place.steady, "settings"], env={"HORIZON_SOCKET": self.place.at}, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True, **as_user)
        self.asking.append(p)
        is_([p.stdout.readline() for _ in range(2)], [f"file {self.file}\n", "taken 0 1 400 30 0 0\n"])
        return p


class Release:
    """The disk answers before the server is ended, whatever became of the row: one that waits for it could not be ended."""

    def __init__(self, disk):
        self.disk = disk

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.disk.answer()


def order(p, what, lines=0):
    """One line for a program that may ask, and so many lines of its answer."""
    p.stdin.write(what + "\n")
    p.stdin.flush()
    return [p.stdout.readline().rstrip("\n") for _ in range(lines)]


def settings_slow_disk(place):
    """While the disk does not answer, another program is served. What was read holds once the disk answers, and not before."""
    out = os.path.join(place.home, "look")

    def look():
        try:
            is_(place.client("told", out).returncode, 0)
        except subprocess.TimeoutExpired:
            raise AssertionError("no program is served while the disk does not answer") from None
        with open(out) as f:
            return f.read().split()[0]

    with Disk(place) as disk, Running(place, disk.env), Release(disk):
        one = disk.asker()
        disk.write("look = light\n")
        disk.hold()
        order(one, "+")
        disk.readers(1)
        is_(look(), "1")
        disk.answer()
        is_(order(one, "-", 1), ["taken 1 0 400 30 0 0"])
        is_(look(), "0")


def settings_silent_disk(place):
    """A disk that never answers does not keep the user from working: another window opens, what is typed arrives, a picture is
    drawn, and the session can end."""
    scenario, began, shot = (os.path.join(place.home, n) for n in ("scenario", "began", "shot"))
    with open(scenario, "w") as f:
        f.write(f"limit 8000\nwait windows 1\nsave {began}\nwait windows 2\nsay opened\nhide 2\nwait windows 1\ntype still here\n"
                f"wait title still here\nsay typed\nresize 640 400 1\nwait size 640 400\nwait picture\nsave {shot}\nsay drawn\n")
    with Disk(place) as disk:
        p = subprocess.Popen(place.command(place.steady, "echo", scenario=scenario), env={"PATH": "/usr/bin:/bin", **disk.env}, cwd="/",
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        try:
            limit = time.monotonic() + 20
            while not os.path.exists(began):
                assert p.poll() is None and time.monotonic() < limit, "the first window does not come"
                time.sleep(0.02)
            one = disk.asker()
            disk.write("look = light\n")
            disk.hold()
            order(one, "+")
            disk.readers(1)
            as_user = {"user": place.uid, "group": place.gid, "extra_groups": []} if os.getuid() == 0 else {}
            other = subprocess.Popen([place.steady, "pattern", "1", "1"], env={"HORIZON_SOCKET": place.at}, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, text=True, **as_user)
            disk.asking.append(other)
            try:
                said = p.communicate(timeout=20)[0]
            except subprocess.TimeoutExpired:
                raise AssertionError("nothing goes on while the disk does not answer") from None
            is_((p.returncode, said), (0, "opened\ntyped\ndrawn\n"))
            assert os.path.exists(disk.when)
            with open(began) as a, open(shot) as b:
                assert a.read() != b.read(), "the screen is as it was"
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
            p.stdout.close()


def settings_owed(place):
    """Who asks while a reading is owed gets one that began later, however many ask: never what stood there before. So two at most
    are owed at any time."""
    with Disk(place) as disk, Running(place, disk.env), Release(disk):
        one, two, three = (disk.asker() for _ in range(3))
        disk.write("look = light\n")
        disk.hold()
        order(one, "+")
        disk.readers(1)
        disk.write("look = light\nrepeat_delay = 250\n")
        for p in (one, two, three):
            order(p, "+")
        # They have said it, and the server may hear it.
        time.sleep(0.3)
        disk.answer()
        is_([order(p, "-", 1) + order(p, "-", 1) for p in (one, two, three)],
            [["taken 1 0 400 30 0 0", "taken 2 0 250 30 0 0"], *[["taken 0 0 400 30 0 0", "taken 1 0 250 30 0 0"]] * 2])
        disk.readers(2)


def settings_reader_dies(place):
    """A reader that dies or cannot be started changes nothing, whoever asked is told, and the next one reads."""
    with Disk(place) as disk, Running(place, disk.env) as p, Release(disk):
        one = disk.asker()
        disk.write("look = light\n")
        disk.hold()
        order(one, "+")
        pid = disk.readers(1)[0]
        assert pid != p.pid, "the server reads the file itself"
        os.kill(pid, signal.SIGKILL)
        is_(order(one, "-", 2), ["wrong 0 the system could not read it", "taken 1 1 400 30 0 1"])
        disk.answer()
        is_(order(one, "", 1), ["taken 2 0 400 30 0 0"])
        # Without the program there is no reader either, and that is said.
        os.unlink(place.server)
        disk.write("look = dark\n")
        is_(order(one, "", 2), ["wrong 0 no process can be started to read it", "taken 3 0 400 30 0 1"])


def settings_many_readings(place):
    """However often a program asks, nothing is left behind: the server may have 64 files open and is asked 200 times."""
    before = resource.getrlimit(resource.RLIMIT_NOFILE)
    with Disk(place) as disk:
        resource.setrlimit(resource.RLIMIT_NOFILE, (64, before[1]))
        running = Running(place)
        try:
            running.__enter__()
        finally:
            resource.setrlimit(resource.RLIMIT_NOFILE, before)
        try:
            one = disk.asker()
            for n in range(1, 201):
                disk.write(f"repeat_delay = {1000 + n}\n")
                is_(order(one, "", 1), [f"taken {n} 1 {1000 + n} 30 0 0"])
            # Each reader was fetched as well, but perhaps the last one.
            dead = [state for parent, state in processes() if parent == running.p.pid and "Z" in state]
            assert len(dead) <= 1, dead
        finally:
            running.__exit__()


def settings_reader_ends(place):
    """The session ends although the disk does not answer, at once, and its reader with it."""
    with Disk(place) as disk, Running(place, disk.env) as p, Release(disk):
        one = disk.asker()
        disk.write("look = light\n")
        disk.hold()
        order(one, "+")
        pid = disk.readers(1)[0]
        p.send_signal(signal.SIGTERM)
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            raise AssertionError("the session does not end while the disk does not answer") from None
        limit = time.monotonic() + 5
        while there(pid):
            assert time.monotonic() < limit, "the reader outlives the session"
            time.sleep(0.02)
        assert os.path.exists(disk.when)


def private(place):
    """No other program of the user can look into the server: the system shows such a process as root's."""
    place.as_the_system_does()
    with Running(place) as p:
        is_(os.stat(f"/proc/{p.pid}/mem").st_uid, 0)


def ids(text):
    said = dict(l.split(":", 1) for l in text.splitlines() if ":" in l)
    return [said[k].split() for k in ("Uid", "Gid")] + [sorted(map(int, said["Groups"].split()))]


def drop(place):
    """The server and its program are the user's in every way, and what they make is too."""
    want = [[str(USER)] * 4, [str(OWN)] * 4, sorted([OWN, *MORE])]
    with Running(place) as p:
        with open(f"/proc/{p.pid}/status") as f:
            is_(ids(f.read()), want)
        own = os.path.dirname(place.at)
        for path, mode in ((place.mine, 0o700), (own, 0o700), (os.path.join(own, "mem"), 0o700), (place.at, None)):
            s = os.lstat(path)
            is_((path, s.st_uid, s.st_gid), (path, USER, OWN))
            assert mode is None or stat.S_IMODE(s.st_mode) == mode, (path, oct(s.st_mode))
        # Its pool's file is the user's, or the client could not open it.
        is_(place.client("titles", "1").stdout, "titles 1\n")
    status, out, err = place.play("/bin/cat", "/proc/self/status")
    is_((status, err, ids(out)), (0, "", want))
    status, out, err = place.play("/bin/cat", "/etc/shadow")
    assert status == 0 and out == "" and "denied" in err, (status, out, err)


def knock(at, uid):
    """Connects as this user, but past the directory that is closed to it. Gives whether the server answers what it says."""
    child = os.fork()
    if child == 0:
        answer = 3
        try:
            if uid:
                os.setresuid(0, uid, 0)
                # Root's way through directories, with the other user's name on the connection.
                ctypes.CDLL(None).setfsuid(0)
            s = socket.socket(socket.AF_UNIX)
            s.settimeout(10)
            s.connect(at)
            # A size no message has: whoever is served is told of the fault.
            s.sendall(b"\1\2\3\4")
            answer = 1 if s.recv(100) else 0
        except (BrokenPipeError, ConnectionResetError):
            answer = 0
        finally:
            os._exit(answer)
    said = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
    assert said in (0, 1), f"the knock as {uid} failed"
    return bool(said)


def peers(place):
    """Only the user is served: not root, and nobody else."""
    with Running(place):
        is_([(u, knock(place.at, u)) for u in (0, OTHER, USER)], [(0, False), (OTHER, False), (USER, True)])


def unsupported(place):
    """This system cannot change a process's user as a whole, so there is no session, and no program of root's."""
    is_(place.play("/bin/echo", "started", name="root"), (1, "", "horizon-headless: cannot become root: unsupported\n"))
    is_(os.path.exists(os.path.join(place.run, "0", "horizon")), False)


COMMON = [("session.names", names), ("session.environment", environment), ("session.inherit", inherit), ("session.link", link),
          ("session.whole", whole), ("session.settings", settings), ("session.settings-again", settings_again),
          ("session.settings-slow-disk", settings_slow_disk), ("session.settings-silent-disk", settings_silent_disk),
          ("session.settings-owed", settings_owed), ("session.settings-reader-dies", settings_reader_dies),
          ("session.settings-many-readings", settings_many_readings), ("session.settings-reader-ends", settings_reader_ends), *([("session.private", private)] if LINUX else [])]
AS_ROOT = [*COMMON, ("session.drop", drop), ("session.peers", peers)] if LINUX else [("session.unsupported", unsupported)]

# A mistake in a file of the server, and the row that must find it. What only root's rows can find is tried with --root.
PLANTS = [
    ("start/start.lu", 'process.set_ids(s.uid, s.gid, s.groups) else |e| return "cannot become {s.name}: {e}"', "", "session.drop"),
    ("start/start.lu", "s.gid, s.groups)", "s.gid, [s.gid])", "session.drop"),
    ("start/start.lu", "fs.set_file_owner(mut held, s.uid, s.gid)", "fs.set_file_owner(mut held, 0, 0)", "session.drop"),
    ("conn/conn.lu", "if who.uid != d.uid {", "if who.uid != d.uid && who.uid != 0 {", "session.peers"),
    ("conn/conn.lu", "if who.uid != d.uid {", "if who.uid == 0 {", "session.peers"),
    ("start/start.lu", 'process.core_off() else |e| return "core files cannot be turned off: {e}"', "", "session.private"),
    ("start/start.lu", "let wrong = store.unfit(at, s.uid, 0o077)", 'let wrong = ""', "session.link"),
    ("conn/conn.lu", 'if store.unfit(d, env.euid() else -1, 0o022) != ""', "if false", "session.link"),
    ("start/start.lu", "env.unset(name) else |_| {}", "", "session.environment"),
    ("start/start.lu", "for n in 3..1024 { shut(n) }", "", "session.inherit"),
    ("start/start.lu", "let _mask = env.umask(0o022) else |_| 0", "", "session.environment"),
    # Only Linux has the list that this leaves unread.
    *([("start/start.lu", '"/proc/self/environ"', '"/proc/self/nothing"', "session.environment")] if LINUX else []),
    ("headless.lu", "if !look_decided { look = holds.look }", "look = holds.look", "session.settings"),
    ("headless.lu", "scale = [wishes.set.num, wishes.set.den]", "scale = [1, 1]", "session.settings"),
    ("headless.lu", 'say("settings: {chosen}: {settings.said(what)}")', "", "session.settings"),
    ("settings/settings.lu", 'if value.starts_with("/") then copy value else fs.join(home, value)', "copy value", "session.settings"),
    ("settings/settings.lu", "if !fs.is_file(file) {", "if false {", "session.settings"),
    ("headless.lu", "            start.read_settings(mut reader, mut d, mut holds)\n", "", "session.settings-again"),
    ("start/reader.lu", "    holds.look = now.look\n", "", "session.settings-again"),
    *[("start/reader.lu", "    if !begin(mut r, mut d) {\n", "    if r.program != \"\" {\n        weigh(r, mut d, settings.fetch(r.file), mut holds)\n    } else if !begin(mut r, mut d) {\n", row)
      for row in ("session.settings-slow-disk", "session.settings-silent-disk")],
    ("start/reader.lu", "if r.pipe >= 0 || !talk", "if !talk", "session.settings-owed"),
    ("settings/settings.lu", "    if end < 0 then return failed(LOST)\n", "    if end < 0 then return Found { why: \"\", is_there: false, text: \"\" }\n", "session.settings-reader-dies"),
    ("start/reader.lu", "    fs.close(take from) else |_| {}\n", "", "session.settings-many-readings"),
    ("start/reader.lu", "    process.kill(mut child) else |_| {}\n", "", "session.settings-reader-ends"),
    ("headless.lu", "if is_session { start.offer_settings(mut d, chosen, look_decided, holds, wishes) }", "", "session.settings-again"),
]


def run(rows, programs, uid, gid):
    bad = {}
    for name, row in rows:
        place = Place(uid, gid, programs)
        try:
            row(place)
        except (AssertionError, OSError, subprocess.SubprocessError, LookupError, ValueError) as e:
            bad[name] = repr(e)
        finally:
            shutil.rmtree(place.dir)
    return bad


def programs(tree, tier):
    return [os.path.join(tree, "target", tier, n) for n in ("horizon-headless", "horizon-steady")]


def plants(root, uid, gid):
    missed = 0
    rows = dict(AS_ROOT if root else COMMON)
    only_root = {"session.drop", "session.peers"}
    for path, right, wrong, row in PLANTS:
        if row not in rows or root != (row in only_root):
            continue
        with tempfile.TemporaryDirectory(prefix="hz-plant-") as tree:
            for d in ("server", "gen", "tools"):
                shutil.copytree(os.path.join(ROOT, d), os.path.join(tree, d), symlinks=True)
            os.symlink(os.path.join(ROOT, ".wolf-bin"), os.path.join(tree, ".wolf-bin"))
            shutil.copy(os.path.join(ROOT, "wolf-toolchain.toml"), tree)
            at = os.path.join(tree, "server", path)
            with open(at) as f:
                text = f.read()
            assert text.count(right) == 1, f"{path}: {right!r} stands there {text.count(right)} times"
            with open(at, "w") as f:
                f.write(text.replace(right, wrong))
            # Warnings are let pass: a mistake may leave a name unused.
            made = subprocess.run(["sh", "-euc", '. tools/lib-toolchain.sh; mkdir -p target/native; for p in headless steady; do "$WOLF" build server/$p.lu -o target/native/horizon-$p; done'],
                                  cwd=tree, env={**os.environ, "HORIZON_ROOT": tree}, capture_output=True, text=True)
            assert made.returncode == 0, made.stdout + made.stderr
            found = run([(row, rows[row])], programs(tree, "native"), uid, gid)
        print(f"{'PASS' if found else 'FAIL'} mistake for {row}: " + (wrong or f"without {right[:50]}"), flush=True)
        missed += not found
    return missed


def main():
    root = "--root" in ARGS
    if root != (os.getuid() == 0):
        sys.exit("session.py: --root is for root, and root needs it")
    uid, gid = (USER, OWN) if root and LINUX else (os.getuid(), os.getgid())
    rows = AS_ROOT if root else COMMON
    bad = run(rows, programs(ROOT, TIER), uid, gid)
    for name, _ in rows:
        print((f"FAIL {name}: {bad[name]}" if name in bad else f"PASS {name}") + (" (as root)" if root else ""), flush=True)
    missed = plants(root, uid, gid) if "--plants" in ARGS and not bad else 0
    sys.exit(1 if bad or missed else 0)


if __name__ == "__main__":
    main()
