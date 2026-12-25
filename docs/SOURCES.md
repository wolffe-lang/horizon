# Sources

horizon is written from its own design. This page records what may be read while working on it, and what may not.

**Not read:** the source or protocol files of any other display server, compositor, window system, toolkit, or graphics or
font library, under any licence, and no kernel's source for how it does display or input. This holds for people and for
models. If you have worked on such code and a part of horizon would repeat it, leave that part to someone else.

**Read:** public standards and manuals, listed here when something is taken from them, with the version used; the source
of this organisation's own projects.

| Source | Used for |
|---|---|
| USB HID Usage Tables, keyboard page | the numbers of keys |
| Unicode Standard: UTF-8 | text in messages |
| FIPS 180-4 (SHA-256), through wolf's standard library | digests |

The scripts under `tools/` that fetch and check the toolchain, and `tools/check-public-text`, are shared with this
organisation's other repositories.
