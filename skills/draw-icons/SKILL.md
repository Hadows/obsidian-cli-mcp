---
name: draw-icons
description: Draws a new Excalidraw icon of any subject (a thing, an animal, an abstract concept) from written conventions, in one of three styles (outline, flat colour, hand-drawn), for a diagram or to be kept in an icon library. Use it when a drawing needs an icon that the catalogue or Lucide does not have, or when the user asks for a new icon, symbol or small picture in Excalidraw.
---

# Draw an icon

The result is an icon made of native Excalidraw shapes, recognised without its name, that belongs to one style.
The conventions are here: do not open a library, or search for pictures, to learn a style.

If you cannot ask questions and a doubt would change the icon (which meaning of the word), stop and return the question.

## Choose the style
A style that the user names, or that the same drawing already uses, prevails. Else choose by the context, and say in one
line which one and why. One style for each drawing: never mix two.

| Style | Choose it for | Read |
|---|---|---|
| outline | dense technical diagrams, names beside text, coloured panels | `styles/outline.md` |
| flat | games, living things, materials, the protagonist of a drawing, sizes under 32 | `styles/flat.md` |
| hand | sketches and explanations, in the rich version; not under 40 | `styles/hand-drawn.md` |

Read only the file of the style in use. `examples/potion.py` draws one icon in all three: read it before your first one.

Two versions: **simple** (80 x 80), beside a name; **rich** (240 x 240), protagonist of a drawing. For a diagram draw the
one it needs; for a library, or when the request does not say, both.

## Rules of every style
Coordinates are in units of a grid of 80 x 80, origin at the top left, for both versions.

**Subject**
1. Write the subject as one noun, then the 2 to 4 parts without which it is not recognised. The simple icon holds only
   these.
2. For an abstract concept draw a situation in which it happens, with at most 4 things in it (a trade-off: a lever on
   which one thing rises because the other sinks). Write three situations and take the one that a neighbouring concept
   does not have; time runs from left to right. No mirror symmetry: with two equal sides it becomes a face or an animal.
   The reader is someone of that field, and the name stays beside it. No text, letter or digit.
3. The most typical view: front for objects and animal heads, side for mechanisms and buildings. No perspective.
4. A living thing is its head from the front, symmetric about x = 40.
5. Simple first. The rich one keeps silhouette and place of the main parts, and adds inner parts (joints, rivets, folds)
   and what the style says about shade. The simple one enlarged is wrong.

**Space**
6. Stay between 4 and 76. The longer side is 64 to 72, the other at least 46: give a thin subject its surroundings (the
   rock under a tower, the beam of a lamp) instead of leaving it a stick.
7. Centre it in the square within 3 units.
8. The light comes from the left: the shade is the right half of each mass, the lower half of a long level one.

**Construction**
9. Only `new_icon()` and its functions: no image, no freehand, no text. Draw from back to front.
10. In a curve mark each sharp corner, `(x, y, 1)`, also where it joins a straight side. Never write a node twice.
11. A tilted object leans by 16 degrees.

**Colour**
12. One main hue, given by the diagram or by the material. A second one only for a second material, or for the opposite
    of the first thing.
13. Colours are roles of the palette, as the style file says. With `@` in front a default name holds in every vault:
    `@blue.line`, `@ink`. Without it they are the names that `config` prints.
14. An inner detail is a part of the subject (a brick, a hinge). A mark that only fills a space is dust.

## Draw
A scene is a Python file, as in the skill `excalidraw` (its `SKILL.md`, beside this one, has the requirements, the
configuration and the rest of the tool). Alone, an icon needs a scene with nothing else; for a diagram, draw it in the
scene of the diagram.

```python
from excalidraw import *

def bell(p, rich):
    p.curve(mirror([(40, 60), (66, 60, 1), (58, 50), (57, 32), (40, 12)]), stroke="@ink", closed=True)
    ...

p = new_icon("bell", 0, 0, sw=4)                       # name, x, y: simple
bell(p, False)
bell(new_icon("bell-rich", 120, 0, rich=True, sw=6), True)
arrow(p.box, (400, 40))                                # p.box is the whole square: arrows, labels, positions
```

