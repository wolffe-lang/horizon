# Case tables

Rules of the server that can be tried without a server: each is a function from what a case says to an answer. Any
implementation, in any language, can be run against them:

    python3 -I tests/cases/check.py [--random N] TABLE -- PROGRAM [ARGUMENT...]

The program is started with the path of a table as its last argument. **That copy holds no answers:** `want` and `most`
lines are taken out. For each case it prints `case NAME` and then its answers, one a line. `--random N` adds N made-up cases, answered by
`reference.py`. The exit status is 0 if everything agrees. The tables' answers were worked out by hand; `reference.py` computes them
independently, and the row `cases.hand` holds the two against each other.

A table is lines of words with one space between. `#` starts a comment line. A case begins with `case NAME` and ends at the next.
Rectangles are x, y, width, height in pixels, from the top left of the output.

## spots: which places a panel may ask for
`spot EDGE WIDTH HEIGHT KEEP`, one answer for each: `ok` or `bad_spot`.

A length of 0 means the whole edge. It is allowed for the width at `top` and `bottom` and for the height at `left` and `right`. `middle` takes
no 0. `everywhere` takes only 0 and 0. `keep` above 0 needs one of the four edges.

## panels: where panels are, and the room left for windows
`output WIDTH HEIGHT`, then the panels in the order they were opened: `panel NAME EDGE ALIGN GAP INSET WIDTH HEIGHT KEEP`.
Answers: `NAME X Y WIDTH HEIGHT` for each in the same order, then `room X Y WIDTH HEIGHT`.

1. The room begins as the whole output. Each panel with `keep` is placed in the room as it is at its turn, and then takes its strip off that
   edge of the room. A strip is cut so that at least half of the output's width, or height, stays: 720 of 1440, 721 of 1441.
2. The panels without `keep` are placed in the room that is left. `everywhere` is the whole output, and its `gap` and `inset` count for nothing.
3. Across its edge a panel is `gap` away from it. Along the edge, `start` is `inset` from the left or top end, `end_edge` is `inset` from the other
   end, and `centre` is in the middle, moved right or down by `inset`. A length of 0 is the room's less `inset` at both ends, at least 1, whatever `align` says.
4. In the `middle`, `inset` moves right and `gap` moves down; `align` counts for nothing.
5. A half pixel goes left and up, also when the panel is larger than the room.

## sizes: which picture a panel may show
`place W H` is the place in force, `pending W H` the one this commit brings or `pending none`, `accepted W H` the configure accepted before,
`accepts W H` the one this commit accepts or `accepts none`, `picture W H` the picture shown after the commit. Answer: `ok` or `bad_size`.

Each length by itself: if the newest place gives it, the picture has exactly that. If it is 0 there, the picture has the length of the newest accepted configure.

## changes: what a shell is sent when a menu changes
`was` and `now` each start a list of `item ID INSIDE KIND STATE LABEL`, in order: items inside the same one stand in the order they are shown, and
an item comes after the one it is inside. `many FIRST LAST INSIDE BYTES` stands for that many enabled actions with labels of so many `x`.

The answer is any list of messages that makes the second menu from the first:

    items                                       a message menu_items begins
    put ID INSIDE BEFORE KIND STATE LABEL       BEFORE is the item it stands before, or 0 for last
    removed                                     a message menu_removed begins
    remove ID                                   with everything inside it

They are carried out in order. An item that exists is replaced and moved. INSIDE must be a submenu that is there (0 is the bar) and BEFORE an item there. No message has more than 256 items, 1,024 ids or
65,536 bytes: a message is 20 bytes and its items, rounded up to 8; an item is 36 bytes and its label rounded up to 4. `most PUTS REMOVES` in the table says how many may be sent; there is room for a simple way.

## choices: whether a choice reaches the program
`put ID INSIDE KIND STATE` and `remove ID` collect, `commit` makes them count; the first commit is revision 1. `close` ends the window.
`choose ID REVISION` is answered `chosen` or `nothing`.

