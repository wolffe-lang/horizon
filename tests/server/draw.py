"""Draw the pictures the display server must make, without the display server.

    draw.py --check       the committed pictures are what this program draws
    draw.py --write       draw them again
    draw.py --self-test   its own arithmetic and rules, against numbers worked out by hand

Each `pictures/NAME.scene` says what stands where; `NAME.px` is the picture. Neither the server nor its graphics library has a
part in either. The rules are few: the desk's colour, then each window from the back to the front (a border of two pixels, then
its pixels) and directly over it its hints, then the menus, each with its hints, then the cursor. Panels are under and over the
windows by their layer, in the order background, below, windows, above, menus, overlay, and hints are over them too. Values are blended as they are stored, and x/255 is rounded to the nearest whole number.

    screen W H [light]                  first line; dark, if it does not say light
    window X Y W H PATTERN SEED [focused] [opaque X Y W H]
                                        X Y W H is the content; the border stands around it
    popup KIND ON X Y W H PATTERN SEED  a menu or a hint, without a border, on the ON-th window or popup of the scene, counted
                                        from 1; X Y is from the corner of that one's content
    panel LAYER X Y W H PATTERN SEED    a panel, without a border, where it stands on the screen
    cursor SHAPE X Y                    the point it points at

A `.px` file is `px W H`, then a line for each row: colours as RRGGBB, `N*RRGGBB` for N alike.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PICTURES = os.path.join(HERE, "pictures")
THEME = os.path.join(os.path.dirname(os.path.dirname(HERE)), "server", "theme", "default.theme")


class Look:
    """The colours of one look, by the names that a theme's file has for them, read from the text of the built-in one."""

    def __init__(self, text, look):
        of, section = {}, ""
        for line in text.split("\n"):
            if line.startswith("["):
                section = line.strip("[]")
            elif " = " in line and not line.startswith("#"):
                name, value = line.split(" = ")
                of[f"{section}.{name}"] = value
        rgb = lambda role: int(of[f"{look}.{role}"][1:], 16)
        self.desk, self.focused, self.other = rgb("strip"), rgb("ring"), rgb("line")
        # A cursor is drawn in the colour of text, with an edge in that of the sheet under it.
        self.ink = {"#": 0xFF000000 | rgb("sheet"), "o": 0xFF000000 | rgb("text")}
        self.border = int(of["window.border"])


with open(THEME, encoding="utf-8") as opened:
    BUILT_IN = opened.read()
LOOKS = {look: Look(BUILT_IN, look) for look in ("dark", "light")}


def nearest(n):
    """n / 255, to the nearest whole number. There are no ties: 255 is odd."""
    return (2 * n + 255) // 510


def over(source, below):
    """One 0xAARRGGBB pixel, colour already multiplied by alpha, over an opaque 0xRRGGBB one. A colour above its alpha is
    against the rules; the answer is then the sum as a 32-bit number, whatever it comes to."""
    keep = 255 - (source >> 24)
    under = 0xFF000000 | below
    scaled = 0
    for shift in (24, 16, 8, 0):
        scaled |= nearest(((under >> shift) & 255) * keep) << shift
    return (source + scaled) & 0xFFFFFF


def pattern(kind, seed, x, y):
    """Every pixel's colour depends on where it is, so that a picture that is off by one is another picture."""
    r, g, b = (x * 3 + y * 5 + seed) & 255, (y * 11 + seed * 17) & 255, (x * 7 + seed * 31) & 255
    if kind == "tiles":
        return 0xFF000000 | r << 16 | g << 8 | b
    if kind == "glass":
        a = (x * 13 + y * 29 + seed) & 255
        return a << 24 | nearest(r * a) << 16 | nearest(g * a) << 8 | nearest(b * a)
    if kind == "wild":
        return ((x * 13 + y * 29 + seed) & 127) << 24 | (r | 128) << 16 | (g | 128) << 8 | (b | 128)
    raise SystemExit(f"draw: no pattern {kind}")


def cursors():
    shapes, name = {}, None
    with open(os.path.join(HERE, "cursors.txt"), encoding="ascii") as f:
        for line in f.read().split("\n"):
            if line.startswith("shape "):
                _, name, x, y = line.split()
                shapes[name] = (int(x), int(y), [])
            elif name and line:
                shapes[name][2].append(line)
    return shapes


