"""Parametric case for the Waveshare 13.3inch e-Paper (K) panel + Raspberry Pi Zero 2 W.

Run:  pip install cadquery ;  python3 case.py
Writes STEP and STL files for every part into ./out

All sizes in millimetres. The part is modelled as seen from the FRONT:
X to the right, Y up, Z from the front face (0) towards the back.

>>> MEASURE YOUR PANEL BEFORE PRINTING and edit the four BORDER_* values and
>>> the FPC_* values below. They are the only numbers taken from photos, not
>>> from a datasheet.
"""
import os

import cadquery as cq

# ---------------------------------------------------------------- panel
PANEL_W, PANEL_H, PANEL_T = 286.32, 212.26, 1.20      # glass outline (datasheet)
ACTIVE_W, ACTIVE_H = 275.52, 195.16                   # picture area (datasheet)
BORDER_LEFT = 5.4          # glass edge to picture edge  (assumed: centred)
BORDER_RIGHT = 5.4
BORDER_TOP = 4.5           # ASSUMED - measure
BORDER_BOTTOM = 12.6       # ASSUMED - measure (the edge the ribbon leaves from)
FPC_CENTRE_X = 0.0         # ribbon centre relative to the panel centre - measure
FPC_W = 30.0               # ribbon width where it leaves the glass - measure

# ---------------------------------------------------------------- case
CLEAR = 0.6                # gap around the glass
WALL = 7.5                 # frame wall width
LIP_T = 2.0                # bezel thickness in front of the glass
CAVITY = 6.0               # depth behind the bezel lip
PLATE_T = 3.0              # back plate thickness
FELT_GAP = 0.6             # room for thin felt/foam between glass and backing slab
WINDOW_MARGIN = 1.0        # bezel opening is this much larger than the picture, per side
BACK_SPLIT_X = -50.0       # where the back plate is cut (frame is cut at x = 0)
BAY_H = 27.0               # electronics cover height (outside)

POCKET_W, POCKET_H = PANEL_W + 2 * CLEAR, PANEL_H + 2 * CLEAR
OUT_W, OUT_H = POCKET_W + 2 * WALL, POCKET_H + 2 * WALL
FRAME_D = LIP_T + CAVITY
SLAB_T = CAVITY - PANEL_T - FELT_GAP
Z_BACK = FRAME_D + PLATE_T            # rear surface of the back plate

WIN_X0 = -PANEL_W / 2 + BORDER_LEFT - WINDOW_MARGIN
WIN_X1 = PANEL_W / 2 - BORDER_RIGHT + WINDOW_MARGIN
WIN_Y0 = -PANEL_H / 2 + BORDER_BOTTOM - WINDOW_MARGIN
WIN_Y1 = PANEL_H / 2 - BORDER_TOP + WINDOW_MARGIN

# frame-to-back screws (M3 x 8), positions on the wall centre line
_wy = OUT_H / 2 - WALL / 2
_wx = OUT_W / 2 - WALL / 2
EDGE_SCREWS = ([(x, s * _wy) for s in (1, -1) for x in (-138, -100, -62, -38, -12, 12, 50, 95, 138)]
               + [(s * _wx, y) for s in (1, -1) for y in (-70, 0, 70)])

# electronics bay (inside dimensions) and Pi Zero position
BAY_X0, BAY_X1 = -28.0, 66.0
BAY_Y0, BAY_Y1 = -104.0, -14.0
PI_X0, PI_Y0 = 32.0, -92.0                       # Pi Zero stands upright: 30 wide, 65 tall,
                                                 # with room above and below for the HAT ribbon
PI_HOLES = [(PI_X0 + 3.5, PI_Y0 + 3.5), (PI_X0 + 26.5, PI_Y0 + 3.5),
            (PI_X0 + 3.5, PI_Y0 + 61.5), (PI_X0 + 26.5, PI_Y0 + 61.5)]
