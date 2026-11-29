# The 20 November case

> **Superseded.** This is the first case design. The veneered v3 model replaces it and is not in this
> repository. These notes and files are kept for reference only.

Files are in `out/`. Import the STEP files into Bambu Studio (or use the STLs).

| Part | Qty | Size (mm) | Print orientation |
|---|---|---|---|
| `frame_left`, `frame_right` | 1 each | 151 x 229 x 8 | Front face on the bed |
| `back_left` | 1 | 101 x 229 x 7.2 | Flat rear face on the bed |
| `back_right` | 1 | 201 x 229 x 7.2 | Flat rear face on the bed |
| `electronics_cover` | 1 | 110 x 106 x 27 | Vented face on the bed, supports for the screw ears |
| `wall_spacer` | 2 | 51 x 26 x 27 | Keyhole face on the bed, supports for the ears (wall mounting only) |
| `foot` | 2 | 28 x 48 x 92 | On its side (desk use only) |
| `pi_spacer` | 4 | 6.5 dia x 4 | Flat |

Assembled size: 302.5 x 228.5 mm, 11 mm thick, plus 27 mm at the electronics cover.
PLA or PETG, 0.2 mm layers, 3 walls, 15 % infill is plenty.

Hardware: 32 M3 x 8 screws (24 around the edge, 4 for the cover, 4 for the
wall spacers), 4 M2.5 x 10 screws for the Pi, two 16 mm offcuts of 1.75 mm
filament as alignment pins, thin felt or foam (about 0.5 mm) to sit behind the
glass. Screws cut their own thread in the printed pilot holes.

### Measure before you print

Four numbers in `case.py` are estimates from product photos, because the
panel's mechanical drawing was not available:

- `BORDER_TOP` (4.5) and `BORDER_BOTTOM` (12.6): glass edge to picture edge.
- `FPC_CENTRE_X` (0) and `FPC_W` (30): where the ribbon leaves the bottom edge
  and how wide it is.

When the panel arrives, measure those, edit the values at the top of `case.py`
and run `pip install cadquery && python3 case.py` to regenerate the parts. Or
send the numbers to Claude and ask for updated files.

### Wooden frame instead

A wooden frame works well and only the front changes. Keep the printed
`electronics_cover`, `pi_spacer` and (for a wall) `wall_spacer` parts, and screw
them to a 3 mm plywood or MDF backing board in place of the printed back.

| What | Size (mm) | Notes |
|---|---|---|
| Glass panel | 286.3 x 212.3 x 1.2 | Datasheet |
| Rebate (recess the glass sits in) | 287.5 x 213.5 | 0.6 clearance each side |
| Rebate depth | 5 or more | Glass 1.2 + felt 0.5 + 3 mm backing board |
| Sight opening | 277.5 x 197.2 | Picture area plus 1 mm each side |
| Lip over the glass | 5.0 left and right, 4.1 top, 12.2 bottom | Top and bottom depend on the borders you measure |
| Lip thickness at the opening | 2 to 3 | Bevel the inside edge so it does not shade the screen |
| Notch in the bottom rebate wall | 46 wide x 3.5 deep, centred | Room for the ribbon to fold back |
| Ribbon slot in the backing board | 38 x 7, centred | 8 to 15 above the bottom edge of the glass |
| Electronics cover footprint | 98 x 94, 27 deep | Sits just above the ribbon slot |

The same warning applies: measure the panel's borders and ribbon position before
cutting. Hold the backing board in with turn buttons so the panel can come out.
Ask Claude for a 1:1 drilling template for the backing board once you have the
measurements.

### Assembly

1. Push the two filament pins into one frame half, add a drop of superglue to
   the seam and join the halves face-down on a flat surface.
2. Lay the panel face-down in the frame, ribbon at the bottom. Fold the ribbon
   gently back over the bottom edge. Never crease it.
3. Lay the felt on the back of the glass. Lower `back_right` on, feeding the
   ribbon through its slot, then `back_left`. Fit the M3 screws around the edge.
   The two back pieces overlap the frame seam, which locks everything together.
4. Screw the Pi to the back plate on the four spacers with its sockets facing
   the cover's side window. Plug in the HAT, adapter board and ribbon.
5. Fit the electronics cover. Add the two wall spacers for wall mounting (two
   screws in the wall, 220 mm apart), or slide the two feet onto the bottom edge
   for a desk.

The power cable plugs into the Pi's micro-USB socket through the side window and
runs behind the clock.
