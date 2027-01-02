"""The headless server as a process of its own, in real time: that it sleeps when nothing happens, that it does not grow, and
that it ends when it should. Run by tools/server-test after a build.

    real.py [--release|--static]
"""
import contextlib
import importlib.util
import os
import re
import shutil
import shlex
import signal
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import memory

TIER = {"--release": "release", "--static": "static"}.get(sys.argv[1] if len(sys.argv) == 2 else "", "native")
SERVER = os.path.join(ROOT, "target", TIER, "horizon-headless")
STEADY = os.path.join(ROOT, "target", TIER, "horizon-steady")
BAR = os.path.join(ROOT, "target", TIER, "horizon-bar")
MANAGER = os.path.join(ROOT, "target", TIER, "horizon-manager")


class Server:
    def __init__(self, *program):
        self.dir = tempfile.mkdtemp(prefix="hz-")
        self.path = os.path.join(self.dir, "display-1")
        env = {"PATH": os.environ["PATH"], "HOME": self.dir}
        self.process = subprocess.Popen([SERVER, self.dir, *(["--", *program] if program else [])], env=env,
                                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.clients = []

    def __enter__(self):
        limit = time.monotonic() + 20
        while not os.path.exists(self.path) and self.process.poll() is None:
            assert time.monotonic() < limit, "the server does not listen"
            time.sleep(0.02)
        return self

    def __exit__(self, *_):
        for one in [*self.clients, self.process]:
            if one.poll() is None:
                one.kill()
            one.wait()
        shutil.rmtree(self.dir, ignore_errors=True)

    def client(self, *args):
        one = subprocess.Popen([STEADY, *args], env={"HORIZON_SOCKET": self.path}, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.clients.append(one)
        return one

    def run(self, *args):
        out, _ = self.client(*args).communicate(timeout=120)
        assert out.decode() == f"{args[0]} {args[1]}\n", out

    def size(self):
        """What the server holds, in KiB."""
        return memory.size(self.process.pid)

    def end(self, how=signal.SIGTERM):
        self.process.send_signal(how)
        out, _ = self.process.communicate(timeout=20)
        return self.process.returncode, out.decode()


def woke(text):
    return int(re.search(r"woke (\d+) times", text).group(1))


def ends():
    for how in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT):
        with Server() as s:
            holder = s.client("hold")
            wait_for_windows(s, 1)
            code, _ = s.end(how)
            assert code == 0, (how, code)
            assert os.listdir(s.dir) == ["mem"] and os.listdir(os.path.join(s.dir, "mem")) == [], os.listdir(s.dir)
            holder.stdin.close()
            holder.wait(timeout=20)


def ends_with_its_program():
    with Server("/bin/sh", "-c", 'test -S "$HORIZON_SOCKET" && sleep 0.3') as s:
        out, _ = s.process.communicate(timeout=20)
        assert s.process.returncode == 0 and b"woke" in out, out
        assert not os.path.exists(s.path)
    with Server("/nonexistent/program") as s:
        out, _ = s.process.communicate(timeout=20)
        assert s.process.returncode == 1 and b"cannot start" in out, out


def wait_for_windows(s, count):
    """A client that holds its window has had a frame; then its sockets are quiet. Half a second is far more than that takes."""
    time.sleep(0.5 + count * 0.1)
    assert all(one.poll() is None for one in s.clients), "a client ended early"


def sleeps():
    """Ten windows on the screen and nothing happening: five seconds more add not one wake."""
    count = []
    for seconds in (0, 5):
        with Server() as s:
            for _ in range(10):
                s.client("hold")
                time.sleep(0.2)
            wait_for_windows(s, 10)
            time.sleep(seconds)
            count.append(woke(s.end()[1]))
    # The clients' own timing may join or split a few wakes, but nothing that comes with time passing: a timer of even one
    # second would add five, a frame clock 250.
    assert abs(count[1] - count[0]) <= 4, count
    print(f"     woke {count[0]} times, and {count[1]} with five seconds more")


def does_not_grow():
    with Server() as s:
        # First to the high-water mark, then ten times as much.
        s.run("lives", "200")
        s.run("titles", "20000")
        s.run("commits", "5000")
        # It takes what it needs in the first parts, on one Mac as late as in the twelfth: eight are not counted.
        # Half of the others lie 2,000 clients, 200,000 titles and 100,000 commits after the other half.
        sizes = []
        for part in range(24):
            s.run("lives", "250")
            s.run("titles", "25000")
            s.run("commits", "12500")
            if part >= 8:
                sizes.append(s.size())
        print("     " + " ".join(map(str, sizes)) + f" KiB, grown by {memory.grown(sizes):.0f}")
        assert memory.grown(sizes) < 512, sizes


def play(name, *program, text=None, screen="1280x800", shell=None, more=()):
    """A scenario against the server with a program. Gives the exit status, the standard output and the last line of the other."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        path = os.path.join(ROOT, "tests", "server", "scenarios", name)
        if text is not None:
            path = os.path.join(there, "scenario")
            with open(path, "w") as f:
                f.write(text)
        # Into files and not pipes: a program that outlives the server would keep a pipe open.
        with open(os.path.join(there, "said"), "w+") as said, open(os.path.join(there, "told"), "w+") as told_:
            code = subprocess.run([SERVER, "--scenario", path, "--screen", screen, *more, *(["--shell", shell] if shell else []), there, *(["--", *program] if program else [])],
                                  env={"PATH": os.environ["PATH"], "HOME": there}, stdin=subprocess.DEVNULL, stdout=said, stderr=told_, timeout=60).returncode
            for f in (said, told_):
                f.seek(0)
            out, err = said.read(), told_.read()
        assert not os.path.exists(os.path.join(there, "display-1")), "the socket is left behind"
    told = [l for l in err.splitlines() if "woke" not in l]
    return code, out, told[-1] if told else ""


def scale():
    """A screen has the scale that is asked for, each program is told, and the pixels stay the program's own."""
    def start(*args, program=()):
        with tempfile.TemporaryDirectory(prefix="hz-") as there:
            done = subprocess.run([SERVER, *args, there, "--", STEADY, *program], env={"PATH": os.environ["PATH"], "HOME": there},
                                  stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        return done.returncode, done.stdout
    # A window's frame is 853 by 533. Its border of two points is 2, 4 or 3 pixels wide on each side, at most an eighth of 800, and
    # its strip of 40 points is 40, 80 or 60 high, at most a third of 800. The buttons ask for no more than two thirds of 1280.
    told = "screen 1280x800 at {0}, window {1} at {0}\n"
    assert start(program=["scale"]) == (0, told.format("1/1", "849x489"))
    for much, size in (("2/1", "845x445"), ("3/2", "847x467"), ("1024/1", "853x67")):
        got = start("--scale", much, program=["scale"])
        assert got == (0, told.format(much, size)), got
    # Before the size of the screen or after it.
    for args in (("--screen", "300x200", "--scale", "5/4"), ("--scale", "5/4", "--screen", "300x200")):
        assert start(*args, program=["scale"])[1].startswith("screen 300x200 at 5/4, "), args
    for wrong in ("2", "0/1", "1/0", "1025/1", "1/1025", "-2/1", "2/1/1", "two/1", "/", ""):
        assert start("--scale", wrong, program=["scale"]) == (2, ""), wrong
    # A program that draws the size it is asked for, at both scales: only what is the server's own is larger. At 2/1 the strip would be
    # 80 high and is a third of 120, and of the buttons the third has no room.
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        for much, more, window in (("1/1", "", "27 62 106 36"), ("2/1", " scale 2 1", "27 64 106 32")):
            at = os.path.join(there, "screen")
            assert play("", STEADY, "pattern", "glass", "3", screen="160x120", more=["--scale", much], text=f"wait windows 1\nscreen 5 110\nsave {at}\n") == (0, "", ""), much
            compare({"screen": f"window {window} glass 3 focused\ncursor arrow 5 110\n"}, there, more)


def look():
    """Two programs paint what the desktop's look is, from the start and at a change."""
    both = ["/bin/sh", "-c", f"{STEADY} look & exec {STEADY} look"]
    ink = {"dark": "202020", "light": "e0e0e0"}
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        def at(name):
            return os.path.join(there, name)
        for first, then in (("dark", "light"), ("light", "dark")):
            code, out, last = play("", *both, screen="300x200", more=["--look", first], text=f"""
wait windows 2
pause 500
save {at("first")}
look {then}
pause 1000
save {at("then")}
look {first}
pause 1000
save {at("again")}
""")
            assert (code, out, last) == (0, "", ""), (code, out, last)
            for name, one, other in (("first", first, then), ("then", then, first), ("again", first, then)):
                with open(at(name)) as f:
                    seen = f.read()
                assert ink[one] in seen and ink[other] not in seen, (first, name)
    for wrong in ("", "Light", "grey"):
        done = subprocess.run([SERVER, "--look", wrong, "/nowhere"], capture_output=True, text=True, timeout=30)
        assert (done.returncode, done.stdout) == (2, ""), wrong


def theme():
    """The server and its programs have one theme, from one copy of the user's file, and change in one frame."""
    mine = "[dark]\nstrip = #112233\nring = #445566\n[light]\nstrip = #99aabb\n[window]\nborder = 5\n"
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        def at(name):
            return os.path.join(there, name)

        def seen(name):
            with open(at(name)) as f:
                return f.read()
        os.mkdir(at("home"))
        file, pipe = at("home/theme.conf"), at("home/pipe")
        os.mkfifo(pipe)
        with open(file, "w") as f:
            f.write(mine)
        # The second program starts after the file was spoiled, and is told of the same theme as the first.
        late = f"{STEADY} told {at('one')}; echo '[dark' > {file}; {STEADY} told {at('two')}; exec {STEADY} look"
        code, out, last = play("", "/bin/sh", "-c", late, screen="300x200", more=["--theme", file], text=f"""
wait windows 1
pause 300
save {at("mine")}
theme reload
save {at("still")}
theme {pipe}
save {at("pipe")}
look light
pause 300
save {at("light")}
""")
        assert (code, out) == (0, ""), (code, out, last)
        assert last == f"horizon-headless: theme: {pipe}: it is not an ordinary file", last
        # One path, one number, and what was there is the file as it was.
        for name in ("one", "two"):
            first, path, rest = seen(name).split("\n", 2)
            assert first == "1 1" and path.endswith("/theme/1.conf") and path != file, (name, first, path)
            assert rest == mine, (name, rest)
        assert seen("one") == seen("two")
        dark = seen("mine")
        assert "112233" in dark and "445566" in dark and "181825" not in dark and "202020" in dark
        assert seen("still") == dark and seen("pipe") == dark
        light = seen("light")
        assert "99aabb" in light and "112233" not in light and "e0e0e0" in light and "202020" not in light
        # Its border is five pixels, above and below, and between them at the sides of a strip of 40 that has nothing of the program.
        assert sum("445566" in row and "202020" not in row for row in dark.split("\n")) == 50
        code, out, last = play("", STEADY, "look", screen="300x200", more=["--theme", at("none")], text=f"wait windows 1\nsave {at('usual')}\n")
        assert (code, last) == (0, f"horizon-headless: theme: {at('none')}: there is no such file"), last
        assert "181825" in seen("usual")


def scenario():
    got = play("hands", STEADY, "echo")
    assert got == (0, "typed\nresized\nended\n", ""), got
    got = play("close", STEADY, "echo")
    assert got == (0, "", ""), got


def scenario_alone():
    """A scenario needs no program: it begins at once, and not with the first thing that happens. Neither does an empty one wait."""
    for text, said in (("say alone\nsay over\n", "alone\nover\n"), ("# nothing\n", "")):
        got = play("", text=text)
        assert got == (0, said, ""), got


def scenario_fails():
    got = play("late", STEADY, "echo")
    assert got == (1, "", "horizon-headless: scenario: line 5: it is abc"), got
    got = play("", "/bin/sh", "-c", "exit 7", text="wait windows 1\n".replace("wait", "limit 300\nwait", 1))
    assert got == (1, "", "horizon-headless: scenario: line 2: there are 0, and the program ended with 7"), got
    # A program that stands still after the first press on the control in its strip. Its number is written down, so that it can be ended here.
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        number = os.path.join(there, "pid")
        got = play("", STEADY, "stuck", "glass", "3", number, text="wait windows 1\nwait answered\nlimit 300\npoint 120 16\nclick left\nwait answered\n")
        ended_here(number)
    assert got == (1, "", "horizon-headless: scenario: line 6: it has not answered yet"), got
    # A mistake is found before anything is started.
    got = play("", "/bin/sh", "-c", "echo started", text="wait windows 1\nwiat windows 2\n")
    assert got == (2, "", "horizon-headless: scenario: line 2 is no step: wiat windows 2"), got
    got = play("not-there")
    assert got[0] == 2 and "not-there" in got[2], got


def deep():
    """A directory whose pools could not be named: the server says so and does not start."""
    with tempfile.TemporaryDirectory(prefix="hz-", dir="/tmp") as there:
        path = os.path.join(there, "d" * (72 - len(there) - 1))
        done = subprocess.run([SERVER, path, "--", "/bin/echo", "started"], env={}, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
        assert (done.returncode, done.stdout) == (1, "") and "too long" in done.stderr and done.stderr.count("\n") == 1, done
        assert os.listdir(there) == [], "something is left behind"


def compare(scenes, there, more="", screen="160 120", kind=None):
    """Every saved screen against what draw.py draws of the scene with its name."""
    kind = f" strip round{more}" if kind is None else kind
    spec = importlib.util.spec_from_file_location("draw", os.path.join(ROOT, "tests", "server", "draw.py"))
    draw = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(draw)
    bad = []
    for name, scene in scenes.items():
        with open(os.path.join(there, name)) as f:
            got = f.read()
        if got != draw.text(draw.draw(f"screen {screen}{kind}\n{scene}")):
            bad.append(name)
    assert not bad, f"not as drawn: {', '.join(bad)}"


def pictures():
    """The program's own screen, saved by a scenario, against what draw.py draws of the same scene: a window where it opens,
    held with Super and the left button, while it is dragged, where it is dropped, in another size, and under a second one."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        def at(name):
            return os.path.join(there, name)
        code, out, last = play("", STEADY, "pattern", "glass", "3", screen="160x120", text=f"""
wait windows 1
screen 100 90
save {at("opened")}
down super
press left
save {at("held")}
move 35 -40
save {at("dragged")}
release left
up super
save {at("dropped")}
resize 50 40
wait size 50 40
save {at("resized")}
key super+enter
wait windows 2
screen 30 112
save {at("covered")}
""")
        assert (code, out, last) == (0, "", ""), (code, out, last)
        # In the middle of the screen a frame of two thirds of its height, and of 110, which its buttons need, for 106 is less. The
        # strip is 40 high and has no room for a title. In the smaller size the content is narrower than its buttons.
        scenes = {
            "opened": "window 27 62 106 36 glass 3 focused\ncursor arrow 100 90\n",
            "held": "window 27 62 106 36 glass 3 focused\ncursor move 100 90\n",
            "dragged": "window 62 22 106 36 glass 3 focused\ncursor move 135 50\n",
            "dropped": "window 62 22 106 36 glass 3 focused\ncursor arrow 135 50\n",
            "resized": "window 62 22 50 40 glass 3 focused\ncursor arrow 135 50\n",
            "covered": "window 62 22 50 40 glass 3\nwindow 27 62 106 36 glass 3 focused\ncursor arrow 30 112\n",
        }
        compare(scenes, there)


def window_switch():
    """Two connected programs: cycle, cancel, and keep a selection, checking the whole screen."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        def at(name):
            return os.path.join(there, name)

        code, out, last = play("", STEADY, "pattern", "glass", "3", screen="160x120", text=f"""
wait windows 1
screen 100 90
down super
press left
move 35 -40
release left
up super
resize 50 40
wait size 50 40
key super+enter
wait windows 2
screen 30 112
save {at('before')}
down super
key tab
save {at('next')}
key shift+tab
save {at('previous')}
key tab
key escape
save {at('escaped')}
key tab
up super
save {at('kept')}
key super+tab
save {at('back')}
""")
        assert (code, out, last) == (0, "", ""), (code, out, last)
        lower = "window 62 22 50 40 glass 3"
        upper = "window 27 62 106 36 glass 3"
        cursor = "cursor arrow 30 112\n"
        before = f"{lower}\n{upper} focused\n{cursor}"
        after = f"{upper}\n{lower} focused\n{cursor}"
        compare({"before": before, "next": after, "previous": before,
                 "escaped": before, "kept": after, "back": before}, there)


def save_is_lean():
    """A saved screen is as large as its text, and what the server needs on the way is given back row by row."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        steps, saved = os.path.join(there, "steps"), os.path.join(there, "saved")
        with open(steps, "w") as f:
            f.write(f"wait windows 1\nsave {saved}\n")
        p = subprocess.Popen([SERVER, "--scenario", steps, "--screen", "480x300", there, "--", STEADY, "pattern", "tiles", "3"],
                             env={"PATH": os.environ["PATH"], "HOME": there}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _, status, used = os.wait4(p.pid, 0)
        p.returncode = os.waitstatus_to_exitcode(status)
        with open(saved) as f:
            lines = f.read().splitlines()
        assert (p.returncode, lines[0], len(lines)) == (0, "px 480 300", 301), (p.returncode, lines[:1], len(lines))
        most = used.ru_maxrss // (1024 if sys.platform == "darwin" else 1)
        print(f"     {most} KiB at the most")
        assert most < 65536, f"{most} KiB"


def strip():
    """A real window is moved by its strip and closed by its button; the program is told of neither press."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        def at(name):
            return os.path.join(there, name)
        code, out, last = play("", STEADY, "echo", screen="320x240", text=f"""
wait windows 1
screen 250 60
press left
move 20 10
release left
save {at("moved")}
screen 85 72
click left
wait exit 4
""")
        assert (code, out, last) == (0, "", ""), (code, out, last)
        with open(at("moved")) as f:
            rows = f.read().split("\n")[1:]
        # The frame of 213 by 160 opened at 53, 40, and is at 73, 50 now: nothing of its border's colour is beyond that on any side.
        whole = [[colour for run in row.split() for colour in [run.split("*")[-1]] * (int(run.split("*")[0]) if "*" in run else 1)] for row in rows if row]
        lit = [(x, y) for y, row in enumerate(whole) for x, colour in enumerate(row) if colour == "5294e2"]
        sides = [side(at[n] for at in lit) for n in (0, 1) for side in (min, max)]
        assert sides == [73, 285, 50, 209], sides


def own():
    """A real window that draws its own strip: a press in its control is the program's until the release, also over the box and
    beside the window; the rest of the strip moves it, and the server's button closes it."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        def at(name):
            return os.path.join(there, name)
        code, out, last = play("", STEADY, "tabs", "tiles", "3", screen="240x160", text=f"""
wait windows 1
screen 160 45
press left
wait title pressed
screen 60 40
screen 20 45
release left
wait title let go at -22 16
save {at("there")}
screen 185 45
press left
move -20 5
release left
save {at("moved")}
screen 42 54
click left
wait exit 4
""")
        assert (code, out, last) == (0, "", ""), (code, out, last)
        compare({
            "there": "window 42 29 156 102 tiles 3 focused own\ncursor arrow 20 45\n",
            "moved": "window 22 34 156 102 tiles 3 focused own\ncursor arrow 165 50\n",
        }, there, screen="240 160")


def command_of(pid):
    """What the process of this number runs, or nothing if there is none: a number may be another's by now."""
    if os.path.exists("/proc/self/cmdline"):
        with contextlib.suppress(OSError):
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                return f.read().decode(errors="replace")
        return ""
    return subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout


def ended_here(path):
    """End the program whose process number is in this file. False if it was gone already."""
    if not os.path.exists(path):
        return False
    with open(path) as f:
        pid = int(f.read())
    if "horizon-steady" not in command_of(pid):
        return False
    os.kill(pid, signal.SIGKILL)
    return True


def large():
    """A window that covers a very large screen and goes back. One whose own memory is too small for that says so."""
    text = "limit 30000\nwait windows 1\nkey super+f\nwait size 3840 2160\nkey super+f\nwait size 2556 1396\n"
    got = play("", STEADY, "look", str(3840 * 2160 * 4), screen="3840x2160", text=text)
    assert got == (0, "", ""), got
    got = play("", STEADY, "look", screen="3840x2160", text=text.replace("30000", "3000"))
    assert got[0] == 1 and got[1] == "look: 2556 by 1396 is more than 4194304 bytes\n" and "ended with 3" in got[2], got


def fill():
    """A real window fills the room by its third button and covers the screen by the chord, each time in one step, and goes back both
    ways. Then one that asks for the whole screen itself, and one whose program has stopped: its frame does not wait for it."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        def at(name):
            return os.path.join(there, name)
        got = play("", STEADY, "pattern", "tiles", "3", screen="320x200", text=f"""
wait windows 1
wait size 209 89
screen 115 55
click left
wait size 316 156
save {at("fills")}
key super+f
wait size 320 200
save {at("covers")}
key super+f
wait size 316 156
save {at("fills-again")}
screen 62 22
click left
wait size 209 89
save {at("back")}
""")
        assert got == (0, "", ""), got
        got = play("", STEADY, "covers", "tiles", "4", screen="320x200", text=f"""
wait windows 1
wait size 320 200
save {at("asked")}
""")
        assert got == (0, "", ""), got
        try:
            got = play("", STEADY, "stuck", "tiles", "3", at("pid"), screen="320x200", text=f"""
wait windows 1
screen 170 50
click left
screen 115 55
click left
pause 700
save {at("waits")}
""")
        finally:
            ended_here(at("pid"))
        assert got[:2] == (0, ""), got
        fills = "window 2 42 316 156 tiles 3 focused\ncursor arrow "
        compare({"fills": fills + "115 55\n", "covers": "window 0 0 320 200 tiles 3 focused covers\ncursor arrow 115 55\n",
                 "fills-again": fills + "115 55\n", "back": "window 55 75 209 89 tiles 3 focused\ncursor arrow 62 22\n",
                 "asked": "window 0 0 320 200 tiles 4 focused covers\ncursor arrow 160 100\n",
                 "waits": "window 2 2 209 129 tiles 3 focused own in 316 196\ncursor arrow 115 55\n"}, there, screen="320 200")


def title_double_click():
    """The title and third button fill and restore the same whole pictures."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        def at(name):
            return os.path.join(there, name)

        text = f"""
limit 1200
wait windows 1
wait size 209 89
screen 180 55
click left
click left
wait size 316 156
save {at('from-title')}
screen 62 22
click left
wait size 209 89
screen 180 55
save {at('from-button-back')}
screen 115 55
click left
wait size 316 156
screen 180 55
save {at('from-button')}
screen 180 22
click left
click left
wait size 209 89
screen 180 55
save {at('from-title-back')}
"""
        got = play("", STEADY, "pattern", "tiles", "3", screen="320x200", text=text)
        assert got == (0, "", ""), got
        cursor = "cursor arrow 180 55\n"
        fills = "window 2 42 316 156 tiles 3 focused\n" + cursor
        back = "window 55 75 209 89 tiles 3 focused\n" + cursor
        compare({"from-title": fills, "from-button": fills, "from-button-back": back,
                 "from-title-back": back}, there, screen="320 200")


def pull():
    """A real window by its corner, larger and smaller, and one whose program has stopped: its frame is at the hand all the same, and
    what the old picture does not reach has the window's own colour."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        def at(name):
            return os.path.join(there, name)
        got = play("", STEADY, "pattern", "tiles", "3", screen="320x200", text=f"""
wait windows 1
screen 265 165
press left
move 20 10
wait size 229 99
save {at("larger")}
move -50 -30
wait size 179 69
release left
save {at("smaller")}
""")
        assert got == (0, "", ""), got
        try:
            got = play("", STEADY, "stuck", "tiles", "3", at("pid"), screen="320x200", text=f"""
wait windows 1
screen 170 50
click left
screen 265 165
press left
move -30 -20
save {at("cut")}
move 60 40
save {at("free")}
release left
pause 300
save {at("stays")}
""")
        finally:
            ended_here(at("pid"))
        assert got[:2] == (0, ""), got
        own = "window 55 35 209 129 tiles 3 focused own in "
        compare({"larger": "window 55 75 229 99 tiles 3 focused\ncursor resize_falling 285 175\n",
                 "smaller": "window 55 75 179 69 tiles 3 focused\ncursor resize_falling 235 145\n",
                 "cut": own + "179 109\ncursor resize_falling 235 145\n", "free": own + "239 149\ncursor resize_falling 295 185\n",
                 "stays": own + "239 149\ncursor resize_falling 295 185\n"}, there, screen="320 200")


def letters():
    """The title of a real window has the letters of the desktop's font, at 1/1, 3/2 and 2/1, dark and light, whole and cut at its end: every
    pixel is that of the second drawer. Where the file is missing or is no font, titles are as they always were, and the server says so once."""
    fonts = os.path.join(ROOT, "server", "glyph", "fonts")
    long = "Documents \u2014 photographs of the summer in the mountains, and what came after"
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        at = lambda name: os.path.join(there, name)
        shown = {"1/1": "152 92 596 156", "3/2": "153 113 594 134", "2/1": "154 134 592 112"}
        for scale, window in shown.items():
            for title in ("home", long):
                for look in ("dark", "light"):
                    got = play("", STEADY, "pattern", "tiles", "1", title, screen="900x300", more=["--scale", scale, "--fonts", fonts, "--look", look],
                               text=f"wait windows 1\nscreen 5 5\nsave {at('seen')}\n")
                    assert got == (0, "", ""), (scale, title, look, got)
                    of = (" light" if look == "light" else "") + " strip round" + ("" if scale == "1/1" else " scale " + scale.replace("/", " ")) + " letters"
                    compare({"seen": f"window {window} tiles 1 focused title {title}\ncursor arrow 5 5\n"}, there, screen="900 300", kind=of)
        os.makedirs(at("bad/inter"))
        with open(at("bad/inter/Inter-Regular.ttf"), "wb") as f, open(os.path.join(fonts, "inter", "Inter-Regular.ttf"), "rb") as good:
            f.write(good.read()[:200000])
        for where, why in ((at("none"), "not_found"), (at("bad"), "bad_font")):
            code, out, last = play("", STEADY, "pattern", "tiles", "1", "home", screen="900x300", more=["--fonts", where],
                                   text=f"wait windows 1\nscreen 5 5\nsave {at('seen')}\n")
            assert (code, out) == (0, "") and last == f"horizon-headless: titles have other letters: {where}/inter/Inter-Regular.ttf: {why}", (code, out, last)
            compare({"seen": f"window {shown['1/1']} tiles 1 focused title home\ncursor arrow 5 5\n"}, there, screen="900 300")


def drag():
    """Two files from the window of one real program to that of another, with a picture at the pointer; Escape on the way; and let
    go over the empty desk."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        seen = os.path.join(there, "seen")
        got = play("", "/bin/sh", "-c", f"{STEADY} drag one first {seen} & exec {STEADY} drag two then {seen}", screen="900x300", text=f"""
wait windows 2
wait title two
point 100 60
down super
press left
move 300 0
release left
up super
point 20 20 1
press left
wait title one
move 5 5
wait title one offered
point 30 30 2
wait title one left
wait drop copy
save {there}/over
release left
wait title two got /a /b c
point 20 20 1
wait title one gave 1
save {there}/dropped
press left
move 5 5
wait title one offered
key escape
wait title one gave 0
release left
press left
move 5 5
wait title one offered
screen 5 5
wait title one left
save {there}/edge
release left
wait title one gave 0
save {there}/nothing
""")
        assert got == (0, "", ""), got
        # Each is offered two thirds of the screen in its middle, the second 32 further; that one went 300 to the right by hand.
        one, two = "window 152 92 200 120 tiles 1", "window 484 124 200 120 tiles 2"
        got = "title two got /a /b c"
        compare({"over": f"{two} title two offered\n{one} focused title one left\ndragged 494 124 64 48 glass 5\ncursor copy 514 154\n",
                 "dropped": f"{two} {got}\n{one} focused title one gave 1\ncursor arrow 172 112\n",
                 "edge": f"{two} {got}\n{one} focused title one left\ndragged -15 -25 64 48 glass 5\ncursor no_drop 5 5\n",
                 "nothing": f"{two} {got}\n{one} focused title one gave 0\ncursor arrow 5 5\n"}, there, screen="900 300")


def drag_late():
    """The button comes up at once, before the other program has said that it takes files. One that says it 300 ms later gets them, though the
    hand has gone on; with one that never says it nothing comes of the drag."""
    for late, then in (("300", "wait title one gave 1\npoint 30 30 2\nwait title two got /a /b c"), ("-1", "wait title one gave 0")):
        with tempfile.TemporaryDirectory(prefix="hz-") as there:
            seen = os.path.join(there, "seen")
            got = play("", "/bin/sh", "-c", f"{STEADY} drag one first {seen} & exec {STEADY} drag two then {seen} {late}", screen="900x300", text=f"""
wait windows 2
wait title two
point 100 60
down super
press left
move 300 0
release left
up super
point 20 20 1
press left
wait title one
move 5 5
wait title one offered
point 30 30 2
release left
point 20 20 1
{then}
""")
            assert got == (0, "", ""), (late, got)


def side_strip():
    """Every frame of a strip drag across a second window, from press to placement, then back to the free size."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        def at(name):
            return os.path.join(there, name)
        got = play("", STEADY, "pattern", "tiles", "3", screen="320x200", more=["--look", "light"], text=f"""
wait windows 1
key super+enter
wait windows 2
screen 220 85
press left
save {at("held")}
screen 1 70
save {at("near")}
screen 0 70
save {at("left")}
screen 0 90
save {at("along")}
screen 1 90
save {at("away")}
screen 319 90
save {at("right")}
screen 0 90
save {at("across")}
release left
wait size 156 156
save {at("half")}
screen 128 20
press left
screen 211 75
wait size 209 89
release left
save {at("free")}
""")
        assert got == (0, "", ""), got
        behind = "window 55 75 209 89 tiles 3\n"
        scenes = {}
        for name, x, y, offer in [("held", 220, 85, ""), ("near", 1, 70, ""), ("left", 0, 70, " offer 0 0 160 200"),
                                  ("along", 0, 90, " offer 0 0 160 200"), ("away", 1, 90, ""), ("right", 319, 90, " offer 160 0 160 200"),
                                  ("across", 0, 90, " offer 0 0 160 200")]:
            scenes[name] = behind + f"window {x - 133} {y + 22} 209 89 tiles 3 focused{offer}\ncursor move {x} {y}\n"
        scenes["half"] = behind + "window 2 42 156 156 tiles 3 focused\ncursor resize_across 0 90\n"
        scenes["free"] = behind + "window 43 97 209 89 tiles 3 focused\ncursor arrow 211 75\n"
        compare(scenes, there, screen="320 200 light")


def side_super():
    """Cancel a Super drag on the right edge, then take that side from the same place."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        def at(name):
            return os.path.join(there, name)
        got = play("", STEADY, "pattern", "tiles", "4", screen="320x200", text=f"""
wait windows 1
screen 160 100
down super
press left
screen 319 96
save {at("offer")}
key escape
release left
up super
save {at("cancel")}
screen 160 100
down super
press left
screen 319 96
release left
up super
wait size 156 156
save {at("taken")}
""")
        assert got == (0, "", ""), got
        compare({"offer": "window 214 71 209 89 tiles 4 focused offer 160 0 160 200\ncursor move 319 96\n",
                 "cancel": "window 55 75 209 89 tiles 4 focused\ncursor arrow 319 96\n",
                 "taken": "window 162 42 156 156 tiles 4 focused\ncursor resize_across 319 96\n"}, there, screen="320 200")


def stuck():
    """A real program that stops at a press. After three seconds it is marked, so its own control moves the window, and its button
    ends it: the connection with its windows, and its process, which would not notice."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        def at(name):
            return os.path.join(there, name)
        try:
            got = play("", STEADY, "stuck", "tiles", "3", at("pid"), screen="240x160", text=f"""
wait windows 1
screen 160 45
press left
release left
pause 3300
press left
move -20 5
release left
save {at("moved")}
screen 42 54
click left
wait windows 0
wait exit 137
""")
        finally:
            stays = ended_here(at("pid"))
        assert (got, stays) == ((0, "", "horizon-headless: steady does not answer and is ended"), False), (got, stays)
        compare({"moved": "window 22 34 156 102 tiles 3 focused own hung\ncursor arrow 140 50\n"}, there, screen="240 160")


def stuck_later():
    """The same with a program that the user opened with the chord, and not the one that the server began with."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        where = os.path.join(there, "pid")
        try:
            got = play("", STEADY, "stuck", "tiles", "3", where, screen="240x160", text="""
wait windows 1
key super+enter
wait windows 2
screen 160 45
click left
pause 3300
key super+q
wait windows 1
pause 300
""")
        finally:
            stays = ended_here(where)
        assert (got, stays) == ((0, "", "horizon-headless: steady does not answer and is ended"), False), (got, stays)


def stuck_at_once():
    """A real program that has only just stopped, closed with Super right away. Its window is gone at once, and its process as soon as it
    has not answered in time: it would not notice that its connection is gone."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        where, begun = os.path.join(there, "pid"), time.monotonic()
        try:
            got = play("", STEADY, "stuck", "tiles", "3", where, screen="240x160", text=f"""
wait windows 1
screen 160 45
click left
pause 200
down super
screen 62 49
click left
up super
wait windows 0
save {os.path.join(there, "empty")}
wait exit 137
""")
        finally:
            stays = ended_here(where)
        assert (got, stays) == ((0, "", "horizon-headless: steady does not answer and is ended"), False), (got, stays)
        assert time.monotonic() - begun < 6
        compare({"empty": "cursor arrow 62 49\n"}, there, screen="240 160")


def stubborn():
    """A real program that answers but will not close: the plain press only asks, and Super and a press end it at once."""
    begun = time.monotonic()
    code, out, last = play("", STEADY, "stubborn", "tiles", "3", screen="240x160", text="""
wait windows 1
screen 62 49
click left
wait title asked 1
click left
wait title asked 2
wait windows 1
down super
click left
up super
wait windows 0
wait exit 0
""")
    assert (code, out, last) == (0, "", "horizon-headless: steady is ended"), (code, out, last)
    assert time.monotonic() - begun < 3


def menu():
    """A program's menu: a press opens it under the pointer, over the window's edge; a press on it is the program's; Super and the
    left button on the window close it and drag that; and a press beside it closes it and does nothing else."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        def at(name):
            return os.path.join(there, name)
        code, out, last = play("", STEADY, "menu", "glass", "3", screen="160x120", text=f"""
wait windows 1
screen 90 80
press left
release left
wait title open
save {at("open")}
screen 100 90
press left
release left
wait title chosen
screen 100 40
down super
press left
wait title gone
move 10 -5
release left
up super
save {at("dragged")}
screen 50 70
press left
release left
wait title open
save {at("again")}
screen 5 110
press left
release left
wait title gone
wait windows 1
save {at("closed")}
""")
        assert (code, out, last) == (0, "", ""), (code, out, last)
        window = "window 37 57 106 36 glass 3 focused\n"
        compare({
            "open": "window 27 62 106 36 glass 3 focused\npopup menu 1 63 18 50 30 glass 4\ncursor arrow 90 80\n",
            "dragged": window + "cursor arrow 110 35\n",
            "again": window + "popup menu 1 13 13 50 30 glass 4\ncursor arrow 50 70\n",
            "closed": window + "cursor arrow 5 110\n",
        }, there)


def shell():
    """A shell with a bar and a wallpaper, started by the server on a connection that may have panels: it is drawn, opens a menu,
    dies and is there again as before, with no window moved; and after the fourth end within a minute its strip is given back, and it is started
    again after a pause: two seconds, and twice as long after the next end."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        def at(name):
            return os.path.join(there, name)
        # The program ends when it is started with the server, and is a window when it is started by key: after the bar.
        once = ("/bin/sh", "-c", 'mkdir "$0" 2>/dev/null && exit 0; exec "$@"', at("once"), STEADY, "pattern", "glass", "3")
        again = "".join(f"""
screen 30 5
press right
release right
wait shell {n}
wait panels 2
screen 5 110
save {at(f"again-{n}")}
""" for n in (2, 3, 4))
        code, out, last = play("", *once, screen="160x120", shell=f"{BAR} tiles 5 12", text=f"""
wait shell 1
wait panels 2
wait exit 0
key super+enter
wait windows 1
screen 5 110
save {at("opened")}
screen 30 5
press left
release left
wait popups 1
save {at("menu")}
screen 5 110
press left
release left
wait popups 0
{again}
screen 30 5
press right
release right
wait panels 0
pause 200
screen 5 110
save {at("given-up")}
wait shell 5
wait panels 2
save {at("returned")}
screen 30 5
press right
release right
wait panels 0
pause 200
""")
        assert (code, out) == (0, ""), (code, out, last)
        assert last == "horizon-headless: the shell ended again and is started again in 4 s", last
        # In the room under the bar's 14: a frame of 110 by 70 at 25, 32, with a strip of 40.
        window = "window 27 74 106 26 glass 3 focused\n"
        panels = "panel background 0 0 160 120 tiles 5\npanel above 0 0 160 12 tiles 6\n"
        whole = panels + window + "cursor arrow 5 110\n"
        compare({"opened": whole, "again-2": whole, "again-3": whole, "again-4": whole, "returned": whole,
                 "menu": panels + window + "popup menu 2 10 14 50 30 tiles 7\ncursor arrow 30 5\n",
                 "given-up": window + "cursor arrow 5 110\n"}, there)


def panel_before_map():
    """A granted panel that never maps does not block or focus the ordinary app."""
    code, out, last = play("", STEADY, "echo", screen="240x160", shell=f"{BAR} nomap", text="""
limit 2000
wait shell 1
wait panels 0
wait windows 1
wait app org.example.echo
type stillhere
wait title stillhere
wait panels 0
""")
    assert (code, out, last) == (0, "", ""), (code, out, last)


def glass():
    """A part of a bar stands on glass, at 1/1 and 2/1: the wallpaper is seen through it, blurred, with the bar's own see-through over that.
    With a window over some of it, it is one colour, and glass again when that has gone. Every pixel is as draw.py makes it from the scene."""
    wall = "panel background 0 0 320 240 tiles 5\n"
    bar = "panel above 0 0 320 60 glass 6 plate 40 8 200 44 14 203040 96 506070\ncursor arrow 160 235\n"
    for scale, more, x, y, size in (("1/1", "", 55, 104, "209 116"), ("2/1", " scale 2 1", 54, 146, "212 72")):
        with tempfile.TemporaryDirectory(prefix="hz-") as there:
            def at(name):
                return os.path.join(there, name)

            def pulled(way):
                return f"screen 160 {150 + max(0, -way) - 60}\ndown super\npress left\nmove 0 {way}\nrelease left\nup super\nscreen 160 235\n"
            got = play("", STEADY, "pattern", "tiles", "4", screen="320x240", more=["--scale", scale],
                       shell=f"{BAR} glass 5 60 40 8 200 44 14", text=f"""
wait shell 1
wait panels 2
wait windows 1
screen 160 235
save {at("clear")}
{pulled(-60)}save {at("under")}
{pulled(60)}save {at("again")}
""")
            assert got == (0, "", ""), (scale, got)
            clear, under = (f"{wall}window {x} {top} {size} tiles 4 focused\n{bar}" for top in (y, y - 60))
            compare({"clear": clear, "under": under, "again": clear}, there, more=more, screen="320 240")


def hung():
    """A shell that stops reading when it gets a press is ended and started again."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        def at(name):
            return os.path.join(there, name)
        begun = time.monotonic()
        code, out, last = play("", screen="160x120", shell=f"{BAR} tiles 5 12", text=f"""
wait shell 1
wait panels 2
screen 30 5
press middle
release middle
wait shell 2
wait panels 2
screen 5 110
save {at("again")}
""")
        took = time.monotonic() - begun
        assert (code, out) == (0, ""), (code, out, last)
        assert last == "horizon-headless: the shell does not answer and is ended", last
        assert took >= 3, took
        compare({"again": "panel background 0 0 160 120 tiles 5\npanel above 0 0 160 12 tiles 6\n"
                          "cursor arrow 5 110\n"}, there)


def words():
    """What a shell says before it ends, and how it ended, is in a file of its own in the user's home, and the server's log says when
    it is started again and when a pause comes first. The shell still has its connection, for it has shown its panels."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        def at(name):
            return os.path.join(there, name)
        os.mkdir(at("home"))
        # It says something on both outputs, at its start and when its panels are gone.
        with open(at("shell"), "x") as f:
            f.write(f"#!/bin/sh\necho begun\n{BAR} tiles 5 12\necho 'cannot draw the bar' >&2\nexit 5\n")
        os.chmod(at("shell"), 0o700)
        end = "screen 30 5\npress right\nrelease right\n"
        again = "".join(f"wait shell {n}\nwait panels 2\n{end}" for n in (1, 2, 3, 4))
        got = play("", screen="160x120", more=["--logs", at("home")], shell=at("shell"), text=f"{again}wait panels 0\npause 300\n")
        assert got == (0, "", "horizon-headless: the shell ended after 4 starts within a minute and is started again in 2 s"), got
        logs = at("home/.local/state/aurora/programs")
        # The last run, and one to compare it with.
        assert sorted(os.listdir(logs)) == ["horizon.log", "shell.log", "shell~1.log"], os.listdir(logs)
        for name in ("shell.log", "shell~1.log"):
            with open(os.path.join(logs, name)) as f:
                said = f.read()
            assert re.fullmatch(rf"-- {re.escape(at('shell'))}, started 20\S+Z\nbegun\ncannot draw the bar\n\n-- ended with 5 after \d+\.\d s\n", said), said
        with open(os.path.join(logs, "horizon.log")) as f:
            said = f.read().splitlines()
        when = r"20\S+Z "
        ended = when + r"the shell ended with 5 after \d+\.\d s"
        want = [r"-- horizon, started 20\S+Z"]
        for n in (2, 3, 4):
            want += [ended, when + f"the shell is started again, start {n} within a minute"]
        want += [ended, when + "the shell ended after 4 starts within a minute and is started again in 2 s", "", r"-- ended with 0 after \d+\.\d s"]
        assert len(said) == len(want) and all(re.fullmatch(w, l) for w, l in zip(want, said)), said


def no_such_shell():
    """A shell that is not there is said so at once and not tried again, with files as without them."""
    for files in (False, True):
        with tempfile.TemporaryDirectory(prefix="hz-") as there:
            more = ["--logs", there] if files else []
            got = play("", screen="160x120", more=more, shell="/nowhere/bar", text="pause 400\n")
            assert got[:2] == (0, "") and got[2].startswith("horizon-headless: cannot start /nowhere/bar: "), got


def manager_starts_and_reaps():
    """Exercise a real inherited manager and an immediate-exit program, not a fake receipt."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        def at(name):
            return os.path.join(there, name)

        def script(file, text):
            with open(file, "x", encoding="utf-8") as stream:
                stream.write("#!/bin/sh\n" + text + "\n")
            os.chmod(file, 0o700)

        def contents(file):
            if not os.path.exists(file):
                return ""
            with open(file, encoding="utf-8", errors="replace") as stream:
                return stream.read()

        def await_value(check, failure):
            limit = time.monotonic() + 8
            while time.monotonic() < limit:
                if check():
                    return
                time.sleep(0.025)
            raise AssertionError(f"{failure}; stdout={contents(at('out'))!r}; stderr={contents(at('err'))!r}")

        def gone(pid):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
            return False

        os.mkdir(at("apps"))
        os.mkdir(at("bin"))
        shutil.copy(os.path.join(ROOT, "server", "app_table", "hollow.aurora-app"), at("apps"))
        script(at("bin/hollow"), f"printf '%s\\n' $$ >> {shlex.quote(at('app-pid'))}\necho heard\necho wrong >&2\nexit 23")
        script(at("manager"), f"printf '%s\\n' $$ > {shlex.quote(at('manager-pid'))}\n"
               f"exec {shlex.join([MANAGER, '--catalogue', at('apps'), '--programs', at('bin')])}")
        with open(at("out"), "x") as out, open(at("err"), "x") as err:
            child = subprocess.Popen([SERVER, "--manager", at("manager"),
                                      "--shell", f"{BAR} start-unit hollow {at('ready')}", at("screen")],
                                     env={"PATH": os.environ["PATH"], "HOME": there},
                                     stdin=subprocess.DEVNULL, stdout=out, stderr=err)
            try:
                await_value(lambda: "horizon-manager: ready" in contents(at("out")).splitlines(),
                            "manager did not authenticate")
                with open(at("ready"), "x"):
                    pass
                await_value(lambda: "manager-probe started 77 0" in contents(at("out")).splitlines(),
                            "shell did not get a successful receipt")
                replies = [line for line in contents(at("out")).splitlines() if line.startswith("manager-probe ")]
                assert replies == ["manager-probe ran 77", "manager-probe started 77 0"], replies
                await_value(lambda: bool(contents(at("app-pid")).strip()), "program never ran")
                pids = contents(at("app-pid")).splitlines()
                assert len(pids) == 1, pids
                await_value(lambda: gone(int(pids[0])), "manager did not reap the immediate child")
                kept = at(".local/state/aurora/programs/hollow.log")
                await_value(lambda: "\nheard\nwrong\n\n-- ended with 23 after " in contents(kept), "its words are not kept")
                assert "heard" not in contents(at("out")), contents(at("out"))
                owned = int(contents(at("manager-pid")))
                assert not gone(owned), "manager exited before the server"
            finally:
                child.terminate()
                try:
                    child.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
                    raise
            assert child.returncode == 0, child.returncode
            await_value(lambda: gone(owned), "manager outlived its server")


@contextlib.contextmanager
def managed(program, before=""):
    """A desktop whose manager, after the shell line `before`, was asked to start Hollow, which is `program` here. Gives the directory,
    which is the home as well, the processes of server and manager, and what the manager has said so far."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        at = lambda name: os.path.join(there, name)
        os.mkdir(at("apps"))
        os.mkdir(at("bin"))
        shutil.copy(os.path.join(ROOT, "server", "app_table", "hollow.aurora-app"), at("apps"))
        for name, text in (("bin/hollow", f"cd {there}\n{program}"),
                           ("manager", f"echo $$ > {at('pid')}\n{before}\n"
                                       f"exec {shlex.join([MANAGER, '--catalogue', at('apps'), '--programs', at('bin')])} > {at('words')} 2>&1")):
            with open(at(name), "x") as f:
                f.write(f"#!/bin/sh\n{text}\n")
            os.chmod(at(name), 0o700)
        # No file: the manager may be one that can write none.
        os.mkfifo(at("words"))
        words, heard = os.open(at("words"), os.O_RDWR | os.O_NONBLOCK), []

        def said():
            with contextlib.suppress(BlockingIOError):
                heard.append(os.read(words, 65536).decode())
            return "".join(heard)
        child = subprocess.Popen([SERVER, "--manager", at("manager"), "--shell", f"{BAR} start-unit hollow {at('ready')}", at("screen")],
                                 env={"PATH": os.environ["PATH"], "HOME": there}, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            until(lambda: "horizon-manager: ready\n" in said(), "the manager is not ready")
            open(at("ready"), "x").close()
            with open(at("pid")) as f:
                yield there, child.pid, int(f.read()), said
            assert child.poll() is None, "the desktop has ended"
        finally:
            child.terminate()
            child.wait(timeout=8)
            os.close(words)


def until(check, failure, seconds=20):
    limit = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < limit, failure
        time.sleep(0.02)


def units():
    """Which program a window belongs to, with real processes. A started program and its child are its unit, whatever they call
    themselves; a child in a session of its own, as a terminal makes one, and a stranger are none, though that one says that it is
    Hollow. The program that the server began with is the unit that starts this file. When the leader has ended, its child keeps the unit
    of its window; who connects from there later has none, for the manager knows only whom it has not taken leave of. When the manager is
    gone, what was said stays."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        at = lambda name: os.path.join(there, name)
        os.mkdir(at("apps"))
        os.mkdir(at("bin"))
        shutil.copy(os.path.join(ROOT, "server", "app_table", "hollow.aurora-app"), at("apps"))
        with open(at("apps/glade.aurora-app"), "x") as f:
            f.write("aurora-app 1\nunit = glade\nname = Glade\n")
        apart = "import os, sys; os.setsid(); os.execv(sys.argv[1], sys.argv[1:])"
        for name, text in (("bin/hollow", f"echo $$ > {at('leader')}\n{STEADY} echo child &\n"
                                          f"(while [ -d {there} ] && [ ! -e {at('go')} ]; do sleep 0.05; done; [ -d {there} ] && exec {STEADY} echo orphan) &\n{shlex.join([sys.executable, '-I', '-c', apart, STEADY, 'echo', 'apart'])} &\n"
                                          f"exec {STEADY} echo leader"),
                           ("bin/glade", f"exec {STEADY} echo first"),
                           ("manager", f"echo $$ > {at('pid')}\n"
                                       f"exec {shlex.join([MANAGER, '--catalogue', at('apps'), '--programs', at('bin')])} > {at('words')} 2>&1")):
            with open(at(name), "x") as f:
                f.write(f"#!/bin/sh\n{text}\n")
            os.chmod(at(name), 0o700)

        def contents(file):
            if not os.path.exists(file):
                return ""
            with open(file) as f:
                return f.read()

        def told():
            return {m[2]: m[1] for m in re.finditer(r"^\d+ \[(.*)\] (.*)\n", contents(at("windows")), re.M)}

        def alive(pid):
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, 0)
                return True
            return False

        def stranger(name):
            return subprocess.Popen([STEADY, "echo", name], env={"PATH": os.environ["PATH"], "HORIZON_SOCKET": at("screen/display-1")},
                                    start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        child = subprocess.Popen([SERVER, "--manager", at("manager"), "--shell", f"{BAR} start-unit hollow {at('ready')} {at('windows')}",
                                  at("screen"), "--", at("bin/glade")], env={"PATH": os.environ["PATH"], "HOME": there},
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        others = []
        try:
            until(lambda: contents(at("words")) == "horizon-manager: ready\n", "the manager is not ready")
            open(at("ready"), "x").close()
            others.append(stranger("hollow"))
            want = {"first": "glade", "leader": "hollow", "child": "hollow", "apart": "", "hollow": ""}
            with contextlib.suppress(AssertionError):
                until(lambda: told() == want, "")
            # Whatever would still be said wrongly has time to be.
            time.sleep(0.3)
            assert told() == want, told()
            with open(at("leader")) as f:
                leader = int(f.read())
            os.kill(leader, signal.SIGKILL)
            until(lambda: not alive(leader), "the manager does not take leave of the program")
            open(at("go"), "x").close()
            want["orphan"] = ""
            with contextlib.suppress(AssertionError):
                until(lambda: "orphan" in told(), "")
            time.sleep(0.3)
            assert told() == want, told()
            with open(at("pid")) as f:
                os.kill(int(f.read()), signal.SIGKILL)
            time.sleep(0.3)
            others.append(stranger("late"))
            with contextlib.suppress(AssertionError):
                until(lambda: "late" in told(), "")
            assert told() == {**want, "late": ""}, told()
            assert child.poll() is None, "the desktop has ended"
        finally:
            child.terminate()
            child.wait(timeout=8)
            for one in others:
                one.kill()
                one.wait()


def said_costs_nothing():
    """A program writes 20,000 lines. All are in its file, and neither the manager nor the server has woken for one of them."""
    lines = 20000
    with managed(f"mkdir begun; until [ -e go ]; do sleep 0.02; done\ni=0; while [ $i -lt {lines} ]; do echo line $i; i=$((i+1)); done\n"
                 "mkdir done; until [ -e stop ]; do sleep 0.02; done") as (there, server, manager, _):
        def waits():
            if sys.platform != "linux":
                return None
            return [int(re.search(r"^voluntary_ctxt_switches:\s+(\d+)", open(f"/proc/{n}/status").read(), re.M)[1]) for n in (server, manager)]
        until(lambda: os.path.exists(os.path.join(there, "begun")), "the program does not run")
        time.sleep(1)
        before = waits()
        os.mkdir(os.path.join(there, "go"))
        until(lambda: os.path.exists(os.path.join(there, "done")), "the program does not come to its end", 60)
        after = waits()
        with open(os.path.join(there, ".local/state/aurora/programs/hollow.log")) as f:
            text = f.read().split("\n")
        assert text[1:-1] == [f"line {i}" for i in range(lines)], (len(text), text[:3])
        assert before == after, ("waits of the server and the manager", before, after)
        os.mkdir(os.path.join(there, "stop"))
        # Its end is what the manager does wake for, so the count can be believed.
        until(lambda: after is None or waits()[1] != after[1], "the count of the manager never moves")


def said_full():
    """No file can grow, or none beyond its first block: the program runs to its end, and the manager and the desktop go on."""
    for blocks, told in ((0, 1), (1, 0)):
        with managed("i=0; while [ $i -lt 100 ]; do echo a line of some length; i=$((i+1)); done 2>/dev/null\nmkdir ran; exit 3",
                     f"ulimit -f {blocks}; trap '' XFSZ") as (there, _, manager, said):
            until(lambda: os.path.exists(os.path.join(there, "ran")), f"{blocks}: the program does not run")
            time.sleep(0.5)
            assert "horizon-manager" in command_of(manager), f"{blocks}: the manager has ended"
            assert said().count("not kept") == told, (blocks, said())
            logs = os.path.join(there, ".local/state/aurora/programs")
            sizes = [os.path.getsize(os.path.join(logs, n)) for n in os.listdir(logs)]
            assert len(sizes) == blocks and all(0 < n <= 1024 for n in sizes), (blocks, sizes)


ROWS = [("real.ends", ends), ("real.ends_with_its_program", ends_with_its_program), ("idle.zero", sleeps), ("steady.memory", does_not_grow),
        ("real.scale", scale), ("real.look", look), ("real.theme", theme), ("real.scenario", scenario), ("real.scenario_alone", scenario_alone), ("real.scenario_fails", scenario_fails), ("real.deep", deep), ("real.pictures", pictures), ("real.save", save_is_lean), ("real.strip", strip), ("real.own", own), ("real.fill", fill), ("real.pull", pull), ("real.letters", letters), ("real.drag", drag), ("real.drag_late", drag_late), ("real.large", large), ("real.stuck", stuck), ("real.stuck_later", stuck_later), ("real.stuck_at_once", stuck_at_once), ("real.stubborn", stubborn), ("real.menu", menu), ("real.shell", shell),
        ("real.side_strip", side_strip), ("real.side_super", side_super),
        ("real.glass", glass), ("real.hung", hung), ("real.words", words), ("real.no_such_shell", no_such_shell), ("real.panel_before_map", panel_before_map), ("real.window_switch", window_switch),
        ("real.title_double_click", title_double_click),
        ("real.manager_starts_and_reaps", manager_starts_and_reaps), ("real.units", units),
        ("real.said_costs_nothing", said_costs_nothing), ("real.said_full", said_full)]


def main():
    bad = 0
    for name, row in ROWS:
        try:
            row()
            print(f"PASS {name}")
        except (AssertionError, subprocess.TimeoutExpired, AttributeError) as e:
            print(f"FAIL {name}: {e!r}")
            bad += 1
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