BAY_EARS = [(-36.0, -95.0), (-36.0, -25.0), (-5.0, -6.0), (50.0, -6.0)]
SLOT_Y0, SLOT_Y1 = -99.0, -92.0                  # ribbon slot through the back plate
SPACER_POS = [(-110.0, 78.0), (110.0, 78.0)]     # wall-mount spacers
SPACER_EAR_DX = 20.0


def box(x0, x1, y0, y1, z0, z1):
    return cq.Workplane("XY").box(x1 - x0, y1 - y0, z1 - z0, centered=False).translate((x0, y0, z0))


def cyl(x, y, z0, z1, d):
    return cq.Workplane("XY").circle(d / 2).extrude(z1 - z0).translate((x, y, z0))


# ---------------------------------------------------------------- frame
def frame():
    f = box(-OUT_W / 2, OUT_W / 2, -OUT_H / 2, OUT_H / 2, 0, FRAME_D)
    f = f.edges("|Z").fillet(4.0)
    f = f.faces("<Z").edges().chamfer(1.2)
    f = f.cut(box(-POCKET_W / 2, POCKET_W / 2, -POCKET_H / 2, POCKET_H / 2, LIP_T, FRAME_D + 1))
    win = box(WIN_X0, WIN_X1, WIN_Y0, WIN_Y1, -1, LIP_T + 1)
    f = f.cut(win)
    # soften the inside edge of the window so the bezel casts less shadow
    bevel = (cq.Workplane("XY").rect(WIN_X1 - WIN_X0 + 2.4, WIN_Y1 - WIN_Y0 + 2.4)
             .workplane(offset=1.2).rect(WIN_X1 - WIN_X0, WIN_Y1 - WIN_Y0).loft(combine=True)
             .translate(((WIN_X0 + WIN_X1) / 2, (WIN_Y0 + WIN_Y1) / 2, 0)))
    f = f.cut(bevel)
    # room for the ribbon to fold back around the bottom edge of the glass
    f = f.cut(box(FPC_CENTRE_X - FPC_W / 2 - 8, FPC_CENTRE_X + FPC_W / 2 + 8,
                  -POCKET_H / 2 - 3.5, -POCKET_H / 2 + 1, LIP_T, FRAME_D + 1))
    for x, y in EDGE_SCREWS:                                  # pilot holes for M3 self-tapping
        f = f.cut(cyl(x, y, FRAME_D - 6.8, FRAME_D + 1, 2.6))
    for sy in (1, -1):                                        # 1.75 mm filament dowels across the seam
        f = f.cut(cq.Workplane("YZ").circle(1.0).extrude(16).translate((-8, sy * _wy, FRAME_D / 2 + 0.5)))
    return f


def split_x(solid, x, keep_left):
    big = 400
    cutter = box(x, big, -big, big, -50, 100) if keep_left else box(-big, x, -big, big, -50, 100)
    return solid.cut(cutter)


# ---------------------------------------------------------------- back plate
def back():
    b = box(-OUT_W / 2, OUT_W / 2, -OUT_H / 2, OUT_H / 2, FRAME_D, Z_BACK)
    b = b.edges("|Z").fillet(4.0)
    b = b.faces(">Z").edges().chamfer(0.8)
    s = 0.35                                                  # slab clearance inside the pocket
    slab = box(-POCKET_W / 2 + s, POCKET_W / 2 - s, -POCKET_H / 2 + s, POCKET_H / 2 - s,
               FRAME_D - SLAB_T, FRAME_D)
    b = b.union(slab)
    # ribbon channel in the slab and slot through the plate
    b = b.cut(box(FPC_CENTRE_X - FPC_W / 2 - 6, FPC_CENTRE_X + FPC_W / 2 + 6,
                  -POCKET_H / 2 - 1, SLOT_Y1, FRAME_D - SLAB_T - 1, FRAME_D))
    b = b.cut(box(FPC_CENTRE_X - FPC_W / 2 - 4, FPC_CENTRE_X + FPC_W / 2 + 4, SLOT_Y0, SLOT_Y1,
                  FRAME_D - 1, Z_BACK + 1))
    for x, y in EDGE_SCREWS:                                  # clearance + head recess, M3
        b = b.cut(cyl(x, y, FRAME_D - 1, Z_BACK + 1, 3.4))
        b = b.cut(cyl(x, y, Z_BACK - 1.5, Z_BACK + 1, 6.4))
    pilots = [(x, y, 2.6) for x, y in BAY_EARS] + [(x, y, 2.1) for x, y in PI_HOLES]
    for cx, cy in SPACER_POS:
        pilots += [(cx - SPACER_EAR_DX, cy, 2.6), (cx + SPACER_EAR_DX, cy, 2.6)]
    for x, y, d in pilots:
        b = b.cut(cyl(x, y, Z_BACK - 6.0, Z_BACK + 1, d))
    return b