- `new_icon(name, x, y, size=None, rich=False, sw=2, rough=0, seed=None, link=None)`: `sw` is the width of its contour, in
  pixels of the icon at its own size; another `size` scales strokes too. Names in small letters, digits and hyphens;
  `-rich` at the end for the rich one.
- `p.line((x, y), (x, y), ..., stroke="@ink", sw)`: straight, open.
- `p.polygon(points, r, fill, stroke, sw, closed=True)`: `r` is the radius of the corners, one or a list.
- `p.curve(nodes, fill, stroke, sw, closed=False)`: smooth through the nodes, which are few: 3 or 4 for a bend. A closed one
  starts at a corner.
- `p.rect(x, y, w, h, r, fill, stroke, sw)`, `p.ellipse(cx, cy, rx, ry, fill, stroke, sw)`.
- `right_of=40` on any filled one draws only its part at the right of x = 40: the same call again, for the shade.
- `p.wash(...)`, `p.hatch(...)`: only for the hand-drawn style.
- Points for a polygon or a curve:
  - `mirror(right_half)`, from the bottom centre to the top centre, gives the whole; `flip(nodes)` the other side;
  - `turned(nodes, centre, degrees)`: clockwise;
  - `arc(cx, cy, r, start=0, end=360, ry=None, every=7.5)`: degrees clockwise from the top, `arc(40, 40, 9, 270, 450)` is a
    dome; `ry` makes it flatter; `every` is the step, small for `p.polygon`, 45 for `p.curve` in the hand-drawn style;
  - `band(nodes, width, aside=0)`: a ribbon along a curve (a road, a tail, a thread), for `p.polygon`.
- The side of a cylinder: `p.polygon([*arc(40, 60, 14, 90, 270, ry=4), *arc(40, 30, 14, 90, 270, ry=4)[::-1]], ...)`, then
  `p.ellipse(40, 30, 14, 4, ...)` for its top. The head of an arrow: `p.line` through three points, or a triangle.
- `fill` and `stroke` are none unless given. `sw` alone changes the width of one stroke.

## Look
`python <script> preview <scene.py> --png <out.png>`, with `scripts/draw_icons.py` of this folder
(`${CLAUDE_SKILL_DIR}`) and the `--config` of the other skill. It leaves nothing among the notes and gives one picture for
the theme of the configuration and one for the other (`<out>-light.png` or `<out>-dark.png`), with the simple icons also at
the smallest size of their style. It prints how many elements each icon has (a stroked curve counts one from each corner
to the next) and what is clearly out of the measures above, taken on the axes of the strokes: correct it, or say why not.

Then, on the picture:
1. Hide the name. Is it recognised in one second, the simple one too? Say what a stranger would answer: if it is
   something else, change the parts, not the details.
2. At the smallest size of its style do the parts still separate?
3. In the other theme is it still recognised? Its tones are right only in the theme of the configuration.
4. Beside another icon of the drawing: same weight, same margin, same number of tones?

Correct and look again until it holds, three rounds at most. In the reply name the icons that stay weak, and why.

## Keep it in a library
`config` prints the library of the vault and `save_to_library`: `when_asked` (default) saves only when the user asks,
`always` saves each finished icon. With no library the icon lives in its drawing.

`python <script> save <scene.py> <name> [<name-rich>] --use "<what it stands for>"`
- It adds the icons after the last item and changes nothing else; a name already taken is refused. It makes a backup first,
  outside the vault (`--backups <folder>` for another place), and reads the file again after writing.
- With a catalogue it also writes the rows, in the section «Drawn icons» or in `--section`; `--min` is the smallest size.
- Afterwards `icon("<name>", x, y, size)` of the skill `excalidraw` places it as it was drawn, without a `color`.
- It says whether the Library panel of the Excalidraw plugin shows the file. Report that line.

## Reply
The icons and where they are, the style and why, what is weak, the path of the scene.