def in_order(lines):
    """The windows and popups from the back to the front, with X and Y from the corner of the screen."""
    faces = []
    for words in lines:
        if words[0] == "window":
            faces.append(["window", None, words])
        elif words[0] == "popup":
            kind, on = words[1], int(words[2]) - 1
            if kind not in ("menu", "hint") or not 0 <= on < len(faces):
                raise SystemExit(f"draw: what is {words}?")
            under = faces[on][2]
            place = [str(int(words[3]) + int(under[1])), str(int(words[4]) + int(under[2]))]
            faces.append([kind, on, ["popup", *place, *words[5:]]])
        elif words[0] == "panel":
            if words[1] not in ("background", "below", "above", "overlay"):
                raise SystemExit(f"draw: what is {words}?")
            faces.append([words[1], None, ["panel", *words[2:]]])

    def with_hints(i):
        found = [faces[i][2]]
        for j, (kind, on, _) in enumerate(faces):
            if kind == "hint" and on == i:
                found += with_hints(j)
        return found

    # A menu stands on the one before it, so the scene has them in order.
    layers = ("background", "below", "window", "above", "menu", "overlay")
    return [words for layer in layers for i, face in enumerate(faces) if face[0] == layer for words in with_hints(i)]


def draw(scene):
    """The rows of the picture, as lists of 0xRRGGBB."""
    lines = [line.split() for line in scene.split("\n") if line.strip() and not line.startswith("#")]
    if not lines or lines[0][0] != "screen" or lines[0][3:] not in ([], ["light"]):
        raise SystemExit("draw: a scene begins with its screen")
    look = LOOKS[(lines[0][3:] or ["dark"])[0]]
    width, height = int(lines[0][1]), int(lines[0][2])
    rows = [[look.desk] * width for _ in range(height)]

    def put(x, y, argb):
        if 0 <= x < width and 0 <= y < height:
            rows[y][x] = over(argb, rows[y][x])

    for words in in_order(lines[1:]) + [words for words in lines[1:] if words[0] not in ("window", "popup", "panel")]:
        if words[0] in ("window", "popup", "panel"):
            border = look.border if words[0] == "window" else 0
            left, top, w, h, seed = *map(int, words[1:5]), int(words[6])
            rest, colour, solid = words[7:], look.other, None
            if rest[:1] == ["focused"]:
                rest, colour = rest[1:], look.focused
            if rest[:1] == ["opaque"]:
                solid, rest = [int(n) for n in rest[1:5]], rest[5:]
            if rest:
                raise SystemExit(f"draw: what is {rest}?")
            for y in range(-border, h + border):
                for x in range(-border, w + border):
                    if 0 <= x < w and 0 <= y < h:
                        argb = pattern(words[5], seed, x, y)
                        if solid and solid[0] <= x < solid[0] + solid[2] and solid[1] <= y < solid[1] + solid[3]:
                            argb |= 0xFF000000
                    else:
                        argb = 0xFF000000 | colour
                    put(left + x, top + y, argb)
        elif words[0] == "cursor":
            dx, dy, art = cursors()[words[1]]
            for y, line in enumerate(art):
                for x, mark in enumerate(line):
                    if mark != ".":
                        put(int(words[2]) + dx + x, int(words[3]) + dy + y, look.ink[mark])
        else:
            raise SystemExit(f"draw: what is {words[0]}?")
    return rows


def text(rows):
    out = [f"px {len(rows[0])} {len(rows)}"]
    for row in rows:
        runs = []
        for value in row:
            if runs and runs[-1][1] == value:
                runs[-1][0] += 1
            else:
                runs.append([1, value])
        out.append(" ".join(f"{v:06x}" if n == 1 else f"{n}*{v:06x}" for n, v in runs))
    return "\n".join(out) + "\n"


def scenes():
    return sorted(name[:-6] for name in os.listdir(PICTURES) if name.endswith(".scene"))


def read(name):
    with open(os.path.join(PICTURES, name), encoding="ascii") as f:
        return f.read()


