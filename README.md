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

On PAX, log in at the console and start it in the foreground, as the user
whose desktop it is:

```sh
horizon --panel /usr/bin/canopy --manager /usr/bin/horizon-manager
```

Nothing in it runs as root then. Whether this login may have the screen, the
keyboard and the mouse is for the kernel to say. When it may not, or there is
none, nothing is started and nothing is left behind, and the status says why:

| Status | |
|---|---|
| 0 | End Session completed, or the primary program ended normally |
| 69 | no screen, or no keyboard, that can be used; a mouse is not needed |
| 75 | another program has the screen |
| 77 | the system does not give it to this login |
| 128 + n | signal n ended the server, or the program |
| 2 | the command line is wrong |
| 1 | anything else |

**Changed:** a desktop that a signal ended used to say 0, and now says
128 + n, as a shell does. A script that starts one and expects 0 when it
stops the desktop itself must accept 143 for `kill`. When the program was
killed, that is 137. `kill -9` for the server itself was 137 before as well.

Ctrl+Alt+Backspace is for a desktop that hangs. PAX takes the screen back and
kills the server, so the status is 137 then, and the server says nothing.

Root can start one for a user that it names, with `--session NAME`. The
server opens the devices, becomes that user for good, and only then asks for
the screen. An ordinary PAX refuses that with 77, since that user did not log
in at the console. An image started with `pax.noblock`, for trying things
out, allows it. So `sudo` is not the way to a desktop.

The managed command above requires a panel that offers End Session and
an installed session manager. It takes no program to run at startup.

Titles of windows have the letters of the font that the theme names, as
large as the text of the programs: `/usr/share/fonts/inter/Inter-Regular.ttf`
if the theme says nothing. The file is read once, at the start. If it is
missing or cannot be used, the log says so and titles have the console's
letters.

The panel starts by itself. Closing or losing an application leaves the
session running. End Session asks programs to close. A program that needs
a decision can keep the session waiting, or cancel the whole end if it
supports the optional session close protocol. The bar names that program;
programs already closed stay closed. A silent program gets three seconds
plus a clock step to answer. At shutdown, an owned program still running
gets the same time to finish after it is told to terminate, then is ended.

For a single-program session, pass the program after `--`. The optional
`--panel` names one installed executable by absolute path. It receives the
shell connection; the ordinary program starts immediately and does not
receive that connection. The panel uses its own settings or defaults, not
extra arguments. Closing the primary program in this form still returns to
the console. For example:

```sh
horizon --panel /usr/bin/canopy -- /usr/bin/hollow
```

Leave out `--panel` in the single-program form to run without a panel.

The authorised shell may subscribe to ordinary windows, titles and keyboard
focus, and request one window focus per command run. Window IDs last for that
window's lifetime, not the client object's lifetime after it closes. The
subscription sends a snapshot before its completion event, then sends only
changes.

Super+Tab goes to the next window by most recent use; add Shift to go
back. While Super stays down, each Tab previews another window without
changing the order. Release Super to keep it or press Escape to go back.
During a drag, move or resize, Escape ends the choice first; another Escape
ends what the pointer holds.

Double-click the part of a window’s title strip that moves it to fill the room
between the panels. Double-click there again to restore its previous size and
place, just like the third button.

When the session includes `/usr/bin/horizon-manager`, select it with
`--manager /usr/bin/horizon-manager`. The server hands that owned
child a separate inherited connection after it is running as the selected
non-root user. The shell can then ask for one catalogue unit at a time;
accepting a request does not imply the program started. The manager reads
`/usr/share/aurora/apps` once. The package descriptor names a unit, not an
executable path: `hollow` resolves to `/bin/hollow` or, if absent there,
`/usr/bin/hollow`. A failed executable is not retried elsewhere. Install the
Hollow descriptor from `server/app_table/hollow.aurora-app` alongside the
installed package. Super+Enter still opens another copy in a
single-program session.

What a started program prints is kept: standard output and errors together, in
`~/.local/state/aurora/programs/NAME.log`, where NAME is the unit or the
program's file name. The first line says when it began, the last one how it
ended. The program writes straight into the file, and nothing is ever cut out
of it. `NAME.log` is the newest run and `NAME~1.log` the one before. Of the
runs that have ended the last two are kept, and every run that still goes on.
Only the user may read them. Where no such file can be made, the program starts
all the same and the server says why. Where the home directory is in memory
and more than half of that is used, runs that have ended are cut to their last
64 KiB, and a program that starts then has no file if that was not enough. A
program that goes on and never stops printing can still fill the rest.

Window events use the connection's existing 1 MiB unread-output allowance,
announced in `link.ready`. When the allowance is exceeded the server closes
the connection, even if it cannot deliver the final fault. A subscriber
handles end of file as it does `not_reading`: drop the old view and request
a fresh snapshot after reconnecting. This is a byte limit, not a limit on
the number of windows or title changes.

## Settings

What you want otherwise goes into `~/.config/aurora/settings`, one line for
each. The desktop reads it when it starts, and again when a program asks for
it: see below.

```
# a line like this one is nothing
look = light
scale = 3/2
theme = night.conf
```

| Name | |
|---|---|
| `look` | `dark`, if nothing is said, or `light` |
| `scale` | how many pixels a point has: `2`, or `3/2` |
| `theme` | a theme's file; without a whole path it lies beside the settings |
| `repeat_delay` | after how many milliseconds a held key repeats, 100 to 2000; 400, if nothing is said |
| `repeat_interval` | and how often then, 10 to 500; 30, if nothing is said |

A name with a program's before it, such as `glade.view`, is for that program:
the desktop passes over it and says nothing.

`--look`, `--scale` and `--theme` go before what stands there. A line that
cannot be used is named on standard error, and the others count. If a scale
leaves you with nothing to read, end the desktop with Ctrl+Alt+Backspace and
start it with `--scale 1/1`, or correct the file.

A program in the session may use the group `settings`. It is told where the
file is, which lines are not used and why, and what holds. It can ask for the
file to be read again; then `look`, `repeat_delay` and `repeat_interval` act at
once, and every program of the group is told. `scale` and `theme` wait for the
next start. No message carries a value: who wants to change one changes the
file. While the desktop runs, a value that cannot be leaves what holds as it
is, and so does a file that cannot be read. Nobody looks at the file by a
timer.

The server starts itself once more with `--read-settings FILE` to read the file
when it is asked to, so a disk that does not answer does not hold up the
desktop. One such reading runs at a time. Whoever asks meanwhile gets the next
one, however many ask, so an answer is never older than its question. While the
disk is silent the questions stay open. When the session ends, the reader is
ended and not waited for. At the start of the desktop the server still reads the
file itself, and waits for it.

## Move a window or take half the room

Drag the title strip, or hold Super and drag with the left button inside the
window. Touch the left or right edge of the screen to see an outline. Let go
there to take that half of the room between the panels. Move away first to
keep moving the window, or press Escape to put it back.

Drag a half away by its strip to get its former size back. Pulling its border
instead starts at the size it has and leaves the other windows alone. The
third button fills the room; Super+F covers the screen. Repeat either to go
back to the half. A program that needs more room than its half is shown only
up to the border. Drag it away to see the rest.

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
