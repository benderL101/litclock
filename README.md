# Literature clock

A clock that tells the time with a quote from a book. Every minute it shows a
quote that mentions that time, with the time picked out and the book and author at
the bottom right.

Built for a Waveshare 13.3inch e-Paper HAT (K), 960 x 680 black and white, on a
Raspberry Pi Zero 2 WH, with a KY-040 knob and an Adafruit PowerBoost 1000C
battery backup.

## What has and has not been tested

**On real hardware** (30 November 2026, a Pi Zero 2 WH wired as shown below):
installation, the screen test and automatic updates from GitHub have worked, and
the clock shows solid text with full refreshes (3.5 s each). **Fast updates are
not right yet:** they take 1.3 s, but in the running clock they came out faint,
with earlier quotes left behind. Until that is fixed, `config.toml` sets
`use_partial_refresh = false`, so every minute is a full, flashing refresh.
Waveshare advises at least 3 minutes between refreshes, so treat this as
temporary. `python3 tools/test_fast_updates.py` (stop the clock first) shows fast
updates five different ways, to compare by eye.

| Tested on a PC, and by the tests GitHub runs on Debian | **Not yet confirmed on real hardware** |
|---|---|
| Layout of every quote at every text size | Fast updates (see above), and ghosting and timing over hours |
| Timing, including both daylight saving changes | The knob and its wiring (tested with the `gpiozero` library's simulated pins) |
| Knob menu, battery logic, updates with rollback, settings page | The battery, power and switch wiring, and a real shutdown |
| | The Wi-Fi setup hotspot and changing Wi-Fi |
| | The settings page beyond its sign-in page |

Start with [the display test](#2-test-the-screen), then the knob, and wire the
battery last. The knob and battery are optional, so the clock can run from a wall
adapter [while parts are on the way](#6-wiring-the-knob).

## 1. Set up the Raspberry Pi

### Connect the screen

These steps are for the kit with the **e-Paper Driver HAT (B)**: the screen, its
orange ribbon, a small **e-Paper Adapter**, a white ribbon, the driver board and a
cable with nine coloured wires. The chain is:

screen → orange ribbon → adapter → white ribbon → driver board → nine wires → Pi

[Waveshare's photo of the assembled kit](https://www.waveshare.com/img/devkit/LCD/13.3inch-e-Paper-HAT-K/13.3inch-e-Paper-HAT-K-details-3.jpg)
shows the layout.

> - **Keep the Pi unplugged.** Never connect or disconnect anything while it is powered.
> - The screen is glass only 1.2 mm thick. Lay it face up on a clean cloth on a
>   flat surface, supported all over, with nothing resting on it. Hold it by its
>   edges, never by the ribbon.
> - Do not crease the orange ribbon or bend it towards the front of the screen. Do
>   not touch the gold contacts or use metal tools on them.

**Lay out the parts.** Screen face up (you can then read **FPC-7701 REV.B** on its
orange ribbon). The adapter goes at the end of that ribbon with its **sockets
facing up** and an empty socket towards the screen. The driver board goes beyond
the white ribbon, labelled side up. Move the boards to suit the orange ribbon.

**Ribbons.** Each socket has a black latch. On the adapter it is on the side
nearest the middle of the board.

1. With a fingernail, lift the latch by its edge furthest from where the ribbon
   goes in. It is delicate: if gentle pressure does not move it, stop and check.
2. Slide the ribbon straight in from the other side (cream on these sockets) until
   it stops, with both corners level. It needs very little force.
3. Hold it there and press the latch flat. A very light tug should not move it.

| Ribbon | Which way up |
|---|---|
| Orange, into the adapter | **FPC-7701 REV.B** and the gold stripes facing **up** |
| White, at both ends | Its printing facing **up** |

**Switch.** Set **Interface Config** on the driver board to **0** (4-line SPI).

**Nine wires.** Do not plug the driver board onto the Pi, although Waveshare's
photos also show it mounted that way: it would cover pins that the knob and
battery use. Connect it with the wires instead.

![Raspberry Pi pin map for the nine screen wires](docs/wiring-screen-pins.svg)

To find pin 1, hold the Pi parts side up with the memory card slot at the top and
the pins on the right. Pin 1 is the top pin of the **inner** column and pin 2 is
beside it, nearer the edge. Odd numbers run down the inner column and even numbers
down the outer one. Underneath, pin 1 has a **square solder pad**. If the two
checks disagree, stop.

| Label on driver board | Wire colour | Pi pin | Pi signal |
|---|---|---|---|
| VCC | red | **1** | 3.3 V |
| GND | black | **9** | ground |
| DIN | blue | **19** | GPIO10 |
| SCLK | yellow | **23** | GPIO11 |
| CS | orange | **24** | GPIO8 |
| DC | green | **22** | GPIO25 |
| RST | white | **11** | GPIO17 |
| BUSY | purple | **18** | GPIO24 |
| PWR | brown | **12** | GPIO18 |

The labels are what count. The colours are those on the cable this clock was built
with, so follow each wire to the white plug and check it against its label. **Before
powering up, check that pins 2 and 4 are empty** (they are 5 V) and that every
connector is pushed fully on. The PowerBoost uses pin 2
[later](#7-battery-and-safe-shutdown).

### Prepare the memory card

In [Raspberry Pi Imager](https://www.raspberrypi.com/software/), choose
**Raspberry Pi Zero 2 W**, then **Raspberry Pi OS Lite (64-bit)** (under
*Raspberry Pi OS (other)*), and your memory card. This erases the card. In the
settings, enter:

- a computer name, such as `litclock` (this is `<pi-name>` below)
- a username and password
- your Wi-Fi name and password, using a **2.4 GHz** network (this Pi cannot use 5 GHz)
- your Wi-Fi country (AU) and time zone
- **SSH** on, using a password

### Install the clock

Put the card in the Pi, plug a 5 V adapter into **PWR IN** and wait about five
minutes the first time. Then, from your computer:

```
ssh <user>@<pi-name>.local
```

and on the Pi:

```
sudo apt-get update && sudo apt-get install -y git
git clone https://github.com/benderL101/litclock.git
cd litclock
bash install.sh
sudo reboot
```

Use `git clone`, not a copied folder: that is what makes automatic updates work.
`install.sh` turns on SPI, installs the packages and typefaces, sets the time zone
to Australia/Sydney (`TIMEZONE=Australia/Perth bash install.sh` for another),
downloads the quotes, and makes the clock and updater start on boot. At the end it
prints the settings page PIN. Running it again is safe.

## 2. Test the screen

Log in to the Pi again, then:

```
cd litclock
sudo systemctl stop litclock
python3 tools/test_display.py     # one flashing full refresh, then three fast updates
sudo systemctl start litclock
```

It prints how long each step takes and says what to check if something is wrong.
When it works, the screen flashes, shows the test message and ends on *Fast update
3 of 3*. The full refresh normally takes about 3 to 5 seconds.

| Problem | Check |
|---|---|
| The full refresh takes under a second and nothing changes | Red, black, brown and purple wires; both ribbons |
| "panel stayed busy" | White and purple wires; both ribbons |
| Scrambled or partial picture | Blue, yellow, green and orange wires; the switch at 0 |
| "SPI is not on" | Run `sudo reboot`, then test again |

**Before changing any wire or ribbon,** run `sudo shutdown -h now`, wait about 30
seconds and unplug the Pi.

## 3. Using the clock

### The knob

| On the clock face | In the menu |
|---|---|
| Turn: another quote for this minute | Turn: move, or change the highlighted value |
| Press: open the menu | Press: select or save |
| Hold: full refresh | Hold: go back |

The menu has text size, typeface, time style, alignment, book and author, dark
mode, digital time, date, family friendly, quiet hours, full refresh, flip 180°,
the settings page address and PIN, Wi-Fi setup, updates, the battery settings and
shut down. It closes by itself after 30 seconds.

### The settings page

On a phone or computer on the same Wi-Fi, open `http://<pi-name>.local:8080` and
enter the PIN (from the end of `install.sh`, from `python3 -m litclock --pin`, or
from the knob menu under *About and settings page*). It shows a live preview, so
you can try sizes and typefaces before saving.

It is plain HTTP, meant for your home network. Do not forward its port to the
internet.

### Settings

| Setting | Choices |
|---|---|
| `text_size` | `xs`, `small`, `medium`, `large` (default), `xl` |
| `font` | `Gelasio` (default) and the typefaces below |
| `time_style` | `bold`, `underline`, `bold_underline`, `plain` |
| `align` | `left`, `centre` |
| `footer_text` (book and author) | `off`, `small`, `medium`, `large` |
| `dark_mode`, `show_time`, `show_date` | `true` / `false` |

`large` already fills the screen as far as its margins allow, so there is limited
room to go bigger. `xl` narrows the margins and line spacing: a typical quote comes
out about 12% bigger, and nearly all gain between 5% and 20% (a very few short ones
gain more). The smaller sizes shrink every quote: `xs` is a little over half the
size of `large`. [config.toml](config.toml) lists every setting, including exact
pixel values.

There are three layers, and later ones win: built-in defaults, `config.toml` (in
GitHub), then `settings.local.json` (on the clock, written by the knob and the
settings page). The second never gets overwritten by the clock, so updates are
never blocked. If a change you push to `config.toml` seems to be ignored, that
setting was changed on the clock: use **Use the settings from GitHub** on the
settings page.

### Typefaces

`install.sh` adds DejaVu Serif and Sans, Liberation Serif and Sans, Typewriter
(Liberation Mono), Linux Libertine, Pagella (like Palatino), Schoolbook,
Vollkorn, Comic Neue and, on newer Raspberry Pi OS (Trixie), Atkinson
Hyperlegible. Some draw wider than others, so the same quote can come out a
different size.

To add your own, put `MyFont-Regular.ttf`, `MyFont-Bold.ttf` and (optionally)
`MyFont-Italic.ttf` in `fonts/`. It appears in the menus. Only add fonts whose
licence allows publishing them, because this repository is public.

## 4. Updates from GitHub

Change anything here on GitHub (a setting, a quote, the code) and the clock picks
it up within about five minutes. **The clock asks GitHub**, so nothing needs to
reach in through your router.

For each new version the clock:

1. unpacks it into a throwaway folder, rebuilds the quotes there if they changed,
   and runs `python3 -m litclock --selftest`;
2. installs it only if that passes, then restarts itself;
3. goes back to the previous version if the new one does not get as far as
   drawing the screen, and skips that version from then on.

So a typing mistake in `config.toml` or broken code stays off the screen. The
self-test cannot catch every kind of mistake, such as one in the display commands.

- **See what happened:** the settings page or the knob's About screen. Details are
  in `state/update.log`, or run `journalctl -u litclock-update`.
- **Check now:** knob menu or settings page. **Turn off:** `auto_update`.
- **It pauses** if you edit a tracked file on the clock, rather than overwrite it.
- **System files** (`install.sh`, the `.service`, `.timer` and `.path` files and
  `tools/litclock-helper`) need `bash install.sh` again. The settings page tells you.

> **Security:** anyone who can push to this repository can run code on your clock.
> Turn on two-factor sign-in for your GitHub account. The part that runs as root
> (shutdown and Wi-Fi) is a separate copy that updates cannot change, but if your
> Pi user can use `sudo` without a password, code on the clock has full control.

## 5. Wi-Fi

If the clock starts and cannot find a network it knows within 90 seconds, it
makes its own hotspot and shows how to join it:

1. On your phone, join **LitClock-Setup** with the password on the screen.
2. Open the address on the screen (`http://10.42.0.1:8080`) and sign in with the PIN.
3. Choose **Wi-Fi settings**, pick your network and enter its password.

If it cannot connect, the hotspot comes back. While the hotspot is up and nobody
is using it, the clock drops it every five minutes to look for known networks, so
a router that was slow to start after a power cut is picked up by itself. A short
dropout while the clock is running does not start the hotspot. You can also start
it from the knob menu (it closes after 10 minutes).

## 6. Wiring the knob

### Before the PowerBoost and switch arrive

![Wiring before the PowerBoost and switch arrive](docs/wiring-before-powerboost.svg)

- Power the Pi from a good 5 V micro-USB adapter (2.5 A is a safe choice) in its
  **PWR IN** port.
- Leave pins 36 and 37 empty, and leave **Low battery shutdown** off (the default).
- Use **Shut down** (settings page or knob) and wait about 30 seconds before
  unplugging, because cutting power while the Pi runs can damage its memory card.
  Plug it back in to start it again.
- The knob is optional. Without it, use the settings page.

### The knob's wires

Wire with the power off. Pin numbers are physical positions on the Pi's header.

| KY-040 | Pi | Physical pin |
|---|---|---|
| CLK | GPIO5 | 29 |
| DT | GPIO6 | 31 |
| SW | GPIO13 | 33 |
| + | **3.3 V** (never 5 V: the board pulls CLK and DT up to it) | 17 |
| GND | GND | 34 |

None of these pins are used by the display. Check it with
`python3 tools/test_hardware.py` (stop the clock first). If it turns the wrong
way, set `knob_reverse = true`.

## 7. Battery and safe shutdown

> **Do not wire LBO or USB straight to the Pi.** Pi pins take 3.3 V at most. LBO
> sits at battery voltage (up to 4.2 V) and USB is the 5 V from the charger
> ([Adafruit's pin guide](https://learn.adafruit.com/adafruit-powerboost-1000c-load-share-usb-charge-boost/pinouts)).

### After the PowerBoost and switch arrive

The screen and knob stay wired as before.

![Wiring after the PowerBoost and switch arrive](docs/wiring-after-powerboost.svg)

You need:

- the PowerBoost 1000C and a 3.7 V LiPo battery
- a charger that can supply 2 A, with thick wires (Adafruit's advice)
- a small on/off switch
- one small Schottky diode, **BAT43 or BAT85** (larger ones such as the 1N5817
  leak more current backwards)
- one 10 kΩ and one 15 kΩ resistor

### Power and switch

| From | To |
|---|---|
| Charger | PowerBoost micro USB socket |
| Battery | PowerBoost JST socket |
| Switch | between PowerBoost `EN` and `GND` |
| PowerBoost `5V` | Pi pin 2 |
| PowerBoost `GND` | Pi pin 6 |

- **Before connecting the battery, check its plug's positive and negative match
  the board.** Adafruit specifically warns about this.
- **The Pi now gets power only through the PowerBoost.** Don't plug a wall adapter
  into the Pi again: it could put voltage back onto the PowerBoost's 5 V output,
  which Adafruit says to avoid while the board is switched off.
- **Instead of the pin 2 and pin 6 wires**, you can solder on the USB-A socket that
  comes with the board and run a USB cable to the Pi's **PWR IN** port. The plugs
  cannot go in reversed. The signal wires below stay the same, including the 15 kΩ
  resistor's connection to ground.
- **The switch is on when open** and off when closed (`EN` joined to `GND`). It only
  carries a signal, so a very small switch is fine. **Shut down first**, wait about
  30 seconds, then switch off. Switching off while the Pi runs is like pulling the
  plug.
- Adafruit's guide does not say whether the battery charges while switched off, so
  check that before relying on it.

### Signal wires

| From | Through | To |
|---|---|---|
| PowerBoost `LBO` | the diode, **stripe towards the PowerBoost** | GPIO26 (pin 37) |
| PowerBoost `USB` | 10 kΩ | GPIO16 (pin 36) |
| GPIO16 (pin 36) | 15 kΩ | GND |

LBO uses a diode and not a resistor divider because Adafruit's guide does not give
the value of the PowerBoost's own pull-up resistor on LBO. With a divider, that
resistor could drag a healthy battery's reading low enough to look flat. With the
diode, the Pi's own 3.3 V pull-up supplies the "fine" level and the PowerBoost can
only pull it down.

### Connect in this order

1. Shut down the Pi and unplug it.
2. Before fitting the diode, check which way round it is with a multimeter's diode
   test: with the black probe on the striped end it reads about 0.2 to 0.4 V, and
   with the probes swapped it shows an open circuit.
3. Wire the PowerBoost, switch, diode and resistors, but **not yet the wires to the
   Pi**.
4. Connect the battery and charger, with the switch open (on). With the black probe
   on `GND`, `5V` should read about +5 to +5.2 V, and the point that will go to
   GPIO16 about 3 V, **never above 3.3 V**. If either is wrong, stop there.
5. Unplug both the charger and the battery, then connect the wires to the Pi.
6. Reconnect them, let the Pi start, then run:

   ```
   cd litclock
   sudo systemctl stop litclock
   python3 tools/test_hardware.py --battery
   ```

   Unplugging the charger should show USB power `absent`, and plugging it in
   `present`. Press Ctrl+C, then `sudo systemctl start litclock`.
7. Only if that works, turn on **Low battery shutdown** in the knob menu or
   settings page. It is off until you do.

### What happens then

The clock shuts down when:

- LBO has been low for 10 seconds with no charger (under 3.2 V), or
- it has been on battery for `battery_minutes` (default 30; 0 waits for LBO).
  This only counts once the clock has seen USB power, so a missing USB wire
  cannot shut it down.

A small battery mark appears bottom left while on battery. Before shutting down
the screen says why (e-paper keeps that without power). Plugging in during the 10
second warning cancels it.

**Restarting:** after a shutdown the PowerBoost still supplies 5 V, so the Pi
stays off, even when the charger comes back. Switch off, then on again, to start
it. Switching off also disconnects the Pi from the battery; until you do, a
shut-down Pi still draws a little from it. Restarting by itself needs extra
hardware and is not decided yet.

## 8. The quotes

`tools/build_quotes.py` merges seven community collections straight from GitHub
(JohsEnevoldsen/literature-clock, cdmoro/literature-clock,
elegantalchemist/literaryclock, kapoorankush/litclock, srosebattles/quoting_clock,
colechang/Literary-Clock and the confident rows of CaptConrado/literaryclock's
mined candidates) and adds the files in `data/`. The result, `data/quotes.json`,
stays on the clock and is never committed.

Coverage when built on 29 November 2026:

- 6,889 different quotes, and every one of the 1,440 minutes has at least one.
- 218 are flagged as not safe for work and hidden by default. With them hidden,
  every minute still has a quote.
- With the filter on, 136 minutes have only one quote, so those repeat daily.
  269 have two, 470 have three, and 565 have four or more.
- Thin minutes also borrow a quote from the same clock time twelve hours away
  when nothing in the quote says morning or evening (636 borrowed in total).
- `data/flag_overrides.csv` un-hides three mildly flagged quotes. Each line is
  `time|start of title|sfw` or `nsfw`.

`data/extras_public_domain.csv` holds 268 quotes found by scanning public-domain
novels (Standard Ebooks and the Gutenberg Time dataset, authors who died before
1955). They were picked by a program and spot-checked, not read one by one, so
expect the odd clumsy one.

**Rotation.** Each minute keeps its own shuffled list and steps one place per
day, so a minute does not repeat a quote until it has shown all of them.

**Adding your own.** One quote per line in `data/my_quotes.csv`. Edit it on
GitHub and the clock rebuilds its quotes by itself.

```
time|timestring|quote|title|author|sfw
06:07|seven minutes past six|It was seven minutes past six when the kettle boiled.|My Book|A. Writer|sfw
```

`time` is 24-hour. `timestring` must appear in the quote exactly; that is the part
picked out. Do not use the `|` character inside a field.

## 9. How the display is driven

- Every minute: a fast partial update (no flashing), started 1.6 s early
  (`lead_seconds`) so it lands on the minute. On a Pi Zero 2 WH the update itself
  took 1.3 s, and a full refresh 3.5 s; the rest of the head start is for drawing
  the quote, which has not been timed on the Pi.
- On the hour: a full refresh, which flashes and clears ghosting.
  `full_refresh_minutes` changes how often.
- The panel is put to sleep between updates, as Waveshare advises.
- If an update fails, the next one is a full refresh.

## Files and development

| Path | What it is |
|---|---|
| `config.toml` | Settings |
| `litclock/` | The program (`clock.py` is the main loop) |
| `tools/` | Quote builder, hardware tests, updater, root helper |
| `tests/` | Automatic tests (no Pi or internet needed) |
| `data/`, `fonts/` | Extra quotes and the Gelasio typeface |
| `case/` | The older 20 November case, superseded ([notes](case/README.md)) |

```
python3 -m unittest discover -s tests          # run the tests
python3 -m litclock --selftest                 # what the updater runs
python3 -m litclock --preview 13:36 test.png   # save any minute as a picture
python3 -m litclock --simulate frames --web-port 8080   # no hardware, with the settings page
```

Without a Pi, run `python3 tools/build_quotes.py` first, and install Pillow.

## Licences

Clock software: yours to use and change. The display register sequences in
`litclock/epd13in3k_fast.py` are adapted from Waveshare's e-Paper examples, whose
permission notice is in that file. Gelasio is under the SIL Open Font Licence
(`fonts/OFL.txt`). The downloaded quote collections belong to their compilers and
the quoted authors, and are for personal use.