An item is new at a revision if that commit made it, changed its kind, or made it dangerous when it was not. Removing it and putting it again makes it
new, in one commit too. It is chosen only if the window and the item are there, it is enabled and an action, check or choice, and it is not newer than REVISION. A
revision that has not been given yet chooses nothing.

## popups: where a popup goes
`area X Y WIDTH HEIGHT` is the part of the output that popups may use and `parent X Y` the top left of the parent's content, in the same coordinates. Then
`popup AX AY AWIDTH AHEIGHT SIDE ALIGN GAP WIDTH HEIGHT` for each: the anchor relative to the parent, then what the client wants. Answer: `X Y WIDTH HEIGHT SIDE`, relative to the parent.
The box is the one that is seen; its shadow is outside it and counts for nothing here.

A popup's *length* is its height at `below` and `above`, its width at `left` and `right`. Its *breadth* is the other one.

1. A side has a line: the anchor's edge there, `GAP` further away from the anchor, moved into the area if it is outside. The side's *space* goes from that line to the area's edge.
2. The popup goes to the wanted side if its length is at most the space there, else to the opposite side if it is at most the space there. It touches the line. How little of the area that space is does not matter.
3. If it fits on neither, it goes to the side with more space, or the wanted one if they are equal, and its length is cut to the space. *But* if four times that space is less than
   the area's own height (or width), it lies over the anchor: on the wanted side, its length cut to the area's, touching the line as far as it can and moved into the area by the least.
4. Along the side, `start` puts the left or top edges of popup and whole anchor together, `end_edge` the right or bottom ones, and `centre` the middles; half a pixel goes left or up. Then the breadth is
   cut to the area's, and the popup moved into the area by the least.

Whatever the table says, an answer is wrong if it is not inside the area, has a side of 0, is larger than asked for, or is not on the wanted side though it fits there.

## focus: when a crossed window gets the focus
It holds where focus follows the pointer.

`focused WINDOW` comes first. Then, with times in milliseconds: `over T WINDOW` (the pointer moves onto it; 0 is a panel or nothing), `move T` (it
moves on the same one), `press T` and `key T`. `until T` ends the case. Answers: `focus T WINDOW` for each change.

A window the pointer has come onto gets the focus when the pointer has not moved for 100 ms, or at once with a press or a key. Coming onto a panel, onto nothing or back
onto the focused window ends the waiting.

## title: what the pointer meets at the top of a window
`window WIDTH STRIP LEFT RIGHT own` or `... plain`: the content's width, the height of its strip, and how much of that is the server's box at the left and
right end; `own` if the program draws its strip. `control X Y WIDTH HEIGHT` is one place in it that is the program's. `hung`: the program is marked as not answering;
`answers`: no longer. Places count from the window's top left corner.

- `at X Y` is answered `box`, `control`, `move` (the press moves the window) or `content`.
- `drag X Y X Y` is a button held from the first place to the second. The answer is whose it is at the end.
- `close` and `close super` are a press on the close button, without and with Super. Answer: `asks` or `ends`.

1. Below the strip is the content. In the strip the box comes first, then the controls, and the rest moves the window. A box is never covered: a control ends where it begins.
2. A window whose strip is `plain` has no controls, whatever it says. While a program hangs its controls count for nothing.
3. What a press began stays so until the button is let go.
4. A press on the close button asks, and ends the program only if it hangs or Super is down.

## edges: a window that is sized by the hand
`window X Y WIDTH HEIGHT` is its frame, border included. `takes BORDER BEYOND CORNER`: the border is so wide, so much beyond it still counts, and so near to a corner both
its edges are meant. `limits WIDTH HEIGHT WIDTH HEIGHT TOP`: the frame's least and greatest size, 0 for no greatest, and the highest place for its upper edge.
Edges are written `left`, `right`, `top`, `bottom`, two of them as `left+top`, or `none`.

