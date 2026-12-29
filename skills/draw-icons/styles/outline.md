# Outline

Lines of one weight, nothing filled, one accent.

`new_icon(name, x, y, sw=4)`, rich `new_icon(name, x, y, rich=True, sw=6)`

| | Simple | Rich |
|---|---|---|
| Contour | 4 | 6 |
| Detail | none | `sw=2.5` |
| Radius of the corners | 2.5 to 5; 17 for a domed top | 2 to 4; 17 for a domed top |
| Distance between the axes of two strokes | at least 6 | at least 4 |
| Elements | 4 to 10 | 8 to 31 |

- **No fill at all**, `@background` included: the icon must work on any panel.
- Everything is `@ink` except **one accent**, in `<hue>.line`: the part that says what the subject is for, or where the eye
  must land (the flap of a message, a lock, a nose, the liquid of a potion). It may be several strokes that are one thing (a
  lamp and its rays). Its details take the same colour. Never two.
- A part in front does not hide what is behind: stop the lines behind it 4 units before its stroke, or leave them open.
- Lines cross only where two real joints cross. Otherwise they end on another line, or stop at least 2 units before it.
- A dot is a short stroke: 3 units long in the simple icon, 1.5 in the rich.
- Rich: contour for the silhouette and the main joint, detail for all the rest. No shade: the second weight does its work.
  Spread the details over the whole figure: a rich icon with large empty parts looks like the simple one enlarged.
- Light or a ray is a line that starts at least 4 units from its source.

**Good at:** names in a dense diagram, any background, technical objects, both themes equally.
**Struggles with:** subjects recognised by colour or fur; mechanisms made of thin parts, which look light beside full ones.
**Smallest size:** 32.
