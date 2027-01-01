---
name: excalidraw
description: Draws readable Excalidraw diagrams (.excalidraw.md) in an Obsidian vault through the running app, from a short Python scene, with a palette, icons and links to notes. Use it for a diagram, chart of a process, map, flow or architecture drawing, and to correct, read or check one. It needs Obsidian with the Excalidraw plugin.
---

# Excalidraw diagram

The result is one `.excalidraw.md` that the reader understands at a glance.

If you cannot ask questions and a doubt would change the diagram (which notes, which file to replace), stop and return
the question. For a smaller one, decide and say so in the reply.

## Requirements and configuration
- Obsidian with the command line interface enabled and the Excalidraw plugin in a version with its own command line.
  The app must be able to open: every command but `read` drives it.
- Python 3.11 or later, no package to install.
- A configuration file of the vault (see the README of the product), given with `--config <file>` or found as the
  server finds it. Run `python <script> config` first: it prints the palette with its colour names, the theme, the
  icon catalogue, the series files and the languages. What it names belongs to the vault and prevails over the defaults
  below.
- The script is `scripts/excalidraw.py` in the folder of this file (`${CLAUDE_SKILL_DIR}`).

## Before drawing
- Read the notes on the topic: the diagram uses their concepts and their terms.
- Look for a diagram on the same topic in the vault. If there is one, report it, and replace it only when the request
  says so: it may hold changes made by hand.
- If `config` lists a series whose folders hold the output, read its file: conventions that keep the series alike.
- Write down in one sentence what the reader must remember. That sentence chooses what goes in, and it usually becomes
  the subtitle.
- Choose the form that shows that sentence: the same situation repeated under different conditions, a path, a before
  and after, a cycle, a tree, nested parts, a table. Boxes joined by arrows are only one of the forms.

## What makes it readable
- One order of reading, clear without arrows that explain it: title at the top left, then left to right or top to
  bottom, numbered sections if there are several.
- Much free space. Distance says what belongs together, and it does it better than a frame.
- Few boxes. A box means a thing that exists or a boundary that matters; titles, explanations and lists are plain text.
- Few and short texts: a name, and at most one line on what it does. The rest is in the notes. If a part needs a
  paragraph, draw it or drop it.
- Show the thing instead of describing it: real names, a real request, repeated small shapes for quantities.
- Text is neutral almost everywhere: the ink neutral for content, the secondary one for explanations. Coloured text
  only where the colour carries its meaning.
- One guiding colour for the message; the other colours only for what must be told apart from it.
- Sans font for text, monospace (`code=True`) for code, commands, paths and values.
- Size follows importance: title about 60, sections 28, names 22-28, text 20, nothing under 16. Keep the width within
  about 2000, because Obsidian shrinks the drawing to the screen.
- Equal things have equal size, colour and alignment: a difference without a meaning is noise.

## Colours
- Names are `<colour>.<shade>` or a neutral; any other value is an error. `config` prints the names of this vault.
- Default palette: colours `blue`, `cyan`, `green`, `yellow`, `orange`, `red`, `pink`, `violet`; neutrals `ink`,
  `secondary`, `inactive`, `divider`, `panel`, `background`. A vault may change their values and give them its own
  names, never add or remove one.
- The same drawing serves both themes: Obsidian inverts the lightness of the stored colours in the dark one. Choose
  colours by role, not by how one theme shows them.
- Shades by role: soft (fill of a zone), medium (secondary fill), full (main fill, with neutral text on it), line
  (borders and arrows), text (coloured text).
- Decide what each colour means in this diagram and keep it everywhere. If the meaning is not obvious from the drawing,
  add a small legend.
- Hues close to each other (orange and red, green and yellow) do not carry opposite or neighbouring meanings in the
  same diagram.

## Icons
- Use an icon where it makes a thing recognisable faster than its name: a person, a database, a queue. An abstract
  concept stays a word.
- Always put the name beside or under the icon.
- An icon stands on its own, without a box around it, unless the box means something.
- With a configured catalogue, `icon()` takes its names (read it before using one); else Lucide names, see `icons.md`
  beside this file. An icon with the flag `drawn` keeps its own colours: give it no `color`.
- When none of them shows the thing, the skill `draw-icons` (`../draw-icons/SKILL.md`) draws a new one in the same scene.

## Links to notes
- Link an element when it stands for a concept that has its own note: a click then opens the detail that the diagram
  leaves out. One link for each note, on the name or on the shape.
- Two notes can have the same name. Then give the last part of the path; the error lists the candidates.
- Off-limits folders of the configuration are never read, listed or linked.

## Tool
The scene is a short Python file, so that loops and computed positions do the repetitive work.