- `at X Y` is answered with the edges that the pointer takes there, `super X Y` with those that it takes anywhere in the window while Super is down.
- `pull EDGES X Y X Y`: these edges were taken at the first place, and the pointer is at the second. The answer is the frame.
- `fit EDGES WIDTH HEIGHT`: the hand has let go of them, and the program's answer makes the frame this large. The answer is the frame.

1. The border takes an edge, and a place beyond it up to BEYOND. Along an edge, less than CORNER from one end of the frame, or than half its length if that is less, it is
   the corner there. Whatever is inside the border takes nothing.
2. With Super the window is divided into three by three. The middle one means the nearest corner, and exactly between two the right or lower one.
3. An edge that no size within the limits could move is not taken.
4. The edge that was taken moves as far as the pointer, and the others stand still. The least size comes before the greatest, and both before the place of the upper edge,
   which goes no higher than TOP, or than it was if it was higher.

## switch: which window comes forward by key

`stack WINDOW...` is from back to front, `recent WINDOW...` is from newest to least recent, and `focus WINDOW` gives the current focus (0 for none).
`next` and `previous` go around the frozen order, starting at the focus. Each brings just the selection to the top of the original stack. `release` keeps that
selection and makes it most recent; `escape` restores the original focus and stack. With fewer than two windows nothing moves. Each action answers
`FOCUS : WINDOW...` with the stacking order from back to front.

## double_click: whether two title clicks fill or restore

`scale NUM DEN`, then `press MS DEVICE WINDOW X Y`, `move`, `cancel`, or `release DEVICE`. Window 0 means the press did not land in a drag area of a title.
The next press is paired if it was on the same window and device, within 400 ms and within a radius of four points after scaling. A move or cancel breaks the pair.
`release` answers `nothing` or `toggle WINDOW` for a completed pair. A completed pair cannot be used again for a third click.

## halves: a window moved to a side of the screen
`output WIDTH HEIGHT NUM DEN` gives the screen and its scale. `room X Y WIDTH HEIGHT` is what the panels leave, in pixels.

- `at X`: the pointer's column during a move. Answer `left X Y WIDTH HEIGHT` or `right X Y WIDTH HEIGHT` for the frame there, or `none`.
  Only the first and last columns of the screen count. A room less than two pixels wide has no pair of halves. The right gets the spare pixel.
- `back WIDTH HEIGHT` gives the free frame's size. `take SIDE X Y` gives where the hand took that half, from its top left.
  Answer `X Y` for where it holds the free frame. Keep the same fraction across and down, rounded down, except that a press on the strip
  keeps its distance from the top. In this table the strip is 40 points and the border 2, each scaled to the nearest pixel, halves up.

## tiles: the windows of a workspace, side by side
`room X Y WIDTH HEIGHT GAP LEAST_WIDTH LEAST_HEIGHT` gives the room, the gap between tiles, and the least size of a tile. It may come again, and only changes the numbers.
Then come the operations. `show` answers `WINDOW X Y WIDTH HEIGHT` for each tile, in the tree's order, and after a shared one ` : WINDOW...` with all that share it, in that order.
All others answer nothing, except `ask` and `at`. A window that is not there, or is opened again, changes nothing.

Windows are the leaves of a tree. Each split divides its box into a first and a second side, side by side or one below the other, and has a share for the first side.

1. **The newest** window is the one that was opened, moved, promoted, gathered or named by `focus` last.
2. `open W LOW_WIDTH LOW_HEIGHT` halves the newest window's tile, and W gets the second half. `open_at W LOW_WIDTH LOW_HEIGHT X Y` halves the tile at that place, or the nearest to it (the first of equals), and W gets the half with the place;
   exactly in the middle is the second half. A tile wider than tall is halved side by side, any other one below the other. In a shared tile the window that is seen is the one that is split. A new split has the share one half. Shares are counted in parts of 2^30, to the nearest.