# ---------------------------------------------------------------- electronics cover
def bay_cover():
    t = 2.0
    x0, x1, y0, y1 = BAY_X0 - t, BAY_X1 + t, BAY_Y0 - t, BAY_Y1 + t
    c = box(x0, x1, y0, y1, Z_BACK, Z_BACK + BAY_H)
    c = c.edges("|Z").fillet(3.0)
    c = c.faces(">Z").edges().chamfer(1.0)
    c = c.cut(box(BAY_X0, BAY_X1, BAY_Y0, BAY_Y1, Z_BACK - 1, Z_BACK + BAY_H - t))
    for x, y in BAY_EARS:
        ear = cyl(x, y, Z_BACK, Z_BACK + 3, 11)
        # bridge from the ear to the wall
        bx0, bx1 = (min(x, x0 + 1), max(x, x0 + 1)) if x < x0 else (x - 5.5, x + 5.5)
        by0, by1 = (y - 5.5, y + 5.5) if x < x0 else (min(y, y1 - 1), max(y, y1 - 1))
        c = c.union(ear).union(box(bx0, bx1, by0, by1, Z_BACK, Z_BACK + 3))
    c = c.cut(box(BAY_X0, BAY_X1, BAY_Y0, BAY_Y1, Z_BACK - 1, Z_BACK + BAY_H - t))
    for x, y in BAY_EARS:
        c = c.cut(cyl(x, y, Z_BACK - 1, Z_BACK + 4, 3.4))
    # window for the Pi's HDMI / USB / power sockets (they face +X)
    c = c.cut(box(BAY_X1 - 1, x1 + 1, PI_Y0 + 3, PI_Y0 + 62, Z_BACK + 2.5, Z_BACK + 13))
    # microSD access at the top end of the Pi
    c = c.cut(box(PI_X0 + 7, PI_X0 + 23, BAY_Y1 - 1, y1 + 1, Z_BACK + 3, Z_BACK + 8))
    # ventilation slots in the rear face
    for i in range(6):
        c = c.cut(box(BAY_X0 + 12 + i * 12, BAY_X0 + 15 + i * 12, BAY_Y0 + 14, BAY_Y1 - 14,
                      Z_BACK + BAY_H - t - 1, Z_BACK + BAY_H + 1))
    return c


