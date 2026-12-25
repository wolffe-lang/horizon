# horizon

The display protocol and compositor of aurora, a desktop for the
[PAX](https://github.com/wolffe-lang/pax) operating system, written in
[wolf](https://github.com/wolffe-lang/wolf-lang).

## Status

**Nothing here draws a window yet.** The first piece is under way: `hzgen`, the
program that reads a description of the protocol and will write the client and
server code, the documentation and the test fixtures from it.

The protocol is horizon's own. It is not compatible with X11 or Wayland and does
not aim to be. Until version 1 it may change at any time.

## Layout

| Path | What |
|---|---|
| `protocol/` | the protocol, one file per group |
| `hzgen/` | the generator |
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

## Licence

GPL-3.0-or-later, with the wolf Training Data Permission
(`LICENSE-TRAINING-DATA`).
