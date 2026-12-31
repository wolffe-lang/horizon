"""Draw the pictures the display server must make, without the display server.

    draw.py --check       the committed pictures are what this program draws
    draw.py --write       draw them again
    draw.py --self-test   its own arithmetic and rules, against numbers worked out by hand

Each `pictures/NAME.scene` says what stands where; `NAME.px` is the picture. Neither the server nor its graphics library has a
part in either. The rules are few: the desk's colour, then each window from the back to the front (a border of two pixels, then
its pixels) and directly over it its hints, then the menus, each with its hints, then the cursor. Panels are under and over the
windows by their layer, in the order background, below, windows, above, menus, overlay, and hints are over them too. One thing is
over all that stands on its window: the box with the buttons, at the left of a strip. Where it can be seen, neither a hint nor a menu
of its own window is drawn, nor their shadow. Values are blended as they are stored, and x/255 is rounded to the nearest whole number.

    screen W H [light] [strip] [round] [scale N D] [letters]
                                        first line; dark, if it does not say light; windows have a strip only if it says so, and
                                        windows and popups have round corners and a shadow only if it says that; with `letters` titles
                                        have those of the desktop's font, drawn by the second drawer of the library for letters, and
                                        else the console's
    window X Y W H PATTERN SEED [focused] [offer X Y W H] [opaque X Y W H] [own] [hung] [in W H | covers]
                                        [colour RRGGBB] [title WORDS]
                                        X Y W H is the content; the strip stands above it and the border around both. With `own` the
                                        strip is the upper part of the content, and only the buttons' box is drawn over that
                                        `offer` puts the outline of a proposed frame, including its border, behind this window
                                        With `hung` its program does not answer, and an hourglass stands beside the buttons
                                        With `in` the window is W H inside its border, whatever its picture is: what that does not
                                        reach has the strip's colour, and what is larger is not seen. With `covers` it has the whole
                                        screen, without border, strip, corners and shadow
    popup KIND ON X Y W H PATTERN SEED  a menu or a hint, without a border, on the ON-th window or popup of the scene, counted
                                        from 1; X Y is from the corner of that one's content
    panel LAYER X Y W H PATTERN SEED [plate X Y W H RADIUS TINT STRENGTH PLAIN]
                                        a panel, without a border, where it stands on the screen. The plate is a part of its picture
                                        that stands on glass: if a panel of the background is all that is behind it, that one blurred,
                                        with STRENGTH / 255 of TINT over it; else the colour PLAIN
    dragged X Y W H PATTERN SEED        what the user drags: without a border, over all that is named before it
    cursor SHAPE X Y                    the point it points at

A `.px` file is `px W H`, then a line for each row: colours as RRGGBB, `N*RRGGBB` for N alike.
"""
import functools
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PICTURES = os.path.join(HERE, "pictures")
THEME = os.path.join(os.path.dirname(os.path.dirname(HERE)), "server", "theme", "default.theme")


# A shadow: how soft at 1/1 and at most, how far down in points, and how strong with the focus and without, of 255.
SOFT, SOFTEST, DOWN = 8, 16, 6
STRENGTH = {"light": (0x60, 0x38), "dark": (0xB0, 0x70)}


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
        self.text, self.quiet, self.off = rgb("text"), rgb("quiet"), rgb("off")
        self.close, self.close_edge = rgb("label1"), rgb("close_edge")
        self.grow, self.grow_edge = rgb("label4"), rgb("grow_edge")
        self.border, self.strip = int(of["window.border"]), int(of["window.strip"])
        self.round, self.menu_round = int(of["window.round"]), int(of["window.menu_round"])
        self.strength = STRENGTH[look]


with open(THEME, encoding="utf-8") as opened:
    BUILT_IN = opened.read()
LOOKS = {look: Look(BUILT_IN, look) for look in ("dark", "light")}


