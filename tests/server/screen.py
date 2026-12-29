"""The way to PAX's screen, tried with a file in the device's place. The file holds the device's answers, worked out here from
the kernel's description of them, and room for the pixels behind them. horizon-trial takes that for a screen. Then every
pixel in the file is compared with a picture drawn here, every byte that is no pixel must be as it was, and what was asked of
the device must be what the description says, in the right order. Run by tools/server-test after a build.

    screen.py [--release]

The last row is about the server for that screen, on a system that has none.
"""
import os
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TIER = "release" if sys.argv[1:] == ["--release"] else "native"
TRIAL = os.path.join(ROOT, "target", TIER, "horizon-trial")
HORIZON = os.path.join(ROOT, "target", TIER, "horizon")
PIXELS = 65536  # where the pixels begin: a multiple of every page size there is
REST = 0xAB     # what every byte that is no pixel holds
BEHIND = 0x405060


def device(w, h, stride, shifts=(16, 8, 0), state=0, bits=32, output=None):
    """The file's bytes. shifts: of red, green and blue."""
    room = stride * h
    out_w, out_h = output or (w, h)
    b = bytearray([REST]) * (PIXELS + room + 4096)
    b[:PIXELS] = bytes(PIXELS)
    struct.pack_into("<6IQ", b, 0, 0, 1, 0, 1, 1, state, 1)
    struct.pack_into("<11I4s16s", b, 4096, 0, 0, 1, out_w, out_h, 0, 0, 0, 0, 0, 0, b"TRI", b"a file")
    r, g, bl = shifts
    struct.pack_into("<6IQQ7B", b, 8192, 0, 0, w, h, stride, 1, room, PIXELS, bits, r, 8, g, 8, bl, 8)
    return b


def picture(w, h, seed, only=None):
    """{(x, y): colour} of the trial's picture, or of its part in the rectangles `only`."""
    px = {(x, y): BEHIND for y in range(h) for x in range(w)}
    for i in range(40):
        n = i + seed * 40
        left, top = n * 37 % w, n * 23 % h
        for y in range(top, min(h, top + 1 + n * 5 % 17)):
            for x in range(left, min(w, left + 1 + n * 3 % 29)):
                px[x, y] = (n * 0x123457 + 0x10203) & 0xFFFFFF
    if only is None:
        return px
    return {(x, y): c for (x, y), c in px.items() if any(a <= x < a + p and b <= y < b + q for a, b, p, q in only)}


def run(content):
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        path = os.path.join(there, "display0")
        if content is not None:
            with open(path, "wb") as f:
                f.write(content)
        done = subprocess.run([TRIAL, path], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        if content is None:
            assert not os.path.exists(path), "it made the file"
            return done, b""
        with open(path, "rb") as f:
            return done, f.read()


def request(op, rects=()):
    return struct.pack("<6IQ", 0x31595044, op, 0, 0, len(rects), 0, 0) + b"".join(struct.pack("<4I", *r) for r in rects)


def shown(w, h, stride, shifts):
    before = device(w, h, stride, shifts)
    done, after = run(before)
    assert done.returncode == 0, (done.returncode, done.stdout, done.stderr)
    assert done.stdout == f"{w}x{h} TRI a file\nshown\ngiven back\n", done.stdout
    parts = [(5, 7, 31, 11), (w - 9, h - 6, 9, 6)]
    asked = request(1) + request(3, [(0, 0, w, h)]) + request(3, parts) + request(2)
    assert after[:len(asked)] == asked, after[:len(asked)].hex()
    assert after[len(asked):PIXELS] == before[len(asked):PIXELS], "something else was written before the pixels"
    want = bytearray(before[PIXELS:])
    for (x, y), c in {**picture(w, h, 0), **picture(w, h, 1, parts)}.items():
        value = 0
        for i, shift in enumerate(shifts):
            value |= (c >> 16 - 8 * i & 255) << shift
        struct.pack_into("<I", want, y * stride + x * 4, value | 0xFF000000)
    got = after[PIXELS:]
    assert len(got) == len(want)
    wrong = [i for i in range(len(want)) if got[i] != want[i]]
    assert not wrong, f"{len(wrong)} bytes differ, the first at row {wrong[0] // stride}, byte {wrong[0] % stride}"


def refused(content, want):
    done, after = run(content)
    assert (done.returncode, done.stdout) == (1, want + "\n"), (done.returncode, done.stdout, done.stderr)
    if content is not None:
        assert after == bytes(content), "the device was asked for something, or written to"


def waits():
    """The screen is given back when the program is told to, and not before."""
    with tempfile.TemporaryDirectory(prefix="hz-") as there:
        path = os.path.join(there, "display0")
        with open(path, "wb") as f:
            f.write(device(120, 90, 768))
        one = subprocess.Popen([TRIAL, path, "wait"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            said = [one.stdout.readline(), one.stdout.readline()]
            assert said[1] == "shown\n", said
            asked = len(request(1)) + len(request(3, [(0, 0, 1, 1)])) + len(request(3, [(0, 0, 1, 1)] * 2))
            with open(path, "rb") as f:
                assert f.read()[asked:asked + 32] == bytes(32), "it was given back at once"
            rest, _ = one.communicate("\n", timeout=60)
            assert rest == "given back\n" and one.returncode == 0, (rest, one.returncode)
            with open(path, "rb") as f:
                assert f.read()[asked:asked + 32] == request(2)
        finally:
            if one.poll() is None:
                one.kill()
            one.wait()


def elsewhere():
    """The server for PAX's screen, where there is none: it says so in one line, and starts nothing. Who has no line in
    /etc/passwd, as on macOS, is told that first."""
    with open("/etc/passwd") as f:
        known = any(line.split(":")[2:3] == [str(os.getuid())] for line in f)
    for args, status in ([], 2), (["--scale", "0/1", "--", "/bin/echo", "started"], 2), (["--", "/bin/echo", "started"], 69 if known else 1):
        done = subprocess.run([HORIZON, *args], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        assert (done.returncode, done.stdout) == (status, ""), (args, done.returncode, done.stdout, done.stderr)
        assert done.stderr.startswith("horizon: ") and done.stderr.count("\n") == 1, (args, done.stderr)


ROWS = {
    "screen.rows-as-long-as-the-picture": lambda: shown(120, 90, 480, (16, 8, 0)),
    "screen.longer-rows": lambda: shown(120, 90, 768, (16, 8, 0)),
    "screen.red-first": lambda: shown(120, 90, 768, (0, 8, 16)),
    "screen.waits": waits,
    "horizon.elsewhere": elsewhere,
    "screen.missing": lambda: refused(None, "missing"),
    "screen.busy": lambda: refused(device(120, 90, 768, state=2), "busy"),
    "screen.odd-colours": lambda: refused(device(120, 90, 768, (24, 16, 8)), "odd"),
    "screen.odd-bits": lambda: refused(device(120, 90, 768, bits=24), "odd"),
    "screen.odd-size": lambda: refused(device(120, 90, 768, output=(120, 91)), "odd"),
    "screen.no-answer": lambda: refused(b"\0" * 20, "odd"),
}


if __name__ == "__main__":
    bad = 0
    for name, row in ROWS.items():
        try:
            row()
            print(f"PASS {name}")
        except (AssertionError, OSError, subprocess.TimeoutExpired) as e:
            bad += 1
            print(f"FAIL {name}: {str(e)[:600]}")
    sys.exit(1 if bad else 0)
