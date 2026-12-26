# Rows

`tools/test` runs every row and prints `PASS` or `FAIL` for each. A row's name says what it proves.

A file in `refuse/` is one wrong description and what hzgen must say about it. It is cut into files at lines such as
`== protocol/demo.hzn ==`. The mark `@1` stands before the word that is wrong and is taken out before hzgen reads the
text; the last part, `== expect ==`, names the mark and the message. So the line and column a row expects come from the
text and never from hzgen. Files a case does not give are empty, except that `protocol/groups` lists the case's groups.

`cases/` holds rules of the server as tables that any implementation can be run against; its own README has the rules.

The rows `real.*` run `wire/window.lu`, a small client, against the headless server, each a process of its own. Build it first with `tools/server-build`.
The rows `clip.*` do the same with `wire/copier.lu`, and a scenario presses the keys.