GLYPH = os.path.join(os.path.dirname(os.path.dirname(HERE)), "server", "glyph")
FONT = os.path.join(os.path.dirname(os.path.dirname(HERE)), "server", "pigment", "font", "spleen-8x16.bdf")
# In points: a button, the side to the first, one to the next, the box without the strip's height, beside a title.
SIDE, FIRST, NEXT, BUTTONS, GAP = 12, 14, 20, 66, 8
# An hourglass, one bit for a point: it stands in the middle of what the box has beside the buttons if the program does not answer.
HUNG = (0x7FF, 0x202, 0x202, 0x174, 0x0A8, 0x050, 0x088, 0x124, 0x272, 0x2FA, 0x7FF)


def glyphs():
    """{code point: 16 bytes, a row each, the leftmost pixel highest}"""
    found, code, rows = {}, None, None
    with open(FONT, encoding="ascii") as f:
        for line in f:
            word = line.split()
            if word[:1] == ["ENCODING"]:
                code = int(word[1])
            elif word[:1] == ["BITMAP"]:
                rows = []
            elif word[:1] == ["ENDCHAR"]:
                found[code], rows = rows, None
            elif rows is not None:
                rows.append(int(word[0], 16))
    return found


@functools.lru_cache(maxsize=None)
def quarter(r):
    """How much of each pixel of a corner's square a circle of radius r covers, 0 to 255, the top left corner: counted by 256 by
    256 samples a pixel, at odd multiples of 1/512."""
    rows = []
    for y in range(r):
        row = []
        for x in range(r):
            n = 0
            for i in range(256):
                # In 1/512 pixel from the arc's centre: the samples of one line are inside from some distance inward.
                down = 512 * (r - y) - (2 * i + 1)
                reach = math.isqrt((512 * r) ** 2 - down * down)
                # Those with 512 (r - x) - (2 j + 1) <= reach, for j from 0 to 255.
                n += 256 - min(256, max(0, -((reach + 1 - 512 * (r - x)) // 2)))
            row.append((2 * 255 * n + 65536) // 131072)
        rows.append(row)
    return rows


class Shape:
    """A rectangle with round corners. The radius is at most half of either side."""

    def __init__(self, x, y, w, h, radius):
        self.x, self.y, self.w, self.h, self.r = x, y, w, h, max(0, min(radius, w // 2, h // 2))

    def at(self, x, y):
        """How much of this pixel it covers, 0 to 255."""
        x, y = x - self.x, y - self.y
        if not (0 <= x < self.w and 0 <= y < self.h):
            return 0
        u, v = min(x, self.w - 1 - x), min(y, self.h - 1 - y)
        return quarter(self.r)[v][u] if u < self.r and v < self.r else 255


def disc(side):
    """A circle that fills a square of this side. Its radius is a whole number, so an odd side has one straight pixel."""
    whole = Shape(0, 0, side, side, side // 2)
    return [[whole.at(x, y) for x in range(side)] for y in range(side)]


def blurred(shape, soft):
    """The shadow of a shape, as {(x, y): coverage}: a box of 2 soft + 1 ones, three times across and three times down, on whole
    numbers, and rounded once at the end."""
    box, reach = 2 * soft + 1, 3 * soft
    wide, high = shape.w + 2 * reach, shape.h + 2 * reach

    def thrice(line):
        for _ in range(3):
            total, out = 0, []
            for i in range(len(line) + 2 * soft):
                total += line[i] if i < len(line) else 0
                total -= line[i - box] if i >= box else 0
                out.append(total)
            line = out
        return line

    rows = [thrice([shape.at(shape.x + x, shape.y + y) for x in range(shape.w)]) for y in range(shape.h)]
    columns = [thrice([row[x] for row in rows]) for x in range(wide)]
    whole = box ** 6
    return {(shape.x - reach + x, shape.y - reach + y): (2 * columns[x][y] + whole) // (2 * whole)
            for x in range(wide) for y in range(high)}


def scaled(rgb, m):
    """An opaque colour through a coverage, as 0xAARRGGBB multiplied by its alpha."""
    return m << 24 | nearest((rgb >> 16 & 255) * m) << 16 | nearest((rgb >> 8 & 255) * m) << 8 | nearest((rgb & 255) * m)


def button(side, thick, rgb, edge):
    """A round button as rows of 0xAARRGGBB: the colour, and its edge over it, inside the same circle."""
    whole, inner = disc(side), disc(side - 2 * thick) if side > 2 * thick else []
    rows = []
    for y in range(side):
        row = []
        for x in range(side):
            pixel = scaled(rgb, whole[y][x])
            if edge != rgb:
                u, v = x - thick, y - thick
                less = inner[v][u] if 0 <= u < len(inner) and 0 <= v < len(inner) else 0
                top, keep = scaled(edge, whole[y][x] - less), 255 - (whole[y][x] - less)
                pixel = sum((top >> s & 255) + nearest((pixel >> s & 255) * keep) << s for s in (24, 16, 8, 0))
            row.append(pixel)
        rows.append(row)
    return rows


def shadow(put, shape, scale, strength):
    """The shadow under a shape: black, lower than it, and not drawn where the shape itself is whole."""
    fallen = Shape(shape.x, shape.y + points(DOWN, scale), shape.w, shape.h, shape.r)
    for (x, y), m in blurred(fallen, min(points(SOFT, scale), SOFTEST)).items():
        if m and shape.at(x, y) < 255:
            put(x, y, nearest(strength * m) << 24)


def through(argb, m):
    """A pixel through a coverage."""
    return sum(nearest((argb >> shift & 255) * m) << shift for shift in (24, 16, 8, 0))


def points(n, scale):
    """A length in points as pixels, to the nearest, halves up."""
    return (2 * n * scale[0] + scale[1]) // (2 * scale[1])


def is_light(rgb):
    return 299 * (rgb >> 16 & 255) + 587 * (rgb >> 8 & 255) + 114 * (rgb & 255) >= 128000


def line_of(title, room, scale, rgb):
    """A title in the desktop's font of 13 points as {(x, y): 0xAARRGGBB} from the corner of its line, and the width and height of that; or None.
    The library's own tests draw with this second drawer, which shares nothing with it."""
    sys.path.insert(0, os.path.join(GLYPH, "tools"))
    import lines
    import pictures
    import reader
    with open(os.path.join(GLYPH, "fonts", "inter", "Inter-Regular.ttf"), "rb") as f:
        size = points(13 * 64, scale)
        face = lines.Face(reader.Font(f.read()), size)
    if room < 4 * face.width("n"):
        return None
    shown = face.shorten(title, room, False)
    wide, high = face.width(shown), face.height()
    beside, beyond = (size + 255) // 256, (size + 1023) // 1024
    pen = pictures.Pictures(face)
    pen.name = "title"
    canvas = pictures.Canvas(wide + 2 * beside, high + 2 * beyond, "BGRA", (0, 0, 0, 0), pictures.Shelf())
    canvas.text(pen, beside, beyond + face.ascent(), shown, (255, rgb >> 16, rgb >> 8 & 255, rgb & 255))
    return {(x - beside, y - beyond): p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3]
            for y, row in enumerate(canvas.px) for x, p in enumerate(row) if p[0]}, wide, high


def strip(put, left, top, wide, high, scale, look, own, focused, title, hung=False, letters=False):
    """The strip with its corner at left, top. Titles here are of signs that take one cell each."""
    ground, ink = look.desk, look
    if own is not None:
        ground, ink = own, LOOKS["light" if is_light(own) else "dark"]
    for y in range(high):
        for x in range(wide):
            put(left + x, top + y, 0xFF000000 | ground)
    step = max(1, points(1, scale))
    begin, gap = points(BUTTONS, scale) + high + points(GAP, scale), points(GAP, scale)
    signs = (wide - gap - begin) // (8 * step)
    if title and letters:
        made = line_of(title, wide - gap - begin, scale, ink.text if focused else ink.quiet)
        if made:
            pixels, long, tall = made
            at = min(max((wide - long) // 2, begin), wide - gap - long)
            for (x, y), argb in pixels.items():
                put(left + at + x, top + (high - tall) // 2 + y, argb)
    elif title and signs >= 4:
        if len(title) > signs:
            title = title[:signs - 1] + "\u2026"
        long = 8 * step * len(title)
        at = min(max((wide - long) // 2, begin), wide - gap - long)
        font, rgb = glyphs(), ink.text if focused else ink.quiet
        for i, sign in enumerate(title):
            for y in range(16 * step):
                for x in range(8 * step):
                    if font[ord(sign)][y // step] >> 7 - x // step & 1:
                        put(left + at + i * 8 * step + x, top + (high - 16 * step) // 2 + y, 0xFF000000 | rgb)
    side, thick = points(SIDE, scale), max(1, points(1, scale))
    for which in range(3):
        # A button that has no room is not there.
        if points(FIRST + which * NEXT, scale) + side > wide or side > high:
            break
        # The one that closes the window, and the one that lets it grow.
        inside, edge = {0: (ink.close, ink.close_edge), 2: (ink.grow, ink.grow_edge)}.get(which if focused else 1, (ink.off, ink.off))
        for y, row in enumerate(button(side, thick, inside, edge)):
            for x, pixel in enumerate(row):
                put(left + points(FIRST + which * NEXT, scale) + x, top + (high - side) // 2 + y, pixel)
    size = points(len(HUNG), scale)
    begin = points(BUTTONS, scale) + (high - size) // 2
    if hung and begin + size <= wide and size <= high:
        # Which point of the sign a pixel is in: the last one that begins at it or before it.
        point = [max(n for n in range(len(HUNG)) if points(n, scale) <= i) for i in range(size)]
        for y in range(size):
            for x in range(size):
                if HUNG[point[y]] >> 10 - point[x] & 1:
                    put(left + begin + x, top + (high - size) // 2 + y, 0xFF000000 | (ink.text if focused else ink.quiet))


def glass(behind, x, y, w, h, scale, tint, strength):
    """What is seen through a plate at x, y in the pattern `behind`, given as (kind, seed, width, height): two boxes of 2 soft + 1 ones in
    each direction, the edge going on outside, rounded once; then the tint over it. {(x, y) from the plate's corner: 0xRRGGBB}"""
    kind, seed, wide, high = behind
    soft = 883 * scale[0] // (100 * scale[1])
    weight = [2 * soft + 1 - abs(n) for n in range(-2 * soft, 2 * soft + 1)]
    whole, reach = sum(weight) ** 2, 2 * soft
    out = {}
    for shift in (16, 8, 0):
        value = lambda px, py: pattern(kind, seed, min(max(px, 0), wide - 1), min(max(py, 0), high - 1)) >> shift & 255
        lines = {}
        for py in range(y - reach, y + h + reach):
            line = [value(px, py) for px in range(x - reach, x + w + reach)]
            lines[py] = [sum(map(int.__mul__, weight, line[i:i + 2 * reach + 1])) for i in range(w)]
        for i in range(w):
            for j in range(h):
                total = sum(k * lines[y + j - reach + n][i] for n, k in enumerate(weight))
                mixed = nearest((2 * total + whole) // (2 * whole) * (255 - strength)) + nearest((tint >> shift & 255) * strength)
                out[i, j] = out.get((i, j), 0) | mixed << shift
    return out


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
    """The windows and popups from the back to the front, with X and Y from the corner of the screen, each after the number of the
    window that it is or stands on, or the layer of the panel."""
    faces, roots = [], []
    for words in lines:
        if words[0] == "window":
            faces.append(["window", None, words])
            roots.append(len(roots))
        elif words[0] == "popup":
            kind, on = words[1], int(words[2]) - 1
            if kind not in ("menu", "hint") or not 0 <= on < len(faces):
                raise SystemExit(f"draw: what is {words}?")
            under = faces[on][2]
            place = [str(int(words[3]) + int(under[1])), str(int(words[4]) + int(under[2]))]
            faces.append([kind, on, ["popup", *place, *words[5:]]])
            roots.append(roots[on])
        elif words[0] == "panel":
            if words[1] not in ("background", "below", "above", "overlay"):
                raise SystemExit(f"draw: what is {words}?")
            faces.append([words[1], None, ["panel", *words[2:]]])
            roots.append(words[1])

    def with_hints(i):
        found = [(roots[i], faces[i][2])]
        for j, (kind, on, _) in enumerate(faces):
            if kind == "hint" and on == i:
                found += with_hints(j)
        return found

    # A menu stands on the one before it, so the scene has them in order.
    layers = ["background", "below", "window", "above", "menu", "overlay"]
    windows = [face for face in faces if face[0] == "window"]
    if windows and "covers" in windows[-1][2][:(windows[-1][2] + ["title"]).index("title")]:
        # The one in front has the screen, and the panels over windows are under it.
        windows[-1][0] = "covering"
        layers.insert(4, "covering")
    return [words for layer in layers for i, face in enumerate(faces) if face[0] == layer for words in with_hints(i)]


def draw(scene):
    """The rows of the picture, as lists of 0xRRGGBB."""
    lines = [line.split() for line in scene.split("\n") if line.strip() and not line.startswith("#")]
    more = lines[0][3:] if lines and lines[0][0] == "screen" else ["no screen"]
    look, more = (LOOKS["light"], more[1:]) if more[:1] == ["light"] else (LOOKS["dark"], more)
    has_strips, more = more[:1] == ["strip"], more[more[:1] == ["strip"]:]
    is_round, more = more[:1] == ["round"], more[more[:1] == ["round"]:]
    scale, more = ((int(more[1]), int(more[2])), more[3:]) if more[:1] == ["scale"] else ((1, 1), more)
    letters, more = more[:1] == ["letters"], more[more[:1] == ["letters"]:]
    if more:
        raise SystemExit("draw: a scene begins with its screen")
    width, height = int(lines[0][1]), int(lines[0][2])
    rows = [[look.desk] * width for _ in range(height)]
    # Where the box of which window is in front of all but popups, and the window whose popup is being drawn.
    boxes, popup_of = {}, None
    # What was drawn so far: the layer if it is a panel, where, and its pattern.
    drawn = []

    def put(x, y, argb):
        if 0 <= x < width and 0 <= y < height and (popup_of is None or boxes.get((x, y)) != popup_of):
            rows[y][x] = over(argb, rows[y][x])

    def cut(shape):
        """`put` through the corners of a shape, or as it is."""
        return put if shape is None else lambda x, y, argb: put(x, y, through(argb, shape.at(x, y)))

    for root, words in in_order(lines[1:]) + [(None, words) for words in lines[1:] if words[0] not in ("window", "popup", "panel")]:
        popup_of = root if words[0] == "popup" else None
        if words[0] in ("window", "popup", "panel"):
            border = max(1, points(look.border, scale)) if words[0] == "window" else 0
            high = min(points(look.strip, scale), min(width, height) // 3) if words[0] == "window" and has_strips else 0
            left, top, w, h, seed = *map(int, words[1:5]), int(words[6])
            rest, colour, solid = words[7:], look.other, None
            if rest[:1] == ["focused"]:
                rest, colour = rest[1:], look.focused
            if rest[:1] == ["offer"]:
                ax, ay, aw, ah = map(int, rest[1:5])
                rest = rest[5:]
                b = max(1, points(2, scale))
                whole = Shape(ax, ay, aw, ah, points(look.round, scale) if is_round else 0)
                inside = Shape(ax + b, ay + b, aw - 2 * b, ah - 2 * b, whole.r - b)
                for y in range(ay, ay + ah):
                    for x in range(ax, ax + aw):
                        if inside.at(x, y) < 255:
                            put(x, y, through(0xFF000000 | look.focused, whole.at(x, y)))
            if rest[:1] == ["opaque"]:
                solid, rest = [int(n) for n in rest[1:5]], rest[5:]
            has_own, rest = rest[:1] == ["own"], rest[rest[:1] == ["own"]:]
            hung, rest = rest[:1] == ["hung"], rest[rest[:1] == ["hung"]:]
            covers, rest = rest[:1] == ["covers"], rest[rest[:1] == ["covers"]:]
            given = None
            if rest[:1] == ["in"]:
                given, rest = (int(rest[1]), int(rest[2])), rest[3:]
            plate = None
            if rest[:1] == ["plate"]:
                plate, rest = [int(n) for n in rest[1:6]] + [int(rest[6], 16), int(rest[7]), int(rest[8], 16)], rest[9:]
            own, title = None, ""
            if rest[:1] == ["colour"]:
                own, rest = int(rest[1], 16), rest[2:]
            if rest[:1] == ["title"]:
                title, rest = " ".join(rest[1:]), []
            if rest:
                raise SystemExit(f"draw: what is {rest}?")
            if covers:
                for y in range(height):
                    for x in range(width):
                        boxes.pop((x, y), None)
                        dx, dy = x - left, y - top
                        argb = pattern(words[5], seed, dx, dy) if 0 <= dx < w and 0 <= dy < h else 0xFF000000 | (look.desk if own is None else own)
                        if solid and solid[0] <= dx < solid[0] + solid[2] and solid[1] <= dy < solid[1] + solid[3]:
                            argb |= 0xFF000000
                        put(x, y, argb)
                continue
            # A window is as wide as its buttons need, up to two thirds of the screen, and what the content leaves free has the strip's colour.
            wide = max(w, min(points(BUTTONS, scale) + high, width * 2 // 3)) if high else w
            # What stands above the content, and how high the window is from there: no lower than a strip of its own.
            above, full = (0, max(h, high)) if has_own and high else (high, h)
            if given:
                wide, full = given[0], given[1] - above
            for y in range(top - above - border, top + full + border):
                for x in range(left - border, left + wide + border):
                    if popup_of is None or boxes.get((x, y)) != root:
                        boxes.pop((x, y), None)
            for y in range(high):
                for x in range(min(points(BUTTONS, scale) + high, wide)):
                    boxes[left + x, top - above + y] = root
            inside = None
            if is_round and words[0] == "window":
                radius = points(look.round, scale)
                whole = Shape(left - border, top - above - border, wide + 2 * border, above + full + 2 * border, radius)
                inside = Shape(left, top - above, wide, above + full, whole.r - border)
                shadow(put, whole, scale, look.strength[0 if colour == look.focused else 1])
                # The border is what lies between the two shapes; where the inner one is only partly there, what comes later covers it.
                for y in range(whole.y, whole.y + whole.h):
                    for x in range(whole.x, whole.x + whole.w):
                        if inside.at(x, y) < 255:
                            put(x, y, through(0xFF000000 | colour, whole.at(x, y)))
            elif is_round and words[0] == "popup":
                inside = Shape(left, top, w, h, points(look.menu_round, scale))
                shadow(put, inside, scale, look.strength[0])
            draw_on = cut(inside)
            if above:
                strip(draw_on, left, top - high, wide, high, scale, look, own, colour == look.focused, title, hung, letters)
            if plate:
                x, y, pw, ph, radius, tint, strength, plain = plate
                pw, ph = min(pw, w - x), min(ph, h - y)
                x, y = left + x, top + y
                under = [one for one in drawn if one[1] < x + pw and x < one[1] + one[3] and one[2] < y + ph and y < one[2] + one[4]]
                clear = under and all(one[0] == "background" and one[1] <= x and one[2] <= y and x + pw <= one[1] + one[3]
                                      and y + ph <= one[2] + one[4] for one in under) and 0 <= x <= width - pw and 0 <= y <= height - ph
                if clear:
                    _, bx, by, bw, bh, *kind = under[-1]
                    seen = glass((*kind, bw, bh), x - bx, y - by, pw, ph, scale, tint, strength)
                shape = Shape(x, y, pw, ph, radius)
                for i in range(pw):
                    for j in range(ph):
                        put(x + i, y + j, through(0xFF000000 | (seen[i, j] if clear else plain), shape.at(x + i, y + j)))
            drawn.append((root if words[0] == "panel" else None, left - border, top - above - border, wide + 2 * border,
                          above + full + 2 * border, words[5], seed))
            for y in range(-border - above, full + border):
                for x in range(-border, wide + border):
                    if 0 <= x < wide and -above <= y < 0:
                        continue
                    if is_round and not (0 <= x < wide and 0 <= y < full):
                        continue
                    if 0 <= x < wide and 0 <= y < full and (x >= w or y >= h):
                        draw_on(left + x, top + y, 0xFF000000 | (look.desk if own is None else own))
                        continue
                    if 0 <= x < min(w, wide) and 0 <= y < min(h, full):
                        argb = pattern(words[5], seed, x, y)
                        if solid and solid[0] <= x < solid[0] + solid[2] and solid[1] <= y < solid[1] + solid[3]:
                            argb |= 0xFF000000
                    else:
                        argb = 0xFF000000 | colour
                    draw_on(left + x, top + y, argb)
            if has_own and high:
                # The box is laid over the picture: its ground, and the buttons on it.
                strip(draw_on, left, top, min(points(BUTTONS, scale) + high, wide), high, scale, look, own, colour == look.focused, "", hung)
        elif words[0] == "dragged":
            left, top, w, h, seed = *map(int, words[1:5]), int(words[6])
            for y in range(h):
                for x in range(w):
                    put(left + x, top + y, pattern(words[5], seed, x, y))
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
                 "quiet = #101112\noff = #131415\nlabel1 = #161718\nclose_edge = #191a1b\nlabel4 = #1c1d1e\ngrow_edge = #1f2021\n"
                 "[light]\nstrip = #ffffff\n[window]\nborder = 3\nstrip = 30\nround = 9\nmenu_round = 8\n", "dark")
    assert (small.round, small.menu_round) == (9, 8)
    assert (small.quiet, small.off, small.close, small.close_edge, small.strip) == (0x101112, 0x131415, 0x161718, 0x191A1B, 30)
    assert (small.desk, small.focused, small.other, small.border) == (0x010203, 0x040506, 0x070809, 3)
    assert small.ink == {"#": 0xFF0A0B0C, "o": 0xFF0D0E0F}
    DESK, FOCUSED, OTHER, INK = LOOKS["dark"].desk, LOOKS["dark"].focused, LOOKS["dark"].other, LOOKS["dark"].ink
    assert (DESK, FOCUSED, OTHER, LOOKS["dark"].border) == (0x181825, 0x5294E2, 0x313244, 2)
    assert draw("screen 1 1 light\n") == [[0xE6E9EF]]
    # Three pixels across have a radius of 1, so the middle row and column are straight.
    assert disc(3)[1] == [255] * 3 and disc(2)[0][0] == disc(2)[1][1] and abs(disc(2)[0][0] - 255 * math.pi / 4) < 1
    # Against the same count done sample by sample.
    slow = sum((512 * 5 - 2 * i - 1) ** 2 + (512 * 3 - 2 * j - 1) ** 2 <= (512 * 5) ** 2 for i in range(256) for j in range(256))
    assert quarter(5)[0][2] == (2 * 255 * slow + 65536) // 131072 and quarter(5)[2][0] == quarter(5)[0][2]
    # A shadow of one whole pixel is the box three times over: 1 3 6 7 6 3 1 of 27 in each direction at a softness of 1.
    dot = blurred(Shape(0, 0, 1, 1, 0), 1)
    assert [dot[x, 0] for x in range(-3, 4)] == [(2 * 255 * k * 7 + 729) // 1458 for k in (1, 3, 6, 7, 6, 3, 1)] and len(dot) == 49
    # Far inside a large shape it is whole, and at a straight edge half.
    large = blurred(Shape(0, 0, 60, 60, 0), 4)
    assert large[30, 30] == 255 and large[0, 30] + large[-1, 30] == 255 and large[-12, 30] == 0 < large[-6, 30]
    twelve = disc(12)
    assert abs(sum(map(sum, twelve)) / 255 - math.pi * 36) < 0.1 and twelve == twelve[::-1] == [row[::-1] for row in twelve]
    assert twelve == [list(row) for row in zip(*twelve)] and twelve[0][0] == 0 and twelve[5][1:11] == [255] * 10
    assert [points(n, (5, 4)) for n in (14, 34, 54, 12)] == [18, 43, 68, 15] and points(66, (5, 4)) + 50 == 133
    assert not is_light(0x7F7F7F) and is_light(0x808080)
    assert button(12, 1, 0x000000, 0xFFFFFF)[5][5] == 0xFF000000 and button(12, 12, 0x000000, 0xFFFFFF)[5][5] == 0xFFFFFFFF
    dash = glyphs()[ord("-")]
    assert len(dash) == 16 and sum(1 for row in dash if row) in (1, 2)
    top = draw("screen 200 120 strip\nwindow 2 42 196 60 tiles 0 focused title abcd\n")
    assert top[0] == [FOCUSED] * 200 and top[2][2:198] == [DESK] * 196 and top[41][2:198] == [DESK] * 196
    # The first button is 14 from the side of the strip and 14 from its top, and 12 across.
    assert top[21][15] == DESK and top[21][16] != DESK and top[21][27] != DESK and top[21][28] == DESK
    assert top[15][22] == DESK and top[16][22] != DESK and top[27][22] != DESK and top[28][22] == DESK
    # The title of 32 would begin at 82 of 196, which is the box's: it begins at 114.
    inked = [x for x in range(200) if any(row[x] == LOOKS["dark"].text for row in top[2:42])]
    assert 2 + 114 <= inked[0] < 2 + 122 and inked[-1] < 2 + 146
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
    # What is dragged lies over windows and menus, is cut at the edge, and lets through what is under it.
    hung = draw("screen 5 3\nwindow 1 1 3 1 tiles 1\npopup menu 1 0 0 1 1 tiles 2\ndragged -1 1 4 9 tiles 3\n")
    row = lambda seed, x: pattern("tiles", seed, x, 0) & 0xFFFFFF
    assert hung[1] == [row(3, 1), row(3, 2), row(3, 3), row(1, 2), OTHER], hung[1]
    lit = draw("screen 40 40\nwindow 0 0 40 40 tiles 1\ndragged 4 4 32 32 glass 5\n")
    below, above = [pattern("tiles", 1, x, 8) & 0xFFFFFF for x in range(40)], [pattern("glass", 5, x - 4, 4) & 0xFFFFFF for x in range(40)]
    assert lit[3] == [pattern("tiles", 1, x, 3) & 0xFFFFFF for x in range(40)] and lit[8][:4] == below[:4]
    assert any(lit[8][x] not in (below[x], above[x]) for x in range(4, 36))
    # Glass: one light pixel of a wall is seen as the square of 1 2 3 2 1, of 81; the tint is over it, and a window in the way is no glass.
    held = pattern
    globals()["pattern"] = lambda kind, seed, x, y: 0xFFFFFFFF if (x, y) == (6, 6) else 0xFF000000
    lit = glass(("tiles", 0, 13, 13), 0, 0, 13, 13, (12, 100), 0, 0)
    tinted = glass(("tiles", 0, 13, 13), 6, 6, 1, 1, (12, 100), 0xFF0000, 51)
    globals()["pattern"] = held
    assert [lit[x, 6] & 255 for x in range(3, 10)] == [round(255 * 3 * k / 81) for k in (0, 1, 2, 3, 2, 1, 0)] and lit[4, 4] == 0x030303
    assert tinted == {(0, 0): nearest(28 * 204) * 0x010101 + (51 << 16)}
    wall, dock = "panel background 0 0 40 20 tiles 1\n", "panel above 5 5 20 10 glass 1 plate 2 2 30 6 3 ffffff 128 123456\n"
    clear, hidden = draw("screen 40 20\n" + wall + dock), draw("screen 40 20\n" + wall + "window 24 12 4 4 tiles 1\n" + dock)
    bare = draw("screen 40 20\npanel below 0 0 40 20 tiles 1\n" + dock)
    assert clear[8][12] != hidden[8][12] == bare[8][12] and clear[4] == hidden[4] and clear[14][5:20] == hidden[14][5:20]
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