3. `close W`: the other side of its split takes that split's place.
4. **Lengths.** A split's length is its box's, without the gap. A side is counted with one gap, so that even shares give even tiles: the first side gets its share of the box's length and one more gap, to the nearest pixel, halves up, and then loses a gap. This holds within limits: if both sides have space for what the programs need, neither gets less than that;
   else, if both have space for tiles of the least size, neither gets less than that; else each gets at least one tile's least size. What a side needs along the split is the sum of its parts and gaps, or the greatest of parts that lie across it.
   A program needs `LOW`, and at least the least tile. `needs W LOW_WIDTH LOW_HEIGHT` changes it. For tiles of the least size a stack counts as one; for the programs' needs it needs the most of any window in it.
5. **Shared tiles.** A split whose length is less than two least tiles is one tile, with all windows under it. So is a stack. The newest of them is seen. The tree below stays as it is.
6. `focus W`. `next W` and `previous W` do that for the window after or before the seen one in W's shared tile, going round.
7. **The neighbour** of a tile on a side is the nearest tile that lies wholly on that side and shares some of the edge's length; of equally near ones the one whose seen window is newer. `ask W SIDE` answers the window seen there, or 0. `at X Y` answers the window that is seen there or nearest.
8. `swap W SIDE`: the tile and its neighbour change places in the tree.
9. `move W SIDE`: if W has a tile of its own and the neighbour is all of the other side of its split, the two change sides. Else W is taken out as if closed, and then halves the tile in which the
   neighbour's seen window is by then, as in 2. If it is halved in the direction of the move, W gets the half that is nearer to where it came from; but the far half if W had a tile of its own that covered all of the neighbour's side.
   Otherwise W gets the half with the middle of the edge that it had there: half the length, rounded down.
10. `resize W SIDE PIXELS`: of the splits that hold W's tile, the nearest that divides in that direction has its line moved that way, within the limits of 4. Its share is then what its first side has, counted in the same way.
11. `even`: every split's share is the number of tiles in its first side out of those in both, a stack counting as one.
12. `turn W`: the split that holds W's tile divides the other way. `promote W`: W is taken out and gets the first half of the whole room, which is halved as in 2.
13. `gather W`: the split that holds W's tile is a stack. `spread W`: if W's tile is a stack, it is none any more. A stack that loses a window is still one, while it has two.
14. **Keys.** The windows of a shared tile lie in a row, as its tabs do. `look W SIDE` answers the window that comes next from W: left or right in a shared tile the one before or after it there; at the first or last one, and in all other cases, as `ask`.
15. `shift W SIDE`: left or right in a shared tile W changes places with the one before or after it there. At the first or last one, if the tile is a stack and has the length for two least tiles, W is taken out, and the stack's box is halved side by side:
    W gets that side and what is left of the stack the other. If not, it is `move`. In all other cases it is `swap`. W is the newest afterwards, if anything changed.
16. `top W`: in a shared tile W goes to the first place, and the others keep their order. `bottom W`: the same to the last place. The window that is seen stays the one that is seen.
17. **Forms.** `form tree` is all of the above, and what a workspace begins with. In `form one` the whole room is one shared tile. The tree under it keeps the form that it had, and all operations work on it as before; `form tree` and `form main` end that.
18. In `form main` the tree has a shape of its own: the first windows are the main ones, one below the other, and the rest are in a row beside them. A stack counts as one window here.
    `mains N` says how many are main, 1 at first, and `side left`, `right`, `up` or `down` where they are, left at first. At `up` and `down` both rows run side by side. If there are no others, the main ones have the room, in their row.
    In a row of k the first split has the share 1/k, the next 1/(k-1) and so on. The main side has 55 of 100 at first, and later what it had last.
    The order of the windows is the tree's, but with the main side first wherever that is.
19. The shape is made anew when `form main` replaces a tree, after `mains` and `side`, and after every `open`, `open_at`, `close`, `move`, `promote`, `spread`, and `shift` out of a stack, that did anything. `turn W` moves the main side on instead: left, up, right, down.
20. `form tree` brings back the tree that `form main` replaced, with what is known of the windows by then, if meanwhile no window came, went or changed places and no stack was made or opened. Otherwise the tree keeps the shape that it has.
