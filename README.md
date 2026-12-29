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

The authorised shell may subscribe to ordinary windows, titles and keyboard
focus, and request one window focus per command run. Window IDs last for that
window's lifetime, not the client object's lifetime after it closes. The
subscription sends a snapshot before its completion event, then sends only
changes.

When the session includes `/usr/bin/horizon-manager`, opt in with
`--manager /usr/bin/horizon-manager` before `--`. The server hands that owned
child a separate inherited connection after it is running as the selected
non-root user. The shell can then ask for one catalogue unit at a time;
accepting a request does not imply the program started. The manager reads
`/usr/share/aurora/apps` once. The package descriptor names a unit, not an
executable path: `hollow` resolves to `/bin/hollow` or, if absent there,
`/usr/bin/hollow`. A failed executable is not retried elsewhere. Install the
Hollow descriptor from `server/app_table/hollow.aurora-app` alongside the
installed package. Keep Super+Enter for another copy of the primary program.

Window events use the connection's existing 1 MiB unread-output allowance,
announced in `link.ready`. When the allowance is exceeded the server closes
the connection, even if it cannot deliver the final fault. A subscriber
handles end of file as it does `not_reading`: drop the old view and request
a fresh snapshot after reconnecting. This is a byte limit, not a limit on
the number of windows or title changes.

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
