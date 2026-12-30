"""The rules of README.md, as plainly as they can be written: reference.py TABLE PATH. It prints the answers to the cases in PATH."""
import collections
import sys

SIDES = ("left", "right")
EDGES = ("top", "bottom", "left", "right")


def spots(lines):
    for l in lines:
        _, edge, *sizes = l.split()
        w, h, keep = map(int, sizes)
        if edge == "middle":
            good = w > 0 and h > 0
        elif edge == "everywhere":
            good = w == 0 and h == 0
        elif edge in SIDES:
            good = w > 0
        else:
            good = h > 0
        if keep > 0 and edge not in EDGES:
            good = False
        yield "ok" if good else "bad_spot"


Panel = collections.namedtuple("Panel", "name edge align gap inset w h keep")


def along(align, start, room, size, inset):
    """Where a length begins on a line, and how long it is."""
    end = start + room
    if size == 0:
        return start + inset, max(1, room - 2 * inset)
    return begin(align, start, end, room, size, inset), size


def begin(align, start, end, room, size, inset):
    if align == "start":
        return start + inset
    if align == "end_edge":
        return end - size - inset
    return start + (room - size) // 2 + inset


def place(p, room):
    x, y, w, h = room
    if p.edge == "middle":
        return *flat(along("centre", x, w, p.w, p.inset), along("centre", y, h, p.h, p.gap)),
    if p.edge in SIDES:
        top, height = along(p.align, y, h, p.h, p.inset)
        return (x + p.gap if p.edge == "left" else x + w - p.w - p.gap), top, p.w, height
    left, width = along(p.align, x, w, p.w, p.inset)
    return left, (y + p.gap if p.edge == "top" else y + h - p.h - p.gap), width, p.h


def flat(across, down):
    return across[0], down[0], across[1], down[1]


