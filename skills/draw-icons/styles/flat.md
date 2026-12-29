# Flat colour

Masses of colour without a border, split by a hard edge of light and shade.

`new_icon(name, x, y)`, rich `new_icon(name, x, y, rich=True)`; every part has `fill` and no `stroke`.

| | Simple | Rich |
|---|---|---|
| Radius of the corners | 2 to 4; 17 for a domed top | 2 to 3.5; 18 for a domed top |
| Thinnest mass | 6 | 1.2 for a joint, 4 for the rest |
| Empty gap between two masses | 3 | 3 |
| Elements | 4 to 8 | 12 to 31 |

## Tones
Excalidraw reverses the lightness between the themes, so choose by what the reader sees. The tool finds the shade for the
theme of the configuration:

| Name | What it is for |
|---|---|
| `<hue>.lit` | the main mass; the left half of a mass |
| `<hue>.shade` | the second mass; the right half of a lit mass |
| `<hue>.deep` | what is behind or supports; the right half of a shaded mass |
| `<hue>.shine` | a highlight: one or two small parts |
| `white`, `grey` | white parts of the subject, and their shade |
| `black` | holes and the darkest small parts: keyhole, pupil, nose, window |

Stone and metal without a hue of their own: `grey` lit, with a facet in `white`. In the other theme `white` and `black`
swap (a white band turns black): the icon must hold also so.

- Neighbouring masses of the same hue differ by at least one step, or have a gap of 3 between them. Between `deep` and
  `shade` the step is small in the light theme: put a gap, a joint or another part there.
- `shine` may be hardly lighter than `lit` in the dark theme: lay a highlight on a darker tone too, or do without it.
- `white` touches the page in the light theme and is nearly lost on it: keep it inside another mass, or beside one.
- Ends of bars are half circles: `r` is half of the thickness.

## Simple
4 to 8 masses, each in one tone. No split, no joints, no highlight.

## Rich
- Each main mass is split by a **hard edge at its own middle**: draw it whole in its tone, then the same call again one
  step darker with `right_of=<its middle>`. Small and rear parts are not split. A folded surface may show its facets
  instead, each in a tone. A ribbon is split along its length: `band(nodes, 6)`, then `band(nodes, 3, 1.5)`.
- A band across a mass is split at the same place as the mass, one step for each side.
- Joints are bars 1.2 thick, one step from the mass they lie on.
- A band or a strap follows the outline of its mass: compute its ends from the outline, so that it never sticks out.

**Good at:** recognition at a glance and small, living things, materials, the protagonist of a drawing.
**Struggles with:** the other theme (light and dark parts swap); coloured panels, where the holes keep the colour of the
page; many hues in a diagram where colour already has a meaning.
**Smallest size:** 24.
