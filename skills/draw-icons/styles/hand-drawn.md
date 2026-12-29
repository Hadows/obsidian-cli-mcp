# Hand-drawn

A trembling ink line over a colour that is a little out of register, with slanting strokes for the shade.

`new_icon(name, x, y, sw=2.5, rough=1)`, rich `new_icon(name, x, y, rich=True, sw=3.5, rough=1)`

| | Simple | Rich |
|---|---|---|
| Contour | 2.5 | 3.5 |
| Detail | none | `sw=2` |
| Radius of the corners | 0 | 0 |
| Elements, washes and hatches included | 7 to 12 | 11 to 35 |

- Contour and details are `@ink`, corners are sharp. Straight sides are `p.rect` or `p.line`, which the tool makes tremble.
- **Curves have few nodes**, 3 to 6 in all: with many the line gets lumps. For an arch, a dome or part of a circle
  `p.curve(arc(..., every=45))`; for a whole one `p.ellipse`.
- The colour has two layers, both under the outline, so draw them first:
  1. `p.wash(nodes, hue, curve=False)`: the colour of a part. Give the shape of the part: the tool moves it out of register.
  2. `p.hatch(nodes, hue, curve=False, cross=False, right_of=None)`: slanting strokes, only on the **right half** of the
     coloured main masses, `right_of=<its middle>`. A mass left as white paper has none.
  `hue` has no shade: `"@orange"`. With `curve=True` the nodes are those of a curve.
- `cross=True` marks a recess or a second material (an inner ear, a flap, metal straps), only in the rich icon.
- Simple: washes on 1 to 3 parts, one hatch, no cross-hatch. The other parts stay empty paper.
- Rich: a wash on each coloured part, which are most of the figure; the ground or the base may stay paper.
- White parts stay empty. A part that must hide the hatch behind it (a lock, an eye, a bubble) has `fill="@background"`.
- Small full dots (a pupil, a nose) are `fill="@ink", stroke="@ink"`.
- The tremble comes from the name of the icon and repeats at each build. An ugly stroke: try `seed=1`, `2`, ... in `new_icon`.

**Good at:** warmth, sketches and explanations, organic subjects in the rich version; it matches Excalidraw's own look.
**Struggles with:** small sizes; long parallel lines, which seem to touch; tidy technical diagrams.
**Smallest size:** 40.
