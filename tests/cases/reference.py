"""The rules of README.md, as plainly as they can be written: reference.py TABLE PATH. It prints the answers to the cases in PATH."""
import collections
import copy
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


WHOLE = 2 ** 30  # shares are counted in this many parts


def nearest(part, whole):
    return (part * WHOLE + whole // 2) // whole


class Tree:
    """The tiles of one workspace, by the text in README.md. A leaf is ["leaf", window]; a split is ["split", axis, share, stacked, first, second]."""

    def __init__(self):
        self.root, self.seen, self.low, self.clock = None, {}, {}, 0
        self.main, self.one, self.mains, self.side, self.main_share = False, False, 1, 0, nearest(55, 100)
        self.split = self.saved = None  # the split beside the main windows, and the tree before it

    def changed(self, shape=True):
        """A window came, went or changed places, or a stack did."""
        self.saved = None
        if shape and self.main:
            self.reshape(self.side)

    def row(self, n):
        if n[0] == "leaf" or n[3]:
            return [n]
        sides = [self.row(n[4]), self.row(n[5])]
        if n is self.split and self.side % 2:
            sides.reverse()
        return sides[0] + sides[1]

    def keep_share(self):
        if self.split:
            self.main_share = WHOLE - self.split[2] if self.side % 2 else self.split[2]

    def reshape(self, side):
        self.keep_share()
        order = self.row(self.root) if self.root else []
        self.side, self.split = side, None
        axis, back = side // 2, side % 2

        def chain(row):
            return row[0] if len(row) == 1 else ["split", 1 - axis, nearest(1, len(row)), False, row[0], chain(row[1:])]
        if len(order) <= self.mains:
            self.root = chain(order) if order else None
            return
        main, rest = chain(order[:self.mains]), chain(order[self.mains:])
        self.root = self.split = ["split", axis, WHOLE - self.main_share if back else self.main_share, False, *((rest, main) if back else (main, rest))]

    def leaves(self, n):
        return [n[1]] if n[0] == "leaf" else self.leaves(n[4]) + self.leaves(n[5])

    def newest(self, n):
        return max(self.leaves(n), key=self.seen.get)

    def renew(self, w):
        self.clock += 1
        self.seen[w] = self.clock

    def need(self, n, axis, programs):
        least = self.least[axis]
        if n[0] == "leaf":
            return max(least, self.low[n[1]][axis]) if programs else least
        if n[3]:
            return max(self.need(["leaf", w], axis, programs) for w in self.leaves(n))
        a, b = self.need(n[4], axis, programs), self.need(n[5], axis, programs)
        return a + self.gap + b if n[1] == axis else max(a, b)

    def limits(self, n, length):
        for programs in (True, False):
            a, b = (self.need(side, n[1], programs) for side in n[4:6])
            if a + b <= length:
                return a, length - b
        return self.least[n[1]], length - self.least[n[1]]

    def boxes(self, n, box, path=()):
        """Each tile as (node, box, the splits over it)."""
        if n[0] == "leaf" or n[3] or box[2 + n[1]] - self.gap < 2 * self.least[n[1]]:
            return [(n, box, path)]
        axis = n[1]
        length = box[2 + axis] - self.gap
        low, high = self.limits(n, length)
        cut = min(max((n[2] * (length + 2 * self.gap) + WHOLE // 2) // WHOLE - self.gap, low), high)
        one, two = list(box), list(box)
        one[2 + axis] = cut
        two[axis] += cut + self.gap
        two[2 + axis] = length - cut
        path = path + ((n, length, cut, low, high),)
        return self.boxes(n[4], one, path) + self.boxes(n[5], two, path)

    def tiles(self):
        if self.root and self.one:
            return [(self.root, self.room, ())]
        return self.boxes(self.root, self.room) if self.root else []

    def tile(self, w):
        return next(t for t in self.tiles() if w in self.leaves(t[0]))

    def replace(self, old, new):
        def go(n):
            if n is old:
                return new
            if n[0] == "split":
                n[4], n[5] = go(n[4]), go(n[5])
            return n
        self.root = go(self.root)

    def find(self, w, n=None):
        n = n or self.root
        if n[0] == "leaf":
            return n if n[1] == w else None
        return self.find(w, n[4]) or self.find(w, n[5])

    def over(self, child, n=None):
        n = n or self.root
        if n[0] == "leaf":
            return None
        if n[4] is child or n[5] is child:
            return n
        return self.over(child, n[4]) or self.over(child, n[5])

    def put(self, w, tile, first):
        node, box, _ = tile
        old = self.find(self.newest(node))
        pair = [["leaf", w], ["leaf", old[1]]]
        self.replace(old, ["split", 0 if box[2] > box[3] else 1, WHOLE // 2, False, *(pair if first else pair[::-1])])

    def at(self, place):
        def far(tile):
            box = tile[1]
            return sum(max(box[i] - place[i], 0, place[i] - box[i] - box[2 + i] + 1) ** 2 for i in (0, 1))
        return min(self.tiles(), key=far)

    def half(self, tile, place):
        box = tile[1]
        axis = 0 if box[2] > box[3] else 1
        return 2 * (place[axis] - box[axis]) < box[2 + axis]

    def take(self, w):
        leaf = self.find(w)
        up = self.over(leaf)
        if up is None:
            self.root = None
            return
        rest = up[5] if up[4] is leaf else up[4]
        if up is self.split:
            self.keep_share()
            self.split = None
        if up[3] and rest[0] == "split":
            rest[3] = True
        self.replace(up, rest)

    def beside(self, tile, side):
        axis, back = side // 2, side % 2 == 0
        here, best = tile[1], []
        for other in self.tiles():
            box = other[1]
            o = 1 - axis
            shared = min(box[o] + box[2 + o], here[o] + here[2 + o]) - max(box[o], here[o])
            gap = here[axis] - box[axis] - box[2 + axis] if back else box[axis] - here[axis] - here[2 + axis]
            if other[0] is not tile[0] and shared > 0 and gap >= 0:
                best.append((gap, -self.seen[self.newest(other[0])], len(best), other))
        return min(best)[3] if best else None

    def move(self, w, side):
        tile = self.tile(w)
        to = self.beside(tile, side)
        if to is None:
            return
        self.renew(w)
        alone = tile[0][0] == "leaf"
        up = self.over(tile[0])
        if alone and up is self.over(to[0]):
            up[4], up[5] = up[5], up[4]
            self.changed()
            return
        axis, back = side // 2, side % 2 == 0
        o, a, b = 1 - axis, tile[1], to[1]
        covers = alone and a[o] <= b[o] and a[o] + a[2 + o] >= b[o] + b[2 + o]
        middle = [a[0] + a[2] // 2, a[1] + a[3] // 2]
        seen = self.newest(to[0])
        self.take(w)
        goal = self.tile(seen)
        if (0 if goal[1][2] > goal[1][3] else 1) == axis:
            self.put(w, goal, first=covers if back else not covers)
        else:
            self.put(w, goal, self.half(goal, middle))
        self.changed()

    def look(self, w, side):
        """The next window in a shared tile, or None at its end or where the direction does not run along it."""
        all_ = self.leaves(self.tile(w)[0])
        to = all_.index(w) + (1 if side == 1 else -1)
        return all_[to] if side < 2 and 0 <= to < len(all_) else None

    def shift(self, w, side):
        node, box, _ = self.tile(w)
        other = self.look(w, side)
        if other is not None:
            a, b = self.find(w), self.find(other)
            a[1], b[1] = other, w
            self.changed(False)
            self.renew(w)
        elif side > 1 or node[0] == "leaf":
            if self.swap(w, side):
                self.renew(w)
        elif node[3] and box[2] - self.gap >= 2 * self.least[0]:
            rest = next(v for v in self.leaves(node) if v != w)
            self.take(w)
            old = self.tile(rest)[0]
            pair = [["leaf", w], ["hole"]] if side == 0 else [["hole"], ["leaf", w]]
            self.replace(old, new := ["split", 0, WHOLE // 2, False, *pair])
            new[5 if side == 0 else 4] = old
            self.changed()
            self.renew(w)
        else:
            self.move(w, side)

    def swap(self, w, side):
        here = self.tile(w)
        to = self.beside(here, side)
        if to:
            blank = ["leaf", None]
            self.replace(here[0], blank)
            self.replace(to[0], here[0])
            self.replace(blank, to[0])
            self.changed(False)
        return to

    def even(self, n):
        if n[0] == "leaf":
            return 1
        a, b = self.even(n[4]), self.even(n[5])
        n[2] = nearest(a, a + b)
        return 1 if n[3] else a + b


WAYS = ("left", "right", "up", "down")


def tiles(lines):
    t = Tree()
    for line in lines:
        op, *rest = line.split()
        side = WAYS.index(rest[1]) if op in ("ask", "look", "shift", "swap", "move", "resize") else None
        n = [int(v) for v in rest if v.lstrip("-").isdigit()]
        there = op in ("form", "mains", "side", "room", "open", "open_at", "show", "at", "even") or n[0] in t.low
        if op == "room":
            t.room, t.gap, t.least = n[:4], n[4], n[5:7]
        elif op == "form":
            t.one = rest[0] == "one"
            if rest[0] == "main" and not t.main:
                saved, t.main = (copy.deepcopy(t.root),), True
                t.reshape(t.side)
                t.saved = saved
            elif rest[0] == "tree" and t.main:
                if t.saved:
                    t.root = t.saved[0]
                t.main, t.saved = False, None
                t.keep_share()
                t.split = None
        elif op == "mains":
            t.mains = n[0]
            if t.main:
                t.reshape(t.side)
        elif op == "side":
            if t.main:
                t.reshape(WAYS.index(rest[0]))
            t.side = WAYS.index(rest[0])
        elif op == "show":
            for node, box, _ in t.tiles():
                all_ = t.leaves(node)
                more = " : " + " ".join(map(str, all_)) if len(all_) > 1 else ""
                yield f"{t.newest(node)} {' '.join(map(str, box))}{more}"
        elif op == "at":
            yield str(t.newest(t.at(n)[0]) if t.root else 0)
        elif op in ("open", "open_at"):
            if n[0] in t.low:
                continue
            goal = None
            if t.root:
                goal = t.at(n[3:5]) if op == "open_at" else t.tile(t.newest(t.root))
                first = op == "open_at" and t.half(goal, n[3:5])
                t.put(n[0], goal, first)
            else:
                t.root = ["leaf", n[0]]
            t.low[n[0]] = n[1:3]
            t.renew(n[0])
            t.changed()
        elif op == "even":
            if t.root:
                t.even(t.root)
        elif op in ("ask", "look") and not there:
            yield "0"
        elif not there:
            continue
        elif op == "ask":
            to = t.beside(t.tile(n[0]), side)
            yield str(t.newest(to[0]) if to else 0)
        elif op == "close":
            t.take(n[0])
            del t.low[n[0]], t.seen[n[0]]
            t.changed()
        elif op == "focus":
            t.renew(n[0])
        elif op == "needs":
            t.low[n[0]] = n[1:3]
        elif op == "move":
            t.move(n[0], side)
        elif op == "swap":
            t.swap(n[0], side)
        elif op == "look":
            to = t.look(n[0], side)
            near = t.beside(t.tile(n[0]), side) if to is None else None
            yield str(to if to is not None else t.newest(near[0]) if near else 0)
        elif op in ("top", "bottom"):
            all_ = t.leaves(t.tile(n[0])[0])
            holes = [t.find(w) for w in all_]
            rest = [w for w in all_ if w != n[0]]
            to = [n[0], *rest] if op == "top" else [*rest, n[0]]
            if to != all_:
                t.changed(False)
            for hole, w in zip(holes, to):
                hole[1] = w
        elif op == "shift":
            t.shift(n[0], side)
        elif op == "resize":
            for split, length, cut, low, high in reversed(t.tile(n[0])[2]):
                if split[1] == side // 2:
                    to = min(max(cut + (n[1] if side % 2 else -n[1]), low), high)
                    if to != cut:
                        split[2] = nearest(to + t.gap, length + 2 * t.gap)
                    break
        elif op in ("next", "previous"):
            node = t.tile(n[0])[0]
            all_ = t.leaves(node)
            if len(all_) > 1:
                t.renew(all_[(all_.index(t.newest(node)) + (1 if op == "next" else -1)) % len(all_)])
        elif op == "spread":
            node = t.tile(n[0])[0]
            if node[0] == "split" and node[3]:
                node[3] = False
                t.changed()
        elif op == "promote":
            if t.root[0] == "split":
                t.take(n[0])
                t.root = ["split", 0 if t.room[2] > t.room[3] else 1, WHOLE // 2, False, ["leaf", n[0]], t.root]
                t.renew(n[0])
                t.changed()
        else:
            up = t.over(t.tile(n[0])[0])
            if op == "turn" and t.main:
                t.reshape({0: 2, 2: 1, 1: 3, 3: 0}[t.side])
            elif up and op == "turn":
                up[1] = 1 - up[1]
            elif up and op == "gather":
                up[3] = True
                t.changed(False)
                t.renew(n[0])


def main():
    rule = {f.__name__: f for f in (spots, panels, sizes, changes, choices, popups, focus, title, edges, switch, double_click, halves, tiles)}[sys.argv[1]]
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
