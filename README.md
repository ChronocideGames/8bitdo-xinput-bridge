# 8BitDo Xinput Bridge

Makes the **8BitDo Ultimate 2C Wireless Controller** (USB ID `2dc8:310a`) identify
itself as a standard **Microsoft X-Box 360 pad** (`045e:028e`) on Linux, so apps that
only recognise that identity see a normal gamepad instead of falling back to a raw,
unmapped joystick.

> **Status: confirmed working in Unity, rumble confirmed in a real game.** Tested in a
> real Unity game that previously misread this controller: both sticks and the X/A/B
> buttons the game uses are now read correctly. Everything else (remaining buttons, the
> Z axes / analog triggers) reports correctly in a separate controller-tester app but
> hasn't specifically been checked inside Unity yet. Rumble was confirmed in Saints Row
> IV, feeling identical in spoofed and native mode. Wired and the 2.4GHz dongle both
> work; Bluetooth doesn't (see [Known gaps](#known-gaps)).

## Why

The Linux kernel's `xpad` driver already reads this controller correctly: its buttons
and axes come out in exactly the same layout as a real Xbox 360 pad (`BTN_A/B/X/Y`,
both sticks, both triggers, the d-pad, even rumble capability). The problem is
identity, not layout: Unity's Linux input backend doesn't recognise the `2dc8:310a` ID
when the controller is in XInput mode, falls back to treating it as a generic HID
joystick, and loses the button/axis mapping — the left stick reads as an 8-way digital
input and A reads as B. Reported upstream as
[issuetracker.unity.com/issues/23504](https://issuetracker.unity.com/issues/23504).

This bridge sidesteps the bug by presenting an identity every version of Unity's SDL
backend has always recognised, instead of waiting on a fix.

## What it does

A small daemon grabs the controller's gamepad interface exclusively (so its raw events
never reach anything else) and re-emits every button and axis event, unchanged, through
a virtual uinput device named `Microsoft X-Box 360 pad`. No remapping happens — the
event layout was already correct; only the reported name and USB vendor/product ID
change.

