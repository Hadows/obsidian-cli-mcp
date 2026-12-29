"""One icon, a potion, in the three styles, each simple (80) and rich (240).

    python ../scripts/draw_icons.py preview potion.py --png <file.png>

The colours have the default names with «@» in front, which hold with any palette.
"""
from excalidraw import *



def glass(every):
    """The outline of the bottle: the neck, and the round part from the right of the neck to its left."""
    first, *middle, last = arc(40, 50, 24, 14.5, 345.5, every=every)
    return [(46, 14, 1), (*first, 1), *middle, (*last, 1), (34, 14, 1)]


GLASS, SKETCHED = glass(7.5), glass(52)  # a curve drawn by hand has few nodes
LIQUID = arc(40, 50, 24, 80, 280)  # what is under the surface, at y 46


def outline(p, rich, hue, cork):
    p.curve(GLASS, stroke="@ink")
    p.line((28, 14), (52, 14))
    p.polygon([(35, 11), (35, 5), (45, 5), (45, 11)], 2, stroke="@ink", closed=False)
    if not rich:
        p.line((21, 46), (59, 46), stroke=f"{hue}.line")  # the accent: the one thing that says «potion»
        p.line((35, 57), (38, 57), stroke=f"{hue}.line")
        p.line((45, 62), (48, 62), stroke=f"{hue}.line")
        return
    p.curve([(20, 46), (27, 44), (34, 46), (41, 48), (48, 46), (54, 44), (60, 46)], stroke=f"{hue}.line")
    for x, y, r in ((33, 58, 3.5), (46, 63, 2.5), (49, 54, 1.5)):
        p.ellipse(x, y, r, stroke=f"{hue}.line", sw=2.5)
    p.curve(arc(40, 50, 18.5, 292, 330), stroke="@ink", sw=2.5)  # the light on the glass, on the left
    p.line((38, 19), (38, 25), sw=2.5)
    p.line((29, 71.5), (32, 73), sw=2.5)


def flat(p, rich, hue, cork):
    p.rect(34, 4, 12, 9, 2, fill=f"{cork}.lit")
    p.curve(GLASS, fill=f"{hue}.deep", closed=True)
    p.polygon(LIQUID, fill=f"{hue}.lit")
    if not rich:
        p.rect(28, 12, 24, 6, 3, fill=f"{hue}.shade")
        p.ellipse(33, 57, 3.5, fill="black")
        p.ellipse(46, 62, 3, fill="black")
        return
    p.rect(34, 4, 12, 9, 2, fill=f"{cork}.shade", right_of=40)  # the same part again, only its right half
    p.polygon(LIQUID, fill=f"{hue}.shade", right_of=40)
    p.ellipse(40, 46, 23.5, 3.5, fill=f"{hue}.shine")
    p.rect(28, 12, 24, 6, 3, fill=f"{hue}.lit")
    p.rect(28, 12, 24, 6, 3, fill=f"{hue}.shade", right_of=40)
    for x, y, r in ((32, 58, 3.5), (47, 63, 3), (50, 55, 2)):
        p.ellipse(x, y, r, fill=f"{hue}.shine" if x < 40 else f"{hue}.deep")
    p.polygon([*arc(40, 50, 20.5, 292, 330), *arc(40, 50, 17, 292, 330)[::-1]], fill=f"{hue}.shine")
    p.rect(37, 21, 2, 7, 1, fill=f"{hue}.shine")


def hand_drawn(p, rich, hue, cork):
    p.wash(LIQUID, hue)
    p.hatch(LIQUID, hue, right_of=40)
    if rich:
        p.wash([(35, 5), (45, 5), (45, 12), (35, 12)], cork)
        p.hatch([(35, 5), (45, 5), (45, 12), (35, 12)], cork, cross=True)
    p.curve(SKETCHED, stroke="@ink")
    p.line((28, 14), (52, 14))
    p.line((35, 14), (35, 5), (45, 5), (45, 14))
    p.line((17, 46), (63, 46))
    if not rich:
        p.ellipse(33, 57, 3, fill="@background", stroke="@ink")
        return
    p.line((29, 17.5), (51, 17.5), sw=2)
    for x, y, r in ((32, 58, 4), (46, 63, 3), (49, 54, 2)):
        p.ellipse(x, y, r, fill="@background", stroke="@ink", sw=2)
    p.curve(arc(40, 50, 19, 295, 330, every=18), stroke="@ink", sw=2)


# style: how it draws, width of its strokes simple and rich, rough
STYLES = {"outline": (outline, 4, 6, 0), "flat": (flat, 2, 2, 0), "hand": (hand_drawn, 2.5, 3.5, 1)}

for i, (style, (draw, thin, thick, rough)) in enumerate(STYLES.items()):
    x = i * 420
    draw(new_icon(f"potion-{style}-rich", x, 0, rich=True, sw=thick, rough=rough), True, "@violet", "@orange")
    draw(new_icon(f"potion-{style}", x + 270, 80, sw=thin, rough=rough), False, "@violet", "@orange")
