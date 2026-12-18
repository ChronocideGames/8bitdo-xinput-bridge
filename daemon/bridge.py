#!/usr/bin/env python3
"""Bridges the 8BitDo Ultimate 2C Wireless Controller's gamepad interface to a
virtual "Microsoft X-Box 360 pad" device, so software that only recognises
that VID:PID (e.g. Unity's SDL input backend on Linux, see
https://issuetracker.unity.com/issues/23504) sees a standard Xbox controller
instead of falling back to a raw, generic joystick with no stable button or
axis mapping.

Every button and axis event is passed through unchanged: the kernel's xpad
driver already gives this controller the same event layout as a real Xbox
360 pad, so no remapping is needed, only a different identity.
"""
import os
import signal
import sys
import time

import evdev
from evdev import ecodes, InputDevice, UInput

SOURCE_NAME = "8BitDo Ultimate 2C Wireless Controller"
SOURCE_VENDOR = 0x2DC8
SOURCE_PRODUCT = 0x310A

TARGET_NAME = "Microsoft X-Box 360 pad"
TARGET_VENDOR = 0x045E
TARGET_PRODUCT = 0x028E
TARGET_VERSION = 0x0114

# Types the virtual device declares support for. EV_SYN is deliberately
# excluded: it's implicit on every input device and the kernel's uinput
# ioctl rejects trying to enable it explicitly (EINVAL).
CAPABILITY_TYPES = (ecodes.EV_KEY, ecodes.EV_ABS)

# Types forwarded from the real device to the virtual one each loop
# iteration. EV_SYN *is* included here, since SYN_REPORT needs to be
# forwarded to mark the end of each batch of events.
FORWARDED_TYPES = CAPABILITY_TYPES + (ecodes.EV_SYN,)


def find_source():
    for path in evdev.list_devices():
        dev = InputDevice(path)
        if (
            dev.name == SOURCE_NAME
            and dev.info.vendor == SOURCE_VENDOR
            and dev.info.product == SOURCE_PRODUCT
        ):
            return dev
    return None


def wait_for_source(timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        dev = find_source()
        if dev is not None:
            return dev
        time.sleep(0.5)
    return None


def build_target(source):
    caps = {t: c for t, c in source.capabilities().items() if t in CAPABILITY_TYPES}
    return UInput(
        events=caps,
        name=TARGET_NAME,
        vendor=TARGET_VENDOR,
        product=TARGET_PRODUCT,
        version=TARGET_VERSION,
        bustype=ecodes.BUS_USB,
    )


def main():
    source = wait_for_source()
    if source is None:
        print(f"8bitdo-xinput-bridge: {SOURCE_NAME} not found", file=sys.stderr)
        sys.exit(1)

    source.grab()
    target = build_target(source)
    print(f"8bitdo-xinput-bridge: {source.path} -> {target.device.path} ({TARGET_NAME})")

    held = set()

    def release_all():
        for code in held:
            target.write(ecodes.EV_KEY, code, 0)
        if held:
            target.syn()
        held.clear()

    def shutdown(*_args):
        release_all()
        target.close()
        os._exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    try:
        for event in source.read_loop():
            if event.type == ecodes.EV_KEY:
                if event.value:
                    held.add(event.code)
                else:
                    held.discard(event.code)
            if event.type in FORWARDED_TYPES:
                target.write_event(event)
    except OSError:
        # The controller disconnected (unplugged, or the wireless dongle
        # lost it). Exit cleanly; the udev rule starts a fresh instance
        # when it reappears.
        pass
    finally:
        release_all()
        try:
            source.close()
        except OSError:
            pass
        target.close()


if __name__ == "__main__":
    main()