def strip(keep, left, whole):
    """How much of a length may be taken."""
    return min(keep, left - (whole + 1) // 2)


def panels(lines):
    _, w, h = lines[0].split()
    whole = room = (0, 0, int(w), int(h))
    all, where = [], {}
    for l in lines[1:]:
        _, name, edge, align, *rest = l.split()
        all.append(Panel(name, edge, align, *map(int, rest)))
    for p in all:
        if p.keep:
            where[p.name] = place(p, room)
            x, y, w, h = room
            n = strip(p.keep, w, whole[2]) if p.edge in SIDES else strip(p.keep, h, whole[3])
            room = {"left": (x + n, y, w - n, h), "right": (x, y, w - n, h), "top": (x, y + n, w, h - n), "bottom": (x, y, w, h - n)}[p.edge]
    for p in all:
        if p.edge == "everywhere":
            where[p.name] = whole
        elif p.name not in where:
            where[p.name] = place(p, room)  # what is left
        yield " ".join(map(str, (p.name, *where[p.name])))
    yield " ".join(map(str, ("room", *room)))


def sizes(lines):
    said = {}
    for l in lines:
        what, *rest = l.split()
        said[what] = None if rest == ["none"] else tuple(map(int, rest))
    place, pending, accepted, accepts = (said[k] for k in ("place", "pending", "accepted", "accepts"))
    newest = pending or place
    configure = accepts or accepted
    wanted = tuple(chosen or given for chosen, given in zip(newest, configure))
    yield "ok" if said["picture"] == wanted else "bad_size"


def changes(lines):
    """Removes what goes, then sets every row right from its last item to its first, an outer row before the inner ones."""
    was, now = {}, {}
    for l in lines:
        what, *rest = l.split(" ", 5)
        if what in ("was", "now"):
            here = was if what == "was" else now
        elif what == "item":
            here[int(rest[0])] = (int(rest[1]), *rest[2:])
        else:
            first, last, inside, size = map(int, rest)
            here.update({n: (inside, "action", "enabled", "x" * size) for n in range(first, last + 1)})

    def gone(id):
        """Also a submenu that becomes something else: it could not keep what is inside."""
        while id:
            if id not in now or was[id][1] == "submenu" != now[id][1]:
                return True
            id = was[id][0]
        return False

    leaving = [id for id in was if gone(id) and not gone(was[id][0])]
    for i, id in enumerate(leaving):
        if i % 1024 == 0:
            yield "removed"
        yield f"remove {id}"
    have = {id: item for id, item in was.items() if not gone(id)}
    rows = collections.defaultdict(list)
    for id, item in have.items():
        rows[item[0]].append(id)
    wanted = collections.defaultdict(list)
    for id, item in now.items():
        wanted[item[0]].append(id)
    size = count = 0
    for inside in [0, *(id for id, item in now.items() if item[1] == "submenu")]:
        before = 0
        for id in reversed(wanted[inside]):
            row = rows[inside]
            after = -1
            if id in have and have[id][0] == inside:
                at = row.index(id)
                after = row[at + 1] if at + 1 < len(row) else 0
            if after != before or have.get(id) != now[id]:
                if id in have:
                    rows[have[id][0]].remove(id)
                row.insert(row.index(before) if before else len(row), id)
                have[id] = now[id]
                more = 36 + (len(now[id][3].encode()) + 3) // 4 * 4
                if count == 0 or size + more > 65536 or count == 256:
                    yield "items"
                    size, count = 20, 0
                size += more
                count += 1
                yield " ".join(map(str, ("put", id, inside, before, *now[id][1:])))
            before = id


def choices(lines):
    """Keeps for each item the revision at which it was last new."""
    here, seen, born, remade = {}, {}, {}, set()
    revision, open = 0, True

    def remove(id):
        for other in [o for o, item in here.items() if item[0] == id]:
            remove(other)
        del here[id]
        remade.add(id)

    for l in lines:
        what, *rest = l.split()
        if what == "put":
            state = rest[3].split("+")
            here[int(rest[0])] = (int(rest[1]), rest[2], "enabled" in state, "dangerous" in state)
        elif what == "remove":
            remove(int(rest[0]))
        elif what == "close":
            open = False
        elif what == "commit":
            revision += 1
            for id, (inside, kind, enabled, danger) in here.items():
                old, fresh = seen.get(id), id in remade
                if old is None or fresh or kind != old[1] or danger and not old[3]:
                    born[id] = revision
            seen, remade = dict(here), set()
        else:
            id, asked = map(int, rest)
            item, since = seen.get(id), born.get(id, 0)
            good = open and item and item[2] and item[1] in ("action", "check", "choice") and since <= asked <= revision
            yield "chosen" if good else "nothing"


def into(at, low, high):
    return max(low, min(at, high))


def away(wanted, gap, length, anchor, size, low, high):
    """Away from the anchor: where the popup begins, how long it is, and its side."""
    before, after = ("left", "right") if wanted in SIDES else ("above", "below")
    line = {before: into(anchor - gap, low, high), after: into(anchor + size + gap, low, high)}
    space = {before: line[before] - low, after: high - line[after]}
    whole = high - low
    other = before if wanted == after else after
    if length <= space[wanted]:
        side = wanted
    elif length <= space[other]:
        side = other
    else:
        side = other if space[other] > space[wanted] else wanted
        if 4 * space[side] < whole:
            side, length = wanted, min(length, whole)
        else:
            length = space[side]
    at = line[side] - length if side == before else line[side]
    at = into(at, low, high - length)
    return at, length, side


def beside(align, breadth, anchor, size, low, high):
    """Along the side: where the popup begins, and how broad it is."""
    at = {"start": anchor, "end_edge": anchor + size - breadth, "centre": anchor + (size - breadth) // 2}[align]
    breadth = min(breadth, high - low)
    return into(at, low, high - breadth), breadth


def popups(lines):
    x0, y0, w0, h0 = map(int, lines[0].split()[1:])
    parent = tuple(map(int, lines[1].split()[1:]))
    for l in lines[2:]:
        _, ax, ay, aw, ah, side, align, gap, w, h = l.split()
        across = (int(ax) + parent[0], int(aw), x0, x0 + w0)
        down = (int(ay) + parent[1], int(ah), y0, y0 + h0)
        if side in SIDES:
            x, w, side = away(side, int(gap), int(w), *across)
            y, h = beside(align, int(h), *down)
        else:
            y, h, side = away(side, int(gap), int(h), *down)
            x, w = beside(align, int(w), *across)
        yield " ".join(map(str, (x - parent[0], y - parent[1], w, h, side)))


def focus(lines):
    focused = int(lines[0].split()[1])
    on, due = focused, 0
    for l in lines[1:]:
        what, *rest = l.split()
        t = int(rest[0])
        if due and due <= t:
            focused, now, due = on, due, 0
            yield f"focus {now} {focused}"
        if what == "over":
            on = int(rest[1])
            if on in (0, focused):
                due = 0
                continue
        elif what == "move" and due:
            pass
        elif what in ("press", "key") and due:
            focused, due = on, 0
            yield f"focus {t} {focused}"
            continue
        else:
            continue
        due = t + 100


def title(lines):
    _, w, h, left, right, whose = lines[0].split()
    w, h, left, right = map(int, (w, h, left, right))
    controls, hung = [], False

    def at(x, y):
        if y >= h:
            return "content"
        if x < left or x >= w - right:
            return "box"
        for cx, cy, cw, ch in controls:
            if cx <= x < cx + cw and cy <= y < cy + ch and whose == "own" and not hung:
                return "control"
        return "move"

    for l in lines[1:]:
        what, *rest = l.split()
        if what == "control":
            controls.append(tuple(map(int, rest)))
        elif what in ("hung", "answers"):
            hung = what == "hung"
        elif what == "close":
            yield "ends" if hung or rest else "asks"
        else:
            x, y, *_ = map(int, rest)  # where it began decides
            yield at(x, y)


def edges(lines):
    names = ("left", "right", "top", "bottom")
    say = lambda a, b: "+".join(n for n in (a, b) if n) or "none"

    def free(axis, low, high):
        return axis if not 0 < high <= low else None

    def ends(at, start, size, border, beyond):
        # Which end of the frame this place is at, along one direction; None in between, False beyond both.
        if not start - beyond <= at < start + size + beyond:
            return False
        return 0 if at < start + border else 1 if at >= start + size - border else None

    for l in lines:
        what, *rest = l.split()
        n = [int(word) for word in rest if word not in ("none",) and word[0] not in "lrtb"]
        if what == "window":
            x, y, w, h = n
        elif what == "takes":
            border, beyond, corner = n
        elif what == "limits":
            low, high, top = n[:2], n[2:4], n[4]
        elif what == "at":
            both = [ends(n[0], x, w, border, beyond), ends(n[1], y, h, border, beyond)]
            if False in [b if b is None or b is False else None for b in both] or both == [None, None]:
                yield "none"
                continue
            for i, (at, start, size) in enumerate(((n[0], x, w), (n[1], y, h))):
                if both[i] is None:
                    part = min(corner, size // 2)
                    both[i] = 0 if at - start < part else 1 if start + size - at <= part else None
            yield say(*(free(names[2 * i + e], low[i], high[i]) if e is not None else None for i, e in enumerate(both)))
        elif what == "super":
            found = []
            for at, start, size in ((n[0], x, w), (n[1], y, h)):
                found.append(0 if 3 * (at - start) < size else 2 if 3 * (at - start) >= 2 * size else 1)
            if found == [1, 1]:
                found = [0 if 2 * (at - start) < size else 2 for at, start, size in ((n[0], x, w), (n[1], y, h))]
            yield say(*(free(names[2 * i + f // 2], low[i], high[i]) if f != 1 else None for i, f in enumerate(found)))
        else:
            taken = rest[0].split("+")
            # Each direction as where it begins and ends.
            spans = []
            for i, (start, size) in enumerate(((x, w), (y, h))):
                first, last = start, start + size
                if what == "fit":
                    if names[2 * i] in taken:
                        first = last - n[i]
                    else:
                        last = first + n[i]
                else:
                    far = n[2 + i] - n[i]
                    limit = lambda s: max(min(s, high[i]) if high[i] else s, low[i])
                    if names[2 * i] in taken:
                        to = first + far
                        if i == 1:
                            to = max(to, min(top, first))
                        first = last - limit(last - to)
                    elif names[2 * i + 1] in taken:
                        last = first + limit(size + far)
                spans.append((first, last - first))
            yield f"{spans[0][0]} {spans[1][0]} {spans[0][1]} {spans[1][1]}"


def switch(lines):
    """Cycle without changing history until release; promote only the selection."""
    frozen = None
    for line in lines:
        verb, *args = line.split()
        if verb == "stack":
            stack = [int(w) for w in args]
        elif verb == "recent":
            recent = [int(w) for w in args]
        elif verb == "focus":
            focus = int(args[0])
        else:
            if verb in ("next", "previous") and len(recent) > 1:
                if frozen is None:
                    frozen = (focus, stack[:])
                if focus in recent:
                    forward = verb == "next"
                    focus = recent[(recent.index(focus) + (1 if forward else -1)) % len(recent)]
                else:
                    focus = recent[0 if verb == "next" else -1]
                stack = [w for w in frozen[1] if w != focus] + [focus]
            elif verb == "escape" and frozen is not None:
                focus, stack = frozen
                frozen = None
            elif verb == "release" and frozen is not None:
                recent.remove(focus)
                recent.insert(0, focus)
                frozen = None
            yield " ".join(map(str, [focus, ":", *stack]))


def double_click(lines):
    from math import dist

    prior = current = None
    for line in lines:
        verb, *args = line.split()
        args = list(map(int, args))
        if verb == "scale":
            numerator, denominator = args
            radius = 4 * numerator / denominator
            prior = current = None
        elif verb == "press":
            current = args if args[2] else None
            if current is None:
                prior = None
        elif verb in ("move", "cancel"):
            prior = current = None
        else:
            if current is None or args != current[1:2]:
                prior = current = None
                yield "nothing"
                continue
            match = prior is not None and prior[1:3] == current[1:3] and 0 <= current[0] - prior[0] <= 400
            if match and dist(prior[3:], current[3:]) <= radius:
                yield f"toggle {current[2]}"
                prior = None
            else:
                yield "nothing"
                prior = current
            current = None


def halves(lines):
    for line in lines:
        op, *args = line.split()
        if op == "output":
            width, height, num, den = map(int, args)
            scale = lambda n: (n * num + den // 2) // den
            under_strip = scale(2) + scale(40)
        elif op == "room":
            x, y, w, h = map(int, args)
            spans = {"left": (x, w // 2), "right": (x + w // 2, (w + 1) // 2)}
        elif op == "at":
            side = {0: "left", width - 1: "right"}.get(int(args[0]))
            if side is None or w < 2:
                yield "none"
            else:
                start, size = spans[side]
                yield f"{side} {start} {y} {size} {h}"
        elif op == "back":
            free_w, free_h = map(int, args)
        elif op == "take":
            dx, dy = map(int, args[1:])
            across = divmod(free_w * dx, spans[args[0]][1])[0]
            down = dy if dy < under_strip else divmod(free_h * dy, h)[0]
            yield f"{across} {min(down, free_h - 1)}"


def main():
    rule = {f.__name__: f for f in (spots, panels, sizes, changes, choices, popups, focus, title, edges, switch, double_click, halves)}[sys.argv[1]]
    cases, lines = [], []
    with open(sys.argv[2]) as f:
        for l in f.read().split("\n"):
            if l.startswith("case "):
                lines = []
                cases.append((l, lines))
            elif l and not l.startswith("#"):
                lines.append(l)
    for name, lines in cases:
        print(name)
        for answer in rule(lines):
            print(answer)


if __name__ == "__main__":
    main()
