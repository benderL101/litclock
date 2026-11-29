# Literature clock

A clock that tells the time with a quote from a book. Every minute it shows a
quote that mentions that time, with the time in bold and the book and author at
the bottom right.

Built for: Waveshare 13.3inch e-Paper HAT (K), 960 x 680 black and white, on a
Raspberry Pi Zero 2 W. Case designed for a 256 mm printer bed (Bambu X1 Carbon).

**Status: the layout, quote rotation and timing logic are tested in simulation.
The display driver and the case have not been tried on real hardware yet.** Run
`tools/test_display.py` first, and measure the panel before printing the case.

## What is in this folder

| Path | What it is |
|---|---|
| `install.sh` | One-time setup on the Pi |
| `config.toml` | Settings (family-friendly filter, refresh, quiet hours, text sizes) |
| `litclock/` | The clock program |
| `tools/build_quotes.py` | Downloads the quote collections and builds `data/quotes.json` |
| `tools/test_display.py` | Quick hardware check |
| `data/extras_public_domain.csv` | 268 extra quotes mined from public-domain novels |
| `data/my_quotes.csv` | Your own quotes go here |
| `data/flag_overrides.csv` | Un-hide or hide individual quotes |
| `fonts/` | Gelasio typeface (SIL Open Font Licence) |
| `case/` | 3D-printable case: STL and STEP files, plus the CadQuery source |

## 1. Set up the Raspberry Pi

1. Flash **Raspberry Pi OS Lite (64-bit)** with Raspberry Pi Imager. In the
   Imager settings set a username, your Wi-Fi name and password, and turn on SSH.
2. Plug the display HAT onto the Pi's 40-pin header and connect the panel's
   ribbon through the small adapter board, as in Waveshare's instructions.
   Leave the two small switches on the HAT as they came in the kit.
3. Power the Pi, wait a minute or two, then copy this folder to it and log in:

   ```
   scp -r litclock <user>@<pi-name>.local:~/
   ssh <user>@<pi-name>.local
   cd litclock
   bash install.sh
   sudo reboot
   ```

`install.sh` turns on SPI, installs four packages, sets the time zone to
Australia/Sydney, downloads the quotes and makes the clock start on boot.

After the reboot the clock starts by itself. To check the screen on its own:

```
sudo systemctl stop litclock
python3 tools/test_display.py     # one flashing full refresh, then three fast updates
sudo systemctl start litclock
```

Useful commands: `sudo systemctl restart litclock`, `journalctl -u litclock -f`
(live log), `python3 -m litclock --preview 13:36 test.png` (save any minute as a
picture without touching the display).

## 2. The quotes

`tools/build_quotes.py` merges seven community collections straight from GitHub
(JohsEnevoldsen/literature-clock, cdmoro/literature-clock,
elegantalchemist/literaryclock, kapoorankush/litclock, srosebattles/quoting_clock,
colechang/Literary-Clock and the confident rows of CaptConrado/literaryclock's
mined candidates) and adds the files in `data/`.

Coverage when built on 21 November 2026:

- 6,889 different quotes, and every one of the 1,440 minutes has at least one.
- 221 quotes are flagged as not safe for work and are hidden by default. With
  them hidden, every minute still has a quote once `data/my_quotes.csv` is included.
- With the filter on, 136 minutes have only one quote, so those repeat daily.
  269 have two, 470 have three, and 565 have four or more.
- Thin minutes also borrow a quote from the same clock time twelve hours away
  when nothing in the quote says morning or evening (636 borrowed in total).
- `data/flag_overrides.csv` un-hides three mildly flagged quotes (00:26, 03:49,
  05:31). Each line is `time|start of title|sfw` or `nsfw`; edit it to taste.

`data/extras_public_domain.csv` holds 268 quotes found by scanning public-domain
novels (Standard Ebooks and the Gutenberg Time dataset, authors who died before
1955) for sentences that state a time. They were picked by a program and
spot-checked, not read one by one, so expect the odd clumsy one. Delete any line
you dislike and rebuild.

**Rotation.** Each minute keeps its own shuffled list and steps one place per
day, so a minute never repeats a quote until it has shown all of them.

**Adding your own.** Put one quote per line in `data/my_quotes.csv`:

```
time|timestring|quote|title|author|sfw
06:07|seven minutes past six|It was seven minutes past six when the kettle boiled.|My Book|A. Writer|sfw
```

`time` is 24-hour. `timestring` must appear in the quote exactly; that is the
part shown in bold. Do not use the `|` character inside a field. Then:

```
python3 tools/build_quotes.py && sudo systemctl restart litclock
```

The build prints how many minutes have 0, 1, 2... quotes, so you can see where
your additions help most.

## 3. How the display is driven

- Every minute: a fast partial update (no flashing), started 1.2 s early so it
  lands on the minute.
- On the hour: a full refresh, which flashes for a few seconds and clears any
  ghosting. Change `full_refresh_minutes` if you want it more or less often.
- The panel is put to sleep between updates, as Waveshare advises.
- If an update fails, the next one is a full refresh.

Settings live in `config.toml`. `quiet_start` / `quiet_end` pause the clock
overnight. `rotate_180 = true` flips the picture if it is upside down in the case.

## 4. The case

Files are in `case/out/`. Import the STEP files into Bambu Studio (or use the STLs).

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

Four numbers in `case/case.py` are estimates from product photos, because the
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

## Licences

Clock software: yours to use and change. The display register sequences in
`litclock/epd13in3k_fast.py` are adapted from Waveshare's e-Paper examples.
Gelasio is under the SIL Open Font Licence (`fonts/OFL.txt`). The downloaded
quote collections belong to their compilers and the quoted authors, and are for
personal use.