def self_test():
    # 255 * 127 / 255 is 127; 100 * 128 / 255 is 50.196; 127 / 255 is 0.498 and 128 / 255 is 0.502.
    assert [nearest(n) for n in (0, 255 * 127, 100 * 128, 127, 128, 255 * 255)] == [0, 127, 50, 0, 1, 255]
    assert over(0xFF123456, 0xABCDEF) == 0x123456 and over(0, 0xABCDEF) == 0xABCDEF
    # Half of white over black, and over white: 128 + 255 * 127 / 255 = 255.
    assert over(0x80808080, 0x000000) == 0x808080 and over(0x80808080, 0xFFFFFF) == 0xFFFFFF
    # Against the rules: blue 0x90 with alpha 0x10 over white. 0x90 + 239 is 0x17f; the 1 goes into green, which is 239.
    assert over(0x10000090, 0xFFFFFF) == 0xEFF07F
    # The theme's file, by its own words.
    small = Look("# x = 1\n[dark]\nstrip = #010203\nring = #040506\nline = #070809\nsheet = #0a0b0c\ntext = #0d0e0f\n"
                 "[light]\nstrip = #ffffff\n[window]\nborder = 3\n", "dark")
    assert (small.desk, small.focused, small.other, small.border) == (0x010203, 0x040506, 0x070809, 3)
    assert small.ink == {"#": 0xFF0A0B0C, "o": 0xFF0D0E0F}
    DESK, FOCUSED, OTHER, INK = LOOKS["dark"].desk, LOOKS["dark"].focused, LOOKS["dark"].other, LOOKS["dark"].ink
    assert (DESK, FOCUSED, OTHER, LOOKS["dark"].border) == (0x181825, 0x5294E2, 0x313244, 2)
    assert draw("screen 1 1 light\n") == [[0xE6E9EF]]
    tiny = draw("screen 7 6\nwindow 2 2 2 1 tiles 0 focused\n")
    assert tiny[0] == [FOCUSED] * 6 + [DESK] and tiny[5] == [DESK] * 7
    assert tiny[2] == [FOCUSED] * 2 + [0x000000, 0x030007] + [FOCUSED] * 2 + [DESK]
    dark, light = INK["#"] & 0xFFFFFF, INK["o"] & 0xFFFFFF
    arrow = draw("screen 4 4\ncursor arrow 1 1\n")
    assert arrow == [[DESK] * 4, [DESK, dark, DESK, DESK], [DESK, dark, dark, DESK], [DESK, dark, light, dark]]
    assert text([[1, 1, 2], [3, 4, 4]]) == "px 3 2\n2*000001 000002\n000003 2*000004\n"
    assert len(cursors()) == 13
    for name, (x, y, art) in cursors().items():
        for row, line in enumerate(art):
            assert -16 <= y + row < 16 and -16 <= x and x + len(line) <= 16, f"{name} does not fit its square"
    # A window moved by one pixel, either way, is another picture.
    for kind in ("tiles", "glass", "wild"):
        at = [draw(f"screen 40 40\nwindow {x} {y} 20 20 {kind} 1\n") for x, y in ((5, 5), (6, 5), (5, 6))]
        inside = [[row[8:24] for row in rows[8:24]] for rows in at]
        assert inside[0] != inside[1] and inside[0] != inside[2] and inside[1] != inside[2]
    # The hint is over its window and under the next one; the menu is over all, and what stands on it over that.
    stacked = draw("screen 9 9\nwindow 2 2 1 1 tiles 0\nwindow 5 2 1 1 tiles 1\npopup menu 1 0 0 5 1 tiles 2\n"
                   "popup hint 1 0 1 5 1 tiles 3\npopup hint 3 1 0 1 1 tiles 4\n")
    paint = lambda seed, x: pattern("tiles", seed, x, 0) & 0xFFFFFF
    assert stacked[2][2:7] == [paint(2, 0), paint(4, 0), paint(2, 2), paint(2, 3), paint(2, 4)]
    assert stacked[3][2:9] == [paint(3, 0)] + [OTHER] * 5 + [DESK], stacked[3]
    print("PASS draw.self-test")


def main():
    if sys.argv[1:] == ["--self-test"]:
        return self_test()
    if sys.argv[1:] not in (["--write"], ["--check"]):
        raise SystemExit(__doc__)
    bad = 0
    for name in scenes():
        made = text(draw(read(name + ".scene")))
        path = os.path.join(PICTURES, name + ".px")
        if sys.argv[1] == "--write":
            with open(path, "w", encoding="ascii") as f:
                f.write(made)
        elif not os.path.exists(path) or read(name + ".px") != made:
            print(f"FAIL pictures.{name}: the committed picture is not what draw.py draws")
            bad += 1
    extra = {n[:-3] for n in os.listdir(PICTURES) if n.endswith(".px")} - set(scenes())
    for name in sorted(extra):
        print(f"FAIL pictures.{name}: a picture without a scene")
        bad += 1
    if bad:
        sys.exit(1)
    if sys.argv[1] == "--check":
        print(f"PASS pictures ({len(scenes())} pictures)")


if __name__ == "__main__":
    main()
