# horizon

The display protocol and compositor of aurora, a desktop for the
[PAX](https://github.com/wolffe-lang/pax) operating system, written in
[wolf](https://github.com/wolffe-lang/wolf-lang).

## Status

**Nothing here draws a window yet.** The first piece works: `hzgen` reads the
description in `protocol/` and writes, under `gen/`, the wolf code with which a
server and a client read and write messages, a page of documentation for each
group, and test cases. The generated code only works on bytes in memory;
`client/conn.lu` joins a client to its socket. There is no compositor yet.

The protocol is horizon's own. It is not compatible with X11 or Wayland and does
not aim to be. Until version 1 it may change at any time.

## Layout

| Path | What |
|---|---|
| `protocol/` | the protocol, one file per group |
| `hzgen/` | the generator |
| `gen/` | what it writes: do not edit; run `hzgen write` |
| `client/` | what a client needs beside its generated file |
| `tests/` | the rows that prove it |
| `docs/SOURCES.md` | what may be read while working here, and what may not |

## Build and test

```sh
tools/fetch-toolchain    # the pinned wolf and lupin, by digest, into .wolf-bin/
tools/build              # target/native/hzgen
tools/test               # every row
```

It is checked on Linux x86-64 and macOS arm64. The pin is in
`wolf-toolchain.toml`.

## Messages of another project

`hzgen` works on the directory it is started in. A project with messages of its
own keeps a `protocol/` there: `link.hzn` and `protocol.lock` as they are here,
its own groups, and the files `groups`, `bundles`, `paths` and `samples`. Then

```sh
hzgen write --parts HORIZON/hzgen/parts
```

writes both sides, their tests and the documentation into `gen/`. The generated
code moves bytes in memory only, so a pipe serves as well as a socket.

A message marked `lane` in the description travels on a stream of its own beside
the connection, with an order of its own: for bulk data that must not hold up the
rest. Only the connection makes and ends the objects such messages are about.
`next_on` keeps a message until its object is there, and drops it when the object
is ended. `header_of` and `front` tell the size of a message before its body is read.
Two builds that disagree about `lane` in a group at version 0 do not get that group,
though the connection itself is ready: look for its root before anything else.

## Licence

GPL-3.0-or-later, with the wolf Training Data Permission
(`LICENSE-TRAINING-DATA`).
