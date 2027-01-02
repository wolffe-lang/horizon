"""Runs a program against a case table: check.py [--random N] TABLE -- PROGRAM [ARGUMENT...]. README.md says how."""
import os
import random
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
HIDDEN = ("want", "most")
SAME = 5  # how many wrong cases are printed


def read(text):
    """The cases of a table: name to lines."""
    cases, lines = {}, None
    for line in text.split("\n"):
        if not line or line.startswith("#"):
            continue
        if line.startswith("case "):
            name = line[5:]
            if name in cases:
                raise ValueError(f"two cases are called {name}")
            lines = cases[name] = []
        else:
            lines.append(line)
    return cases


def answers(program, cases):
    """What a program says for each case. It is given a table without the answers."""
    with tempfile.NamedTemporaryFile("w", suffix=".cases") as f:
        for name, lines in cases.items():
            f.write("\n".join([f"case {name}", *(l for l in lines if l.split()[0] not in HIDDEN)]) + "\n\n")
        f.flush()
        done = subprocess.run([*program, f.name], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=300)
    if done.returncode != 0:
        raise ValueError(f"the program ended with {done.returncode}: {done.stderr[:1000]}")
    return read(done.stdout)


def menus(lines):
    """The two menus of a case of `changes`."""
    out = {}
    for l in lines:
        if l in ("was", "now"):
            here = out[l] = []
        elif l.startswith("item "):
            _, id, inside, kind, state, label = l.split(" ", 5)
            here.append((int(id), int(inside), kind, state, label))
        elif l.startswith("many "):
            first, last, inside, size = map(int, l.split()[1:])
            here += [(n, inside, "action", "enabled", "x" * size) for n in range(first, last + 1)]
    return out["was"], out["now"]


class Menu:
    """A shell's copy: each item's fields, and the order inside each submenu."""

    def __init__(self, items):
        self.items, self.order = {}, {0: []}
        for item in items:
            self.put(item[0], item[1], 0, *item[2:])

    def there(self, inside):
        return inside == 0 or inside in self.items and self.items[inside][1] == "submenu"

    def put(self, id, inside, before, kind, state, label):
        if not self.there(inside):
            raise ValueError(f"put {id}: {inside} is no submenu that is there")
        up = inside
        while up:
            if up == id:
                raise ValueError(f"put {id}: it would be inside itself")
            up = self.items[up][0]
        if id in self.items:
            self.order[self.items[id][0]].remove(id)
        self.items[id] = (inside, kind, state, label)
        row = self.order.setdefault(inside, [])
        if before and before not in row:
            raise ValueError(f"put {id}: {before} is not in {inside}")
        row.insert(row.index(before) if before else len(row), id)
        if kind != "submenu" and self.order.get(id):
            raise ValueError(f"put {id}: it still has items inside")

    def remove(self, id):
        if id not in self.items:
            raise ValueError(f"remove {id}: it is not there")
        for other in list(self.order.get(id, [])):
            self.remove(other)
        self.order.pop(id, None)
        self.order[self.items.pop(id)[0]].remove(id)

    def whole(self):
        return self.items, {k: v for k, v in self.order.items() if v}


