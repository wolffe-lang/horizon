# horizon

The display protocol and compositor of aurora, a desktop for the
[PAX](https://github.com/wolffe-lang/pax) operating system, written in
[wolf](https://github.com/wolffe-lang/wolf-lang).

## Status

Horizon draws windows and panels on PAX and has a headless server for tests.
`hzgen` reads `protocol/` and writes the client and server bindings, group
pages, and test cases under `gen/`. The generated bindings work on bytes
in memory; `client/conn.lu` joins a client to its socket.

The protocol is horizon's own. It is not compatible with X11 or Wayland and does
not aim to be. Until version 1 it may change at any time.

## Start a PAX session

On PAX, pass the ordinary program after `--`. The optional `--panel` names
one installed executable by absolute path. It receives the shell connection;
the ordinary program still starts immediately and does not receive that
connection. The panel uses its own settings or defaults, not extra arguments.
For example:

```sh
sudo horizon --session ada --panel /usr/bin/canopy -- /usr/bin/hollow
```

Leave out `--panel` to start without a desktop panel. Closing the ordinary
program still returns to the console.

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

## Licence

GPL-3.0-or-later, with the wolf Training Data Permission
(`LICENSE-TRAINING-DATA`).
