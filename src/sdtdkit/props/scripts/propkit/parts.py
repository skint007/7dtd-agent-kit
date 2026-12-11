"""Small parts shared between models (arcade and casino props first used them). All of them build
in the current local frame of a Builder.surface(): x across the panel, y along it, z out of it."""
import math


def joystick(b, x, y, ball="btn_red", ball_r=0.0175, shaft=0.058):
    with b.at(loc=(x, y, 0)):
        b.lathe([(0.03, 0), (0.03, 0.003), (0.022, 0.006), (0.0, 0.006)], "black_plastic", 14)
        with b.at(rot=(7, -5, 0)):
            b.cyl(0.0055, shaft, "chrome", 8, caps="")
            with b.at(loc=(0, 0, shaft + ball_r * 0.7)):
                b.sphere(ball_r, ball, 12, 8)


def button(b, x, y, mat, r=0.0165):
    with b.at(loc=(x, y, 0)):
        b.lathe([(r, 0), (r, 0.0035), (r * 0.82, 0.0045)], "black_plastic", 12)
        b.lathe([(r * 0.78, 0.002), (r * 0.78, 0.0085), (r * 0.6, 0.0075), (0, 0.0065)], mat, 12)


def coin_door(b, x, y, w=0.30, h=0.40, slots=2):
    """Steel coin door with lit coin slots, a lock and coin return cups. (x, y) is its lower-left corner."""
    f = 0.018
    b.box((x, y, 0), (x + w, y + h, 0.006), "metal_black", skip="D")
    b.box((x + f, y + f, 0.006), (x + w - f, y + h - f, 0.011), "metal_black", skip="D")
    cx = x + w / 2
    span = 0.085 if slots > 1 else 0.0
    for i in range(slots):
        sx = cx + (i - (slots - 1) / 2) * span * 2
        sy = y + h * 0.66
        b.box((sx - 0.026, sy - 0.04, 0.011), (sx + 0.026, sy + 0.04, 0.017), "chrome", skip="D")
        b.box((sx - 0.019, sy - 0.022, 0.017), (sx + 0.019, sy + 0.032, 0.022), "coin_red", skip="D")
        b.box((sx - 0.002, sy - 0.012, 0.022), (sx + 0.002, sy + 0.024, 0.0225), "black_plastic", skip="D")
        ry = y + h * 0.24
        b.box((sx - 0.028, ry - 0.03, 0.011), (sx + 0.028, ry + 0.03, 0.014), "chrome", skip="D")
        b.box((sx - 0.021, ry - 0.023, 0.014), (sx + 0.021, ry + 0.023, 0.0145), "black_plastic", skip="D")
    with b.at(loc=(cx, y + h * 0.46, 0.011)):
        b.lathe([(0.013, 0), (0.013, 0.004), (0.009, 0.007), (0, 0.007)], "chrome", 12)
    # hinge down one side
    with b.at(loc=(x + 0.006, y + 0.03, 0.008), rot=(-90, 0, 0)):
        b.cyl(0.005, h - 0.06, "chrome", 8)


def slats(b, x0, y0, x1, y1, n, mat, depth=0.004):
    """A louvred grille: n bars across a rectangle."""
    b.box((x0, y0, 0), (x1, y1, 0.001), "black_plastic", skip="D")
    step = (y1 - y0) / n
    for i in range(n):
        ya = y0 + i * step + step * 0.2
        b.box((x0 + 0.004, ya, 0.001), (x1 - 0.004, ya + step * 0.5, depth), mat, skip="D")


def screen(b, x0, y0, x1, y1, depth=0.03, mat="screen", bezel="bezel", bulge=0.012):
    """A CRT set back behind a bezel opening. Builds the opening's walls and the tube face."""
    # the walls face into the opening
    b.quad((x0, y1, 0), (x0, y0, 0), (x0, y0, -depth), (x0, y1, -depth), bezel, texel=0.6)
    b.quad((x1, y0, 0), (x1, y1, 0), (x1, y1, -depth), (x1, y0, -depth), bezel, texel=0.6)
    b.quad((x0, y0, 0), (x1, y0, 0), (x1, y0, -depth), (x0, y0, -depth), bezel, texel=0.6)
    b.quad((x1, y1, 0), (x0, y1, 0), (x0, y1, -depth), (x1, y1, -depth), bezel, texel=0.6)
    with b.at(loc=(0, 0, -depth)):
        b.bulge((x0, y0), (x1, y1), bulge, mat, n=5)


def frame(b, lo, hi, hole_lo, hole_hi, mat, z=0.0, art=None, texel=1.0):
    """A flat panel with a rectangular hole: four quads. art maps the image over the whole panel."""
    x0, y0 = lo
    x1, y1 = hi
    hx0, hy0 = hole_lo
    hx1, hy1 = hole_hi

    def q(ax, ay, bx, by):
        uv = None
        if art:
            uv = ((ax - x0) / (x1 - x0), (ay - y0) / (y1 - y0), (bx - x0) / (x1 - x0), (by - y0) / (y1 - y0))
        b.quad((ax, ay, z), (bx, ay, z), (bx, by, z), (ax, by, z), mat, uv, texel=texel)

    q(x0, y0, x1, hy0)
    q(x0, hy1, x1, y1)
    q(x0, hy0, hx0, hy1)
    q(hx1, hy0, x1, hy1)


def ring_pts(r, n, z=0.0, phase=0.0):
    return [(r * math.cos(2 * math.pi * i / n + phase), r * math.sin(2 * math.pi * i / n + phase), z) for i in range(n)]
