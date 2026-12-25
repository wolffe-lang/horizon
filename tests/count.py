"""Counts the damaged cases a description must give, without hzgen: its own small reader of .hzn, and its own sums."""
import collections
import re

TOKEN = re.compile(r'\s+|#[^\n]*|("[^"\n]*")|(\.\.|-?\d+|[a-z][a-z0-9_]*|[{}():,=.])')
WHOLE = {"u32": (0, 2**32 - 1), "i32": (-2**31, 2**31 - 1), "u64": (0, 2**63 - 1), "i64": (-2**63, 2**63 - 1)}
ORDINARY = len("Café/1".encode())


class Reader:
    def __init__(self, text):
        self.words = [m[1] or m[2] for m in TOKEN.finditer(text) if m[1] or m[2]]
        self.at = 0

    def peek(self):
        return self.words[self.at] if self.at < len(self.words) else None

    def next(self):
        self.at += 1
        return self.words[self.at - 1]

    def take(self, word):
        if self.peek() == word:
            return self.next()

    def name(self):
        n = self.next()
        return n + self.next() + self.next() if self.peek() == "." else n

    def names(self):
        out = [self.next()]
        while self.take(","):
            out.append(self.next())
        return out

    def type(self):
        w = self.next()
        if w == "list":
            self.next()
            most = int(self.next())
            self.next()
            return ("list", most, self.type())
        if w in WHOLE:
            if self.take("range"):
                low = int(self.next())
                self.next()
                return (w, low, int(self.next()))
            return (w, None, None)
        if w in ("string", "bytes"):
            self.next()
            return (w, int(self.next()))
        if w == "new":
            return (w, self.next())
        if w == "ref":
            n = self.name()
            return (w, n, bool(self.take("or") and self.next()))
        if w in ("bool", "fixed", "memory"):
            return (w,)
        self.at -= 1
        return ("named", self.name())

    def fields(self, end):
        out = []
        while not self.take(end):
            self.take(",")
            self.next()
            self.next()
            out.append(self.type())
        return out


def read(text):
    r = Reader(text)
    group = r.words[1]
    r.at = 6
    decls = {}
    while r.peek():
        kind, name = r.next(), r.next()
        maker = None
        if kind == "interface":
            r.next(), r.next()
            maker = r.next()
            while r.peek() in ("root", "text"):
                r.next()
        r.next(), r.next()
        if kind == "record":
            decls[name] = (kind, r.fields("}"))
            continue
        if kind != "interface":
            values = []
            while not r.take("}"):
                r.next(), r.next()
                values.append(int(r.next()))
                if r.take("since"):
                    r.next()
                r.next()
            decls[name] = (kind, values)
            continue
        states = r.names() if r.take("states") else []
        messages = []
        while not r.take("}"):
            what, own = r.next(), r.next()
            r.next(), r.next()
            if what == "fault":
                while not r.next().startswith('"'):
                    pass
                continue
            r.next()
            args = []
            names = []
            while not r.take(")"):
                r.take(",")
                names.append(r.next())
                r.next()
                args.append(r.type())
            allowed, moved = [], None
            while not r.peek().startswith('"'):
                w = r.next()
                if w == "from":
                    allowed = r.names()
                elif w == "enters":
                    r.at += 3
                elif w == "moves":
                    moved = r.next()
                    r.at += 4
                elif w == "faults":
                    r.names()
                elif w in ("to", "since", "in"):
                    r.name()
            r.next()
            messages.append((what, own, dict(zip(names, args)), allowed, moved))
        decls[name] = (kind, maker, states, messages)
    return group, decls


def count(texts):
    groups = dict(read(t) for t in texts)

    def find(home, name):
        g, _, n = name.rpartition(".")
        return g or home, groups[g or home][n]

    total = collections.Counter()

    def value(home, t, at, request):
        """Adds the cases of one value that starts after `at` bytes, and gives where it ends."""
        def pad(to):
            nonlocal at
            total["padding"] += -at % to
            at += -at % to

        if t[0] in ("u64", "i64"):
            pad(8)
            if t[1] is not None:
                total["below"] += t[1] > WHOLE[t[0]][0]
                total["above"] += 1
            return at + 8
        if t[0] == "named":
            g, d = find(home, t[1])
            if d[0] == "record":
                for f in d[1]:
                    at = value(g, f, at, request)
                return at
        pad(4)
        if t[0] in ("u32", "i32"):
            if t[1] is not None:
                total["below"] += t[1] > WHOLE[t[0]][0]
                total["above"] += t[2] < WHOLE[t[0]][1]
        elif t[0] == "bool":
            total["bool"] += 1
        elif t[0] == "named":
            total["enum" if d[0] == "enum" else "flag"] += 1
        elif t[0] == "new":
            total["new"] += 2
        elif t[0] == "ref":
            g, d = find(home, t[1])
            # Never made and of another kind; none where none is not allowed; ended, which only a client's request can name.
            total["ref"] += 2 + (not t[2]) + (request and d[1] == "client")
        elif t[0] == "list":
            total["count"] += 2
            at += 4
            for _ in range(min(2, t[1])):
                at = value(home, t[2], at, request)
            return at
        elif t[0] in ("string", "memory"):
            if t[0] == "memory":
                total["above"] += 1
                at += 4
            total["text"] += 3
            at += 4 + ORDINARY
            pad(4)
            return at
        elif t[0] == "bytes":
            total["text"] += 1
            at += 4 + min(5, t[1])
            pad(4)
            return at
        return at + 4

    for home, decls in groups.items():
        for d in decls.values():
            if d[0] != "interface":
                continue
            for what, own, args, allowed, moved in d[3]:
                request = what == "request"
                at = 16
                for t in args.values():
                    at = value(home, t, at, request)
                total["padding"] += -at % 8
                at += -at % 8
                for name, n in (("size", 4), ("short", at > 16), ("long", 1), ("zero", 1), ("sequence", 2), ("descriptors", 1),
                                ("object", 1), ("number", 1), ("whole", (d is not decls.get("link") or own != "group"))):
                    total[name] += int(n)
                if request:
                    total["state"] += len(d[2]) - len(allowed) if allowed else 0
                    if moved:
                        total["state"] += len(find(home, args[moved][1])[1][2]) - 1
    return {k: v for k, v in total.items() if v}