# ---------------------------------------------------------------- wall-mount spacer
def wall_spacer(cx, cy):
    w, t = 26.0, 2.4
    s = box(cx - w / 2, cx + w / 2, cy - w / 2, cy + w / 2, Z_BACK, Z_BACK + BAY_H)
    s = s.edges("|Z").fillet(3.0)
    s = s.cut(box(cx - w / 2 + t, cx + w / 2 - t, cy - w / 2 + t, cy + w / 2 - t, Z_BACK - 1, Z_BACK + BAY_H - 3))
    for dx in (-SPACER_EAR_DX, SPACER_EAR_DX):
        s = s.union(cyl(cx + dx, cy, Z_BACK, Z_BACK + 3, 11))
        s = s.union(box(min(cx + dx, cx + dx / abs(dx) * (w / 2 - 1)), max(cx + dx, cx + dx / abs(dx) * (w / 2 - 1)),
                        cy - 5.5, cy + 5.5, Z_BACK, Z_BACK + 3))
    s = s.cut(box(cx - w / 2 + t, cx + w / 2 - t, cy - w / 2 + t, cy + w / 2 - t, Z_BACK - 1, Z_BACK + BAY_H - 3))
    for dx in (-SPACER_EAR_DX, SPACER_EAR_DX):
        s = s.cut(cyl(cx + dx, cy, Z_BACK - 1, Z_BACK + 4, 3.4))
    # keyhole: the screw head enters the large hole, then the clock drops onto the narrow slot above it
    s = s.cut(cyl(cx, cy - 4.5, Z_BACK + BAY_H - 4, Z_BACK + BAY_H + 1, 9.5))
    s = s.cut(box(cx - 2.4, cx + 2.4, cy - 4.5, cy + 5.0, Z_BACK + BAY_H - 4, Z_BACK + BAY_H + 1))
    s = s.cut(cyl(cx, cy + 5.0, Z_BACK + BAY_H - 4, Z_BACK + BAY_H + 1, 4.8))
    return s


# ---------------------------------------------------------------- desk foot
def foot():
    """Slide-on foot. Drawn in its own frame: profile in the Y-Z plane, 28 mm wide.
    The clock's bottom edge drops into the slot and leans back 10 degrees."""
    slot_w = Z_BACK + 0.5                      # slot width for the 11 mm thick clock edge
    lean = 10.0
    # profile points are (height, depth): depth is negative towards the viewer
    prof = (cq.Workplane("YZ").polyline([(0, -12), (0, 80), (4, 80), (48, 28), (48, 12), (16, 2), (16, -12)])
            .close().extrude(28))
    slot = (cq.Workplane("XY").box(40, 60, slot_w, centered=(True, False, False))
            .rotate((0, 0, 0), (1, 0, 0), lean).translate((14, 6, 0)))
    return prof.cut(slot)


def pi_spacer():
    return cq.Workplane("XY").circle(3.25).circle(1.45).extrude(4.0)


def main():
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
    os.makedirs(out, exist_ok=True)
    fr, bk = frame(), back()
    parts = {
        "frame_left": split_x(fr, 0.0, True),
        "frame_right": split_x(fr, 0.0, False),
        "back_left": split_x(bk, BACK_SPLIT_X, True),
        "back_right": split_x(bk, BACK_SPLIT_X, False),
        "electronics_cover": bay_cover(),
        "wall_spacer": wall_spacer(*SPACER_POS[0]),
        "foot": foot(),
        "pi_spacer": pi_spacer(),
    }
    for name, shape in parts.items():
        cq.exporters.export(shape, os.path.join(out, name + ".step"))
        cq.exporters.export(shape, os.path.join(out, name + ".stl"), tolerance=0.02, angularTolerance=0.1)
        bb = shape.val().BoundingBox()
        print(f"{name:18s} {bb.xlen:6.1f} x {bb.ylen:6.1f} x {bb.zlen:5.1f} mm   volume {shape.val().Volume() / 1000:6.1f} cm3"
              f"   solids {len(shape.solids().vals())}")
    asm = cq.Assembly()
    for name in ("frame_left", "frame_right", "back_left", "back_right", "electronics_cover"):
        asm.add(parts[name], name=name)
    asm.add(parts["wall_spacer"], name="wall_spacer_1")
    asm.add(wall_spacer(*SPACER_POS[1]), name="wall_spacer_2")
    asm.save(os.path.join(out, "assembly.step"))
    print(f"outer size {OUT_W:.1f} x {OUT_H:.1f} mm, thickness {Z_BACK:.1f} mm (+{BAY_H:.0f} mm at the electronics cover)")
    print(f"bezel window {WIN_X1 - WIN_X0:.1f} x {WIN_Y1 - WIN_Y0:.1f} mm")
    return parts


if __name__ == "__main__":
    main()