- `python <script> build <scene.py> -o <file.excalidraw.md>`: the plugin writes the drawing, then the problems are
  reported and a PNG is made as the user sees it, beside the scene or where `--png <out.png>` says. The output must be
  in a visible folder of the vault. After a scene error nothing is written. It leaves `<scene>.last` beside the scene,
  the mark that protects later changes made by hand: do not delete it. A drawing changed since then, or whose mark is
  gone, is refused without `--force`. The `different after <step>` lines list what each step of the plugin left unlike
  the scene: text measures off by about a pixel after the last step are normal, any other field left there is to be
  reported.
- A drawing is not limited to the 500 elements that the plugin takes at a time: the script splits them. One request to
  the plugin still holds 2 MB at most, some thousands of elements.
- `... render <file.excalidraw.md> --png <out.png>`: any drawing in a visible folder. `--crop x,y,w,h` enlarges a
  part, in drawing coordinates.
- The theme of the drawing and of the PNG is the setting `theme` (`auto`: the one Obsidian shows now). `--light` or
  `--dark` on `build` and `render` forces it for the PNG.
- `... read <file>`: texts and links of a diagram, and whom each arrow joins. `--json <out.excalidraw>` saves the
  uncompressed drawing, to a file that is not among the notes. A drawing of the vault is read, checked and rendered
  only in a visible folder.
- `... icons [name ...] --png <out.png>`: a picture of the icons; `icons --search <word>` lists Lucide names.
- `... check <file>`: only the report. Drawings made by hand have many entries: they follow other rules.
- If the app does not start or answer, stop and report it: never write the drawing to disk yourself.

Put the scene in a temporary folder, never among the notes.

```python
# Colour names of the default palette: with another palette use the ones that `config` prints.
from excalidraw import *

text(40, 0, "Title", 60)
text(40, 80, "The sentence to remember.", 26, "secondary")
user = icon("user", 40, 200, 80, "blue")                       # x, y, size, colour without shade (or ink, inactive)
text(user.cx, 292, "User", 22, align="center")                 # x is the centre with align="center"
api = rect(320, 190, 220, 100, "blue.soft", "blue.line", label="API", size=26, link="API Gateway")
arrow(user, api, "HTTPS", color="blue.line")                   # attached to both ends, label on the line
for i, name in enumerate(["orders", "users"]):
    s = rect(700, 160 + i * 100, 200, 60, "panel", "inactive", label=name, code=True)
    arrow(api, s, via=[(620, api.cy), (620, s.cy)])            # points in between, here for right angles
```

- Shapes: `rect`, `ellipse`, `diamond` `(x, y, w, h, fill, stroke, sw=2, style="solid"|"dashed"|"dotted", label, size,
  code, color, link, overlap)`. `rect` also has `rounded` and `sub` (with `sub_size`, `sub_code`): a smaller line under
  the label, such as a role or the methods of a class. `fill=None` and `stroke=None` are transparent.
- `text(x, y, s, size=20, color, code, align, link)`, `line(points, color, sw, style, curve)`.
- `icon(name, x, y, size, color, link)` is centred in the square of side `size`; its `w` and `h` are those of the
  drawing, often smaller: compute from them, not from `size`.
- `arrow(a, b, label, color, sw, style, via, out, into, curve, size, ink, code, overlap, above)`: `size`, `ink`
  (colour) and `code` are of the label, which interrupts the arrow; `above=True` puts it over a level arrow, or to the
  right of a plumb one. `a` and `b` are elements or points.
- `arrow` also has `head="arrow"` and `tail=None`, the symbols at `b` and at `a`: `"arrow"` open, `"triangle"` full,
  `"triangle_outline"` empty, `"diamond"` full, `"diamond_outline"` empty, `None`. With these the ends touch the
  shapes, as UML wants; with an open head add `touch=True`. An arrow that touches stays on the border when Obsidian
  opens and saves the drawing; the others keep the plugin's own small gap.
- `polygon(points, fill, stroke, sw, overlap)`: a closed figure.
- `out` and `into` choose the side, as `"top"` or `("top", 0.25)`. For a straight arrow give only one of the two: the
  other end lines up by itself, so two parallel arrows into the same side stay attached to it. An arrow that starts or
  ends at a point leaves no gap: stop it 6 before a border.
- Several elements that go to the same one (classes that implement an interface): one `arrow` for the trunk and a
  `line` for each branch. Dashed arrows that share a stretch look like a solid line.
- `group(a, b)`: they move together. `link(e, note)`. `measure(s, size, code)`: width and height of a text.
- Every element has `x, y, w, h, right, bottom, cx, cy`: place things from one another, not by guess.
- `overlap=True` on a shape or a line declares an overlap that you want, so that the report stays true.
- The scene is run twice, the first time only to collect its texts and icons: it must not write files or depend on
  what a previous run left.

## Closing
- Look at the PNG as a reader who does not know the topic: is the message clear in a few seconds, does the eye know
  where to go, does anything touch or crowd? Correct the scene and build again until it reads well, then stop.
- Zero problems in the report is necessary, not sufficient: it sees geometry, not clarity.
- Reply with: the path of the diagram, the sentence it carries, what each colour means, the links, the assumptions and
  the path of the scene.