**Run it on demand, not all the time.** Grabbing the controller doesn't make the real
`2dc8:310a` device disappear — it's still visible to every app, just silent, since
`grab()` only blocks event *delivery* to other readers, not enumeration. Anything that
lists connected controllers (Steam, other games, test tools) will still see "8BitDo
Ultimate 2C Wireless Controller" as present and may default to it, in which case it
gets no input at all, with no guarantee the app falls back to the Xbox pad entry. Since
this is a workaround for specific broken Unity games and not a general improvement,
start the bridge only while playing one of them, and stop it afterwards so everything
else keeps using the controller's real identity, which already works fine. See
[Install](#install).

## Requirements

- Linux with udev and systemd. Python 3 with **python-evdev**
  (`sudo apt install python3-evdev`).
- The controller connected over USB (wired, or its 2.4GHz dongle). **Not Bluetooth** —
  confirmed not to work, since the controller identifies with a different USB ID over
  Bluetooth than wired/dongle, which `find_source()` doesn't know about yet; see
  [Known gaps](#known-gaps).
- For the tray icon (optional): **PyQt6** (`sudo apt install python3-pyqt6`).

## Install

```bash
git clone https://github.com/ChronocideGames/8bitdo-xinput-bridge.git
cd 8bitdo-xinput-bridge
./install.sh
```

Run it as your normal user; it asks for your password for the system-wide parts (udev
rule, uinput module). It installs the service but does **not** start or enable it —
see "Run it on demand" above for why. Start it only when you need it, and stop it when
you're done:

```bash
systemctl --user start 8bitdo-xinput-bridge
systemctl --user stop 8bitdo-xinput-bridge

systemctl --user status 8bitdo-xinput-bridge
journalctl --user -u 8bitdo-xinput-bridge -f
```

If you only ever use the controller with one always-Unity setup and don't mind it
running permanently, `systemctl --user enable 8bitdo-xinput-bridge` makes it start at
login too — otherwise leave it disabled and start it by hand per session, or use the
tray icon below.

The service runs the daemon straight from the cloned folder, so don't move it after
installing (or run `./install.sh` again if you do — that's also how you pick up
changes after a `git pull` or local edit).

### Tray icon

If PyQt6 is installed, `install.sh` also sets up a tray icon that starts at login:

- **Green square, black "X"** — the bridge is running.
- **Grey square, darker "X"** — it isn't.
- **Click it** (or use the single item in its right-click menu — whichever your
  desktop gives you) to toggle it on or off.

It's a thin wrapper, nothing more: it polls `systemctl --user is-active
8bitdo-xinput-bridge` every 2 seconds for its colour and tooltip, and clicking runs
`systemctl --user start` or `stop` on the same service. It doesn't touch the
controller itself, so — unlike the bridge service — it's fine to leave running all the
time; see [`tray/tray.py`](tray/tray.py).

**It also remembers your last choice**, in `~/.config/8bitdo-xinput-bridge/state.ini`,
and resumes it whenever the controller is present but the bridge isn't running —
covering unplug/replug and power-cycling the controller, which otherwise stop the
bridge (it can't run without the controller) without turning it back on when the
controller comes back. The bridge service itself hasn't changed at all and still only
ever does exactly what `start`/`stop` tells it; resuming your last choice is entirely
the tray noticing and re-running `start` on your behalf, so it only happens while the
tray is running. On a fresh install, with no file yet, nothing auto-starts — only a
previous *explicit* "on" is ever resumed, never assumed.

Skipped PyQt6 at install time? `sudo apt install python3-pyqt6` then run
`./install.sh` again to add it.

## Uninstall

```bash
./uninstall.sh
```

Removes the service(s), udev rule, and tray icon (autostart entry and running
process, if any). The controller goes back to presenting its own `2dc8:310a` identity
to every application.

## Verifying it

With the bridge started (`systemctl --user start 8bitdo-xinput-bridge`) and the
controller connected:

```bash
python3 -c "import evdev; [print(d.path, d.name, d.info) for d in map(evdev.InputDevice, evdev.list_devices())]"
sudo evtest                                   # pick "Microsoft X-Box 360 pad" from the list
jstest /dev/input/js1                         # or whichever js number it got
```

Press buttons and move the sticks: `evtest`/`jstest` should show standard Xbox-style
codes (`BTN_SOUTH`/`BTN_EAST`/.../`ABS_X`/`ABS_RX`/...) reacting correctly.

Two things that are *expected*, not bugs:

- **X and Y read as `BTN_NORTH`/`BTN_WEST`.** Those are the same codes as `BTN_X`/
  `BTN_Y` (the kernel defines them as aliases of each other, not separate values) —
  whatever's reading them just chose to display the position name. The 8BitDo prints
  Nintendo-style labels (top = X, left = Y) but sends Xbox-style position codes
  (top = north, left = west) in XInput mode, same as the real controller did before
  the bridge touched anything. If you want it to match the printed labels instead of
  the position, swap `BTN_NORTH`/`BTN_WEST` for each other in the forward loop — see
  [Modifying it](#modifying-it).
- **The real "8BitDo Ultimate 2C Wireless Controller" device is still listed**, but
  sends nothing while the bridge runs — it's grabbed, not hidden. Only the new
  "Microsoft X-Box 360 pad" entry receives input. If a tool or game defaults to
  selecting the 8BitDo-named device, check whether it lets you pick the Xbox pad entry
  instead.

## Project layout

```
daemon/bridge.py                                the daemon — one file, no dependencies
                                                 beyond python-evdev
tray/tray.py                                    optional tray icon (needs PyQt6)
udev/70-8bitdo-xinput-bridge.rules              grants user access only; doesn't auto-start
systemd/8bitdo-xinput-bridge.service            the bridge's user service
systemd/8bitdo-xinput-bridge-tray.service       the tray's user service
desktop/8bitdo-xinput-bridge-tray.desktop       tray autostart entry
install.sh / uninstall.sh                       set up / tear down all of the above
~/.config/8bitdo-xinput-bridge/state.ini        tray's record of your last on/off choice
```

Both `.service` files have `@REPO@` filled in by `install.sh`.

## How it works

1. `find_source()` scans `/dev/input/event*` for a device named `8BitDo Ultimate 2C
   Wireless Controller` with USB vendor `0x2dc8` / product `0x310a`.
2. `source.grab()` takes it over exclusively — the kernel still generates events, but
   nothing else can read them, which is why the real device disappears from
   `evtest`/Steam/etc. while the bridge runs.
3. `build_target()` copies the source's `EV_KEY`, `EV_ABS` and `EV_FF` capabilities —
   including each axis's min/max/fuzz/flat, so `ABS_X`/`ABS_Y` keep their `±32767` range
   and `ABS_Z`/`ABS_RZ` (the triggers) keep `0–255` — onto a new `UInput` device stamped
   with vendor `0x045e` / product `0x028e` / name `Microsoft X-Box 360 pad`.
4. The main loop `select()`s on *both* `source.fd` and `target.fd` (not just the
   source): buttons and axes flow source → target as before, written straight through
   with `target.write_event()` with nothing translated, while rumble flows the other
   way and goes through `ForceFeedbackBridge` instead (see
   [Modifying it](#modifying-it)).
5. A `held` set tracks currently-pressed buttons (updated as events are forwarded) so
   that on any exit — normal, signalled, or the controller disconnecting — every held
   button gets an explicit release event before the virtual device closes, and every
   force-feedback effect still playing gets stopped and erased. Nothing should ever
   appear stuck down, or still buzzing.
6. On a read error (`OSError`, e.g. the controller unplugging, the dongle losing it, or
   the controller dropping into its own wireless idle mode), the daemon releases held
   buttons, closes both devices, and exits. udev starts a new instance automatically the
   next time the controller is seen.

## Modifying it

Everything that identifies devices is in the constants at the top of
[`daemon/bridge.py`](daemon/bridge.py):

```python
SOURCE_NAME = "8BitDo Ultimate 2C Wireless Controller"
SOURCE_VENDOR = 0x2DC8
SOURCE_PRODUCT = 0x310A

TARGET_NAME = "Microsoft X-Box 360 pad"
TARGET_VENDOR = 0x045E
TARGET_PRODUCT = 0x028E
TARGET_VERSION = 0x0114
```

**To target a different controller:** change `SOURCE_*` to match. Find the right
values with:

```bash
lsusb                                 # vendor:product, e.g. 2dc8:310a
python3 -c "import evdev; [print(d.path, d.name, d.info) for d in map(evdev.InputDevice, evdev.list_devices())]"
```

Only do this if the target controller's kernel driver already gives it a standard
gamepad event layout (check with `evtest`'s capability listing: you want to see
`BTN_SOUTH/EAST/NORTH/WEST`, `ABS_X/Y/RX/RY/Z/RZ`, `ABS_HAT0X/Y`). If it doesn't — if
its buttons/axes are scrambled at the kernel level — this bridge's straight passthrough
won't fix that; you'd need actual remapping logic (grab the device, re-emit translated
events instead of a straight copy), which is a different, larger project than this one.

**To present as a different "real" device** (e.g. an Xbox One pad instead of a 360
pad, if some app's detection prefers that), change the `TARGET_*` constants. Common
Xbox IDs: `045e:028e` (360 wired), `045e:028f` (360 wireless receiver),
`045e:02ea`/`045e:02d1` (One pad, wired). Pick whichever one the software you're
targeting is known to special-case.

**To make X/Y match the printed labels instead of position** (see
[Verifying it](#verifying-it)): in the main loop in `main()`, before
`target.write_event(event)`, swap the two codes for `EV_KEY` events:

```python
SWAP = {ecodes.BTN_NORTH: ecodes.BTN_WEST, ecodes.BTN_WEST: ecodes.BTN_NORTH}
...
if event.type == ecodes.EV_KEY and event.code in SWAP:
    event.code = SWAP[event.code]
```

Only do this if you actually want label-matching over position-matching — it'll make
this one controller inconsistent with every other XInput-mode 8BitDo pad and real Xbox
pad, where "press Y" in a game always means the top button.

**Rumble** works differently from everything else described so far, since it flows
game → controller instead of controller → game: see
[`ForceFeedbackBridge`](daemon/bridge.py) and its class docstring if you need to touch
it. The short version: `EV_FF` play/stop commands are just events, readable off
`target.fd` the same way as anything else, but uploading or erasing an *effect* carries
a whole waveform/duration structure that doesn't fit in a plain event, so the kernel
notifies the uinput creator via a control code (`UI_FF_UPLOAD`/`UI_FF_ERASE`) and expects
raw `ioctl()` calls (`UI_BEGIN_FF_UPLOAD`/`UI_END_FF_UPLOAD`, same pair for erase) in
response — not wrapped by python-evdev's `UInput`, so it's done by hand here, reusing
`evdev.ff`'s existing ctypes structures for the effect data itself. The two devices
assign an uploaded effect different IDs, which `ForceFeedbackBridge` tracks in
`virtual_to_real` so a later play/stop gets forwarded with the right one.

**Development loop:** run the daemon directly without installing anything, as a
normal user who's in the `input`/`uinput` groups or has already run `install.sh` once
(so the udev permissions are in place):

```bash
python3 daemon/bridge.py
```

It prints the source and target device paths and keeps running in the foreground until
Ctrl+C. Edit, re-run, repeat — no service restart needed.

## Known gaps

This is a first pass, not a finished, tested tool:

- **Rumble: confirmed in a real game.** Tested in Saints Row IV: several different
  in-game triggers that cause rumble felt identical in spoofed mode and the
  controller's own native mode. One real bug this caught and fixed along the way: the
  first version forwarded the *virtual* device's effect id straight to the real
  device's upload call, which the real driver read as "update effect N", found no such
  effect, and rejected with `EINVAL` - silently reported to the game as a generic
  `EPERM`, since the error handler used to collapse every failure to a hardcoded `-1`
  (which is `-EPERM`) instead of the real errno. Fixed by tracking virtual-id →
  real-id properly (new upload: `-1` / allocate; re-upload of a known id: the existing
  real id) and propagating the actual `-errno` on failure. If rumble doesn't work in
  some other game, `journalctl --user -u 8bitdo-xinput-bridge` while it's running is
  the first thing to check, and the controller needs to be awake (not in its own
  wireless idle mode, where it re-enumerates as USB ID `2dc8:301c`, "8BitDo IDLE") for
  any of this to work at all.
- **Only one controller.** `find_source()` takes the first match; a second Ultimate 2C
  would need per-controller virtual devices and templated udev/systemd units
  (`@`-style), plus a way to tell them apart (the `by-id` symlink includes the
  controller's own serial, e.g. `..._7CCC7505C6`, which `find_source()` currently
  ignores).
- **Bluetooth doesn't work, and nothing here covers it yet.** Confirmed (not just
  suspected): over Bluetooth the controller enumerates under a different USB ID than
  the one it uses wired or over its 2.4GHz dongle, so `find_source()`'s hardcoded
  `SOURCE_VENDOR`/`SOURCE_PRODUCT` simply won't match it, and the bridge won't find it
  at all. Supporting Bluetooth means finding that ID and deciding whether to match on
  multiple IDs or add a separate constant, plus checking whether its HID report layout
  (button/axis codes) actually matches the wired/dongle one before assuming straight
  passthrough still applies.
- **Confirmed in one real Unity game**, for both sticks and the X/A/B buttons it uses.
  The remaining buttons and the Z axes (analog triggers) report correctly in a
  controller-tester app but haven't specifically been checked inside Unity yet.
- **Grabbing doesn't hide the real device from enumeration, only from input.** Any app
  that lists controllers can still see and default to the real 8BitDo entry while it's
  silent. There's no clean fix for this without unbinding the kernel driver, which
  would also cut off the bridge's own ability to read from it — hence "run it on
  demand" rather than always-on (see [What it does](#what-it-does)).
- **No automated tests.** Worth adding something based on simulated evdev devices if
  this grows past a single file.
- **Resuming your last on/off choice needs the tray running.** It's the tray that
  notices the controller came back and re-runs `start`, not anything udev- or
  bridge-side, so without the tray (not installed, PyQt6 missing, or quit) a
  disconnect/reconnect just leaves the bridge off until you start it by hand again.

Issues and PRs welcome — it's a few hundred lines in one file, so reading
[`daemon/bridge.py`](daemon/bridge.py) end to end is the fastest way to understand it
before changing it.

## Licence

GNU General Public License v3 (or any later version) — see [LICENSE](LICENSE).
The grab/uinput/udev/systemd pattern this is built on originated in a private sibling
project of mine (a keyboard remapper for a different abandoned peripheral).

Not affiliated with 8BitDo, Microsoft, or Unity Technologies.