def wrong_changes(lines, said):
    """What is wrong with the messages said for a case of `changes`, or nothing."""
    was, now = menus(lines)
    most = [l.split()[1:] for l in lines if l.startswith("most ")]
    menu = Menu(was)
    puts = removes = 0
    kind, size, count = None, 0, 0
    for l in said:
        if l in ("items", "removed"):
            kind, size, count = l, 20, 0
            continue
        word, *rest = l.split(" ", 6)
        if (word, kind) not in (("put", "items"), ("remove", "removed")):
            return f"{l[:60]!r} in the wrong message"
        count += 1
        if word == "put":
            puts += 1
            size += 36 + -(-len(rest[5].encode()) // 4) * 4
        else:
            removes += 1
            size += 4
        if count > (256 if word == "put" else 1024) or -(-size // 8) * 8 > 65536:
            return f"a message is too large: {count} entries, {size} bytes"
        try:
            if word == "put":
                menu.put(int(rest[0]), int(rest[1]), int(rest[2]), *rest[3:])
            else:
                menu.remove(int(rest[0]))
        except ValueError as e:
            return str(e)
    if menu.whole() != Menu(now).whole():
        return "the menu is another one afterwards"
    if most and (puts > int(most[0][0]) or removes > int(most[0][1])):
        return f"{puts} put and {removes} removed, more than {' '.join(most[0])}"


def wrong_popups(lines, said):
    """What can never be right in an answer to `popups`, whatever the reference says, or nothing."""
    x, y, w, h = map(int, lines[0].split()[1:])
    left, top = map(int, lines[1].split()[1:])
    wishes = [l.split()[1:] for l in lines if l.startswith("popup ")]
    if len(wishes) != len(said):
        return f"{len(said)} answers for {len(wishes)} popups"
    for wish, answer in zip(wishes, said):
        *box, side = answer.split()
        px, py, pw, ph = map(int, box)
        ax, ay, aw, ah = map(int, wish[:4])
        gap, ww, wh = map(int, wish[6:])
        px, py, ax, ay = px + left, py + top, ax + left, ay + top
        if pw < 1 or ph < 1 or pw > ww or ph > wh:
            return f"{answer}: a size of 0, or more than was asked for"
        if px < x or py < y or px + pw > x + w or py + ph > y + h:
            return f"{answer}: not inside the area"
        space = {"below": y + h - max(y, ay + ah + gap), "above": min(y + h, ay - gap) - y,
                 "right": x + w - max(x, ax + aw + gap), "left": min(x + w, ax - gap) - x}[wish[4]]
        if side != wish[4] and (wh if side in ("below", "above") else ww) <= space:
            return f"{answer}: it fits on the side that was wanted"


def made_up(table, count, seed=1):
    """Cases made by chance, the same ones for the same seed."""
    r = random.Random(f"{table} {seed}")
    pick = r.choice

    def tree():
        ids, out = r.sample(range(1, 12), r.randint(0, 9)), []

        def fill(inside, depth):
            while ids and r.random() < 0.7:
                id = ids.pop()
                kind = pick(["action", "check", "submenu", "submenu"]) if depth < 4 else "action"
                out.append(f"item {id} {inside} {kind} {pick(['enabled', 'none'])} {pick(['A', 'B b', 'C'])}")
                if kind == "submenu":
                    fill(id, depth + 1)

        fill(0, 0)
        return out

    for n in range(count):
        out = []
        if table == "panels":
            w, h = r.randint(50, 3000), r.randint(50, 2000)
            out.append(f"output {w} {h}")
            for i in range(r.randint(1, 6)):
                edge = pick(["top", "bottom", "left", "right", "middle", "everywhere"])
                a, b = r.randint(1, w), r.randint(1, h)
                if edge in ("top", "bottom") and r.random() < 0.5 or edge == "everywhere":
                    a = 0
                if edge in ("left", "right") and r.random() < 0.5 or edge == "everywhere":
                    b = 0
                keep = pick([0, r.randint(1, 400)]) if edge in ("top", "bottom", "left", "right") else 0
                out.append(f"panel p{i} {edge} {pick(['start', 'centre', 'end_edge'])} {r.randint(-40, 40)} {r.randint(-40, 40)} {a} {b} {keep}")
        elif table == "spots":
            for _ in range(5):
                edge = pick(["top", "bottom", "left", "right", "middle", "everywhere"])
                out.append(f"spot {edge} {pick([0, 0, r.randint(1, 9)])} {pick([0, 0, r.randint(1, 9)])} {pick([0, r.randint(1, 9)])}")
        elif table == "sizes":
            two = lambda low: f"{r.randint(low, 2)} {r.randint(low, 2)}"
            out = [f"place {two(0)}", f"pending {pick(['none', two(0)])}", f"accepted {two(1)}", f"accepts {pick(['none', two(1)])}", f"picture {two(1)}"]
        elif table == "changes":
            out = ["was", *tree(), "now", *tree()]
        elif table == "choices":
            revision, there = 0, {}
            for _ in range(r.randint(3, 25)):
                what = r.random()
                if what < 0.4:
                    id = r.randint(1, 4)
                    kind = pick(["action", "check", "submenu", "separator"])
                    if there.get(id) == "submenu":
                        kind = "submenu"
                    inside = pick([0, 0, *(i for i, k in there.items() if k == "submenu" and i < id)])
                    there[id] = kind
                    out.append(f"put {id} {inside} {kind} {pick(['none', 'enabled', 'enabled', 'enabled+dangerous'])}")
                elif what < 0.5:
                    leaves = [i for i, k in there.items() if k != "submenu"]
                    if leaves:
                        id = pick(leaves)
                        del there[id]
                        out.append(f"remove {id}")
                elif what < 0.7:
                    revision += 1
                    out.append("commit")
                elif what < 0.99:
                    out.append(f"choose {r.randint(1, 4)} {r.randint(0, revision + 1)}")
                else:
                    out.append("close")
        elif table == "popups":
            w, h = r.randint(1, 3000), r.randint(1, 2000)
            x, y = r.randint(-3000, 3000), r.randint(-2000, 2000)
            out = [f"area {x} {y} {w} {h}", f"parent {x + r.randint(-w, 2 * w)} {y + r.randint(-h, 2 * h)}"]
            for _ in range(5):
                anchor = [r.randint(-w, w), r.randint(-h, h), pick([0, r.randint(0, 100), r.randint(0, 2 * w)]), pick([0, r.randint(0, 100), r.randint(0, 2 * h)])]
                size = [pick([r.randint(1, w), r.randint(1, 2 * w), 16384]), pick([r.randint(1, h), r.randint(1, 2 * h), 16384])]
                out.append(" ".join(map(str, ["popup", *anchor, pick(["below", "above", "right", "left"]), pick(["start", "centre", "end_edge"]),
                                              pick([0, r.randint(-20, 20), r.randint(-1024, 1024)]), *size])))
        elif table == "focus":
            out, t, on = ["focused 1"], 1000, 1
            for _ in range(r.randint(1, 12)):
                t += pick([1, 10, 50, 99, 100, 101, 300])
                what = pick(["over", "over", "move", "press", "key"])
                if what == "over":
                    on = pick([w for w in range(4) if w != on])
                out.append(f"{what} {t}" + (f" {on}" if what == "over" else ""))
            out.append(f"until {t + pick([0, 99, 100, 500])}")
        elif table == "title":
            w, h, box, right = r.randint(40, 1000), pick([0, 40, 60]), pick([0, 40, 120]), r.random() < 0.5
            out = [f"window {w} {h} {0 if right else box} {box if right else 0} {pick(['own', 'own', 'own', 'plain'])}"]
            where = lambda: f"{pick([0, box - 1, box, w - box - 1, w - box, w - 1, r.randrange(w)]) % w} {pick([0, 1, r.randint(0, 79), abs(h - 1), h])}"
            for _ in range(r.randint(3, 15)):
                what = pick(["control", "at", "at", "at", "drag", "hung", "answers", "close", "close super"])
                more = {"control": lambda: f" {r.randint(-50, w)} {r.randint(-10, 50)} {r.randint(0, w)} {r.randint(0, 60)}", "at": lambda: " " + where(),
                        "drag": lambda: f" {where()} {where()}"}.get(what, str)
                out.append(what + more())
        elif table == "double_click":
            out, t = [f"scale {r.randint(1, 4)} {r.randint(1, 4)}"], 1000
            for _ in range(12):
                t += pick([-1, 0, 1, 10, 399, 400, 401])
                device, window = pick([2, 2, 3]), pick([1, 1, 1, 2, 0])
                x, y = r.randint(10, 20), r.randint(10, 20)
                out.append(f"press {t} {device} {window} {x} {y}")
                if r.random() < 0.12:
                    out.append(pick(["move", "cancel"]))
                out.append(f"release {pick([device, device, device, 4])}")
        elif table == "switch":
            live = r.sample(range(1, 100), r.randint(0, 10))
            recent = r.sample(live, len(live))
            out = [" ".join(map(str, ["stack", *live])), " ".join(map(str, ["recent", *recent])),
                   f"focus {pick([0, *recent])}"]
            out += r.choices(["next", "previous", "escape", "release"], [4, 3, 1, 1], k=15)
        elif table == "halves":
            width, height = [(800, 600), (3840, 2160)][n % 2]
            num, den = [(1, 1), (3, 2), (2, 1)][n // 2 % 3]
            x, y = r.randrange(width // 4), r.randrange(height // 4)
            w, h = width - x - r.randrange(width // 4), height - y - r.randrange(height // 4)
            out = [f"output {width} {height} {num} {den}", f"room {x} {y} {w} {h}", "at 0", f"at {width - 1}",
                   f"at {pick([1, width - 2, x, x + w - 1, r.randrange(width)])}", f"back {r.randint(1, width)} {r.randint(1, height)}"]
            for side in ("left", "right"):
                dx = r.randrange(w // 2)
                dy = pick([r.randrange(h), 42 * num // den - 1, 42 * num // den])
                out.append(f"take {side} {dx} {dy}")
        elif table == "edges":
            x, y, w, h = r.randint(-200, 900), r.randint(-50, 900), r.randint(1, 900), r.randint(1, 700)
            least = lambda size: pick([0, r.randint(0, size), r.randint(0, 2 * size)])
            out = [f"window {x} {y} {w} {h}", f"takes {r.randint(0, 4)} {r.randint(0, 10)} {r.randint(0, 32)}",
                   f"limits {least(w)} {least(h)} {pick([0, 0, least(w)])} {pick([0, 0, least(h)])} {pick([0, 30, y, y + 10])}"]
            near = lambda start, size: pick([start, start + size]) + r.randint(-12, 34) if r.random() < 0.8 else r.randint(start, start + size)
            named = lambda: pick(["left", "right", "top", "bottom", "left+top", "left+bottom", "right+top", "right+bottom"])
            for _ in range(12):
                a, b = r.randrange(w), r.randrange(h)
                out.append(pick([f"at {near(x, w)} {near(y, h)}"] * 3 + [f"super {x + a} {y + b}", f"fit {named()} {r.randint(1, 900)} {r.randint(1, 700)}",
                                 f"pull {named()} {x} {y} {x + r.randint(-900, 900)} {y + r.randint(-900, 900)}"]))
        elif table == "tiles":
            size = lambda: f"{r.randint(0, 40)} {r.randint(0, 30)} {pick([r.randint(60, 400), 800, 1280, 2560])} {pick([r.randint(60, 400), 600, 1024, 1440])}"
            room = lambda: f"room {size()} {pick([0, 1, 12, 13])} {least}"
            least = pick(["1 1", "50 30", "160 120", "160 120"])
            low = lambda: pick(["0 0", "0 0", f"{r.randint(1, 500)} {r.randint(1, 400)}"])
            here = lambda: r.randint(1, 14)
            side = lambda: pick(["left", "right", "up", "down"])
            place = lambda: f"{r.randint(-20, 1300)} {r.randint(-20, 1050)}"
            some = (lambda: f"open {here()} {low()}", lambda: f"open_at {here()} {low()} {place()}", lambda: f"close {here()}", lambda: f"focus {here()}",
                    lambda: f"move {here()} {side()}", lambda: f"swap {here()} {side()}", lambda: f"resize {here()} {side()} {pick([1, 60, r.randint(1, 900)])}",
                    lambda: f"ask {here()} {side()}", lambda: f"at {place()}", lambda: "even", lambda: f"turn {here()}", lambda: f"promote {here()}",
                    lambda: f"gather {here()}", lambda: f"spread {here()}", lambda: f"next {here()}", lambda: f"previous {here()}",
                    lambda: f"needs {here()} {low()}", room, lambda: f"look {here()} {side()}", lambda: f"shift {here()} {side()}", lambda: f"top {here()}", lambda: f"bottom {here()}",
                    lambda: f"form {pick(['tree', 'main', 'main', 'one'])}", lambda: f"mains {r.randint(1, 4)}", lambda: f"side {side()}")
            out = [room()]
            for make in r.choices(some, [6, 6, 4, 3, 6, 4, 5, 2, 2, 1, 2, 1, 2, 2, 1, 1, 1, 1, 3, 7, 3, 3, 3, 1, 1], k=42):
                out += [make(), "show"]
        yield f"made-up-{n}", out


def check(path, program, count=0):
    """Runs the program. Gives how many cases there were, and what is wrong."""
    table = os.path.basename(path)
    with open(path) as f:
        cases = read(f.read())
    more = dict(made_up(table, count))
    if more and table != "changes":
        known = answers([sys.executable, "-I", os.path.join(HERE, "reference.py"), table], more)
        for name in more:
            more[name] = more[name] + [f"want {l}" for l in known[name]]
    cases |= more
    try:
        said = answers([*program], cases)
    except ValueError as e:
        return len(cases), [str(e)]
    wrong = [f"{name}: there is no such case" for name in said if name not in cases]
    for name, lines in cases.items():
        if name not in said:
            wrong.append(f"{name}: no answer")
        elif table == "changes":
            if (bad := wrong_changes(lines, said[name])) is not None:
                wrong.append(f"{name}: {bad}")
        elif (want := [l[5:] for l in lines if l.startswith("want ")]) != said[name]:
            wrong.append(f"{name}: wanted {want}, got {said[name]}")
        elif table == "popups" and (bad := wrong_popups(lines, said[name])):
            wrong.append(f"{name}: {bad}")
    return len(cases), wrong


def main():
    args = sys.argv[1:]
    count = 0
    if args[:1] == ["--random"] and len(args) > 1:
        count, args = int(args[1]), args[2:]
    if len(args) < 3 or args[1] != "--":
        sys.exit("usage: check.py [--random N] TABLE -- PROGRAM [ARGUMENT...]")
    cases, wrong = check(args[0], args[2:], count)
    for line in wrong[:SAME]:
        print(line)
    print(f"{len(wrong)} wrong in {cases} cases" if wrong else f"{cases} cases")
    sys.exit(1 if wrong else 0)


if __name__ == "__main__":
    main()
