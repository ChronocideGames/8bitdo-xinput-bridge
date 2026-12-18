# 8BitDo Xinput Bridge

Makes the **8BitDo Ultimate 2C Wireless Controller** (USB ID `2dc8:310a`) identify
itself as a standard **Microsoft X-Box 360 pad** (`045e:028e`) on Linux, so apps that
only recognise that identity see a normal gamepad instead of falling back to a raw,
unmapped joystick.

> **Status: early.** The daemon runs and passes through buttons/axes correctly against
> `evtest`/`jstest`, but hasn't yet been confirmed to fix a real previously-broken Unity
> game, and force feedback (rumble) isn't forwarded. See [Known gaps](#known-gaps).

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

**Heads up:** while the bridge is running, *every* application — including Steam and
its own controller handling — sees the virtual Xbox pad instead of the real 8BitDo
device. That's probably a net improvement (Steam tends to handle real Xbox pads very
well), but since Steam games were already working via Proton version switches, it's
worth re-testing those once the bridge is running, in case it changes that behaviour.

## Requirements

- Linux with udev and systemd. Python 3 with **python-evdev**
  (`sudo apt install python3-evdev`).
- The controller connected over USB (wired, or its 2.4GHz dongle). Not tested over
  Bluetooth, which may expose a different HID report layout than the one this was
  built from.

## Install

```bash
git clone https://github.com/ChronocideGames/8bitdo-xinput-bridge.git
cd 8bitdo-xinput-bridge
./install.sh
```

Run it as your normal user; it asks for your password for the system-wide parts (udev
rule, uinput module). Then unplug the controller and reconnect it.

```bash
systemctl --user status 8bitdo-xinput-bridge
journalctl --user -u 8bitdo-xinput-bridge -f
```

The service runs the daemon straight from the cloned folder, so don't move it after
installing (or run `./install.sh` again if you do — that's also how you pick up
changes after a `git pull` or local edit).

## Uninstall

```bash
./uninstall.sh
```

Removes the service and udev rule. The controller goes back to presenting its own
`2dc8:310a` identity to every application.

## Verifying it

With the service running and the controller connected:

```bash
ls -l /dev/input/by-id/ | grep -i xbox       # the new virtual device
sudo evtest                                   # pick "Microsoft X-Box 360 pad" from the list
jstest /dev/input/js1                         # or whichever js number it got
```

Press buttons and move the sticks: `evtest`/`jstest` should show standard Xbox-style
codes (`BTN_SOUTH`/`BTN_EAST`/.../`ABS_X`/`ABS_RX`/...) reacting correctly, and the
*real* 8BitDo device should no longer show up as a separate joystick (it's grabbed).

## Project layout

```
daemon/bridge.py                           the entire daemon — one file, no dependencies
                                            beyond python-evdev
udev/70-8bitdo-xinput-bridge.rules         user access + auto-start on plug-in
systemd/8bitdo-xinput-bridge.service       the user service; install.sh fills in @REPO@
install.sh / uninstall.sh                  set up / tear down the above
```

## How it works

1. `find_source()` scans `/dev/input/event*` for a device named `8BitDo Ultimate 2C
   Wireless Controller` with USB vendor `0x2dc8` / product `0x310a`.
2. `source.grab()` takes it over exclusively — the kernel still generates events, but
   nothing else can read them, which is why the real device disappears from
   `evtest`/Steam/etc. while the bridge runs.
3. `build_target()` copies the source's `EV_KEY` and `EV_ABS` capabilities — including
   each axis's min/max/fuzz/flat, so `ABS_X`/`ABS_Y` keep their `±32767` range and
   `ABS_Z`/`ABS_RZ` (the triggers) keep `0–255` — onto a new `UInput` device stamped
   with vendor `0x045e` / product `0x028e` / name `Microsoft X-Box 360 pad`.
4. The main loop calls `source.read_loop()` and writes every `EV_KEY`/`EV_ABS`/`EV_SYN`
   event straight to the target with `target.write_event()`. Nothing is translated;
   codes and values pass through as-is.
5. A `held` set tracks currently-pressed buttons (updated as events are forwarded) so
   that on any exit — normal, signalled, or the controller disconnecting — every held
   button gets an explicit release event before the virtual device closes. Nothing
   should ever appear stuck down.
6. On a read error (`OSError`, e.g. the controller unplugging or the dongle losing it),
   the daemon releases held buttons, closes both devices, and exits. udev starts a new
   instance automatically the next time the controller is seen.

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
won't fix that; you'd need actual remapping logic, which is a different (and larger)
project. fang-remapper's `daemon/fangd.py` is a reference for what that looks like for
keyboards; translating that pattern to `EV_ABS` as well as `EV_KEY` is the gap.

**To present as a different "real" device** (e.g. an Xbox One pad instead of a 360
pad, if some app's detection prefers that), change the `TARGET_*` constants. Common
Xbox IDs: `045e:028e` (360 wired), `045e:028f` (360 wireless receiver),
`045e:02ea`/`045e:02d1` (One pad, wired). Pick whichever one the software you're
targeting is known to special-case.

**To add more forwarded types** (e.g. `EV_FF` for rumble): extend `FORWARDED_TYPES`,
make sure `build_target()`'s capability filter still includes it, and add the actual
forwarding logic — see [Known gaps](#known-gaps) for why that's not just adding
`ecodes.EV_FF` to the tuple.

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

- **Rumble isn't forwarded.** The controller and a real Xbox pad both support
  `FF_RUMBLE`, but forwarding force-feedback uploads through uinput needs
  `UI_BEGIN_FF_UPLOAD`/`UI_END_FF_UPLOAD` handling that python-evdev doesn't wrap
  directly (likely a `ctypes` ioctl). Left out for now rather than declaring support
  the bridge doesn't actually deliver.
- **Only one controller.** `find_source()` takes the first match; a second Ultimate 2C
  would need per-controller virtual devices and templated udev/systemd units
  (`@`-style), plus a way to tell them apart (the `by-id` symlink includes the
  controller's own serial, e.g. `..._7CCC7505C6`, which `find_source()` currently
  ignores).
- **Bluetooth is untested.** The capability probe this was built from was taken with
  the controller on its USB dongle; Bluetooth HID mode may expose different codes.
- **Not yet confirmed against the actual Unity bug.** This fixes the identity mismatch
  the bug report describes, but hasn't been run against a real previously-broken Unity
  game yet to confirm the fix lands.
- **No automated tests.** Worth adding something in the style of fang-remapper's
  `tests/` (simulated evdev devices) if this grows past a single file.

Issues and PRs welcome — the whole thing is ~100 lines in one file, so reading
[`daemon/bridge.py`](daemon/bridge.py) end to end is the fastest way to understand it
before changing it.

## Licence

GNU General Public License v3 (or any later version) — see [LICENSE](LICENSE).
Matches [fang-remapper](https://github.com/ChronocideGames/fang-remapper), its sibling
project and the source of this one's grab/uinput/udev/systemd pattern.

Not affiliated with 8BitDo, Microsoft, or Unity Technologies.
