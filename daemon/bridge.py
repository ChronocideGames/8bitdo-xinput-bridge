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

Rumble is relayed too, but it's wired up the opposite way round. Buttons and
axes flow controller -> game, which is what UInput.write_event() is for.
Rumble flows game -> controller: a game uploads an effect and plays/stops it
on the *virtual* pad, and the kernel expects whoever created that uinput
device (this process) to act as its "driver" and relay the effect to real
hardware. python-evdev's UInput doesn't wrap that half - see
ForceFeedbackBridge below, which does it with the same raw ioctls any uinput
force-feedback driver uses, reusing evdev.ff's existing ctypes structures for
the effect data itself.
"""
import ctypes
import fcntl
import os
import select
import signal
import sys
import time

import evdev
from evdev import ecodes, ff, InputDevice, UInput

SOURCE_NAME = "8BitDo Ultimate 2C Wireless Controller"
SOURCE_VENDOR = 0x2DC8
SOURCE_PRODUCT = 0x310A

TARGET_NAME = "Microsoft X-Box 360 pad"
TARGET_VENDOR = 0x045E
TARGET_PRODUCT = 0x028E
TARGET_VERSION = 0x0114

# Types the virtual device declares support for. EV_SYN is deliberately
# excluded: it's implicit on every input device and the kernel's uinput
# ioctl rejects trying to enable it explicitly (EINVAL). EV_FF *is* a normal
# enable()-able type (like EV_KEY/EV_ABS); it's only the upload/erase
# handshake that needs special handling, not the capability declaration.
CAPABILITY_TYPES = (ecodes.EV_KEY, ecodes.EV_ABS, ecodes.EV_FF)

# Types forwarded from the real device to the virtual one each loop
# iteration. EV_SYN *is* included here, since SYN_REPORT needs to be
# forwarded to mark the end of each batch of events.
FORWARDED_TYPES = (ecodes.EV_KEY, ecodes.EV_ABS, ecodes.EV_SYN)


# -- Force feedback: uinput's upload/erase handshake -------------------------
#
# Not exposed by python-evdev, so built here from the same ioctl numbers any
# uinput force-feedback driver uses (see linux/uinput.h). The notification
# that an upload/erase is waiting arrives as a normal input_event with
# type=EV_UINPUT, which isn't one of evdev's own event types since it only
# exists on the *creation* side of a uinput device.

EV_UINPUT = 0x0101
UI_FF_UPLOAD = 1
UI_FF_ERASE = 2

_IOC_WRITE = 1
_IOC_READ = 2
_UINPUT_IOCTL_BASE = ord("U")


def _ioc(direction, number, size):
    return (direction << 30) | (_UINPUT_IOCTL_BASE << 8) | number | (size << 16)


UI_BEGIN_FF_UPLOAD = _ioc(_IOC_READ | _IOC_WRITE, 200, ctypes.sizeof(ff.UInputUpload))
UI_END_FF_UPLOAD = _ioc(_IOC_WRITE, 201, ctypes.sizeof(ff.UInputUpload))
UI_BEGIN_FF_ERASE = _ioc(_IOC_READ | _IOC_WRITE, 202, ctypes.sizeof(ff.UInputErase))
UI_END_FF_ERASE = _ioc(_IOC_WRITE, 203, ctypes.sizeof(ff.UInputErase))


def _ioctl_struct(fd, request, struct):
    """ioctl() that reads the kernel's reply back into `struct` in place."""
    buf = (ctypes.c_char * ctypes.sizeof(struct)).from_buffer(struct)
    fcntl.ioctl(fd, request, buf)


class ForceFeedbackBridge:
    """Relays rumble uploads, erases and play/stop commands from the
    virtual pad to the real controller.

    The two devices assign effects their own, unrelated IDs (the game only
    ever knows the virtual one), so this also tracks which real effect
    stands in for each virtual one.
    """

    def __init__(self, source, target_fd):
        self.source = source
        self.target_fd = target_fd
        self.virtual_to_real = {}

    def handle(self, event):
        if event.type == EV_UINPUT and event.code == UI_FF_UPLOAD:
            self._upload(event.value)
        elif event.type == EV_UINPUT and event.code == UI_FF_ERASE:
            self._erase(event.value)
        elif event.type == ecodes.EV_FF:
            self._play(event.code, event.value)

    def _upload(self, request_id):
        upload = ff.UInputUpload()
        upload.request_id = request_id
        _ioctl_struct(self.target_fd, UI_BEGIN_FF_UPLOAD, upload)
        virtual_id = upload.effect.id
        # effect.id here is the *virtual* device's id, meaningless to the real
        # device. Replace it with whichever real id this virtual effect was
        # already assigned (an update), or -1 for "allocate a new one" (first
        # upload) - otherwise the real driver sees "update effect N", finds no
        # such effect, and rejects the whole upload with EINVAL.
        upload.effect.id = self.virtual_to_real.get(virtual_id, -1)
        try:
            real_id = self.source.upload_effect(upload.effect)
            self.virtual_to_real[virtual_id] = real_id
            upload.retval = 0
        except OSError as e:
            upload.retval = -(e.errno or 1)
        _ioctl_struct(self.target_fd, UI_END_FF_UPLOAD, upload)

    def _erase(self, request_id):
        erase = ff.UInputErase()
        erase.request_id = request_id
        _ioctl_struct(self.target_fd, UI_BEGIN_FF_ERASE, erase)
        real_id = self.virtual_to_real.pop(erase.effect_id, None)
        if real_id is not None:
            try:
                self.source.erase_effect(real_id)
            except OSError:
                pass
        erase.retval = 0
        _ioctl_struct(self.target_fd, UI_END_FF_ERASE, erase)

    def _play(self, virtual_id, value):
        real_id = self.virtual_to_real.get(virtual_id)
        if real_id is not None:
            try:
                self.source.write(ecodes.EV_FF, real_id, value)
            except OSError:
                pass

    def release_all(self):
        """Stop and drop every effect still playing, e.g. on shutdown."""
        for real_id in self.virtual_to_real.values():
            try:
                self.source.write(ecodes.EV_FF, real_id, 0)
                self.source.erase_effect(real_id)
            except OSError:
                pass
        self.virtual_to_real.clear()


def find_source():
    """The caller owns the returned device (close it when done); every other
    one opened along the way is closed here, since this is also polled
    repeatedly by the tray to check whether the controller is present."""
    for path in evdev.list_devices():
        dev = InputDevice(path)
        if (
            dev.name == SOURCE_NAME
            and dev.info.vendor == SOURCE_VENDOR
            and dev.info.product == SOURCE_PRODUCT
        ):
            return dev
        dev.close()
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
    ff_bridge = ForceFeedbackBridge(source, target.fd)
    print(f"8bitdo-xinput-bridge: {source.path} -> {target.device.path} ({TARGET_NAME})")

    held = set()

    def release_all():
        for code in held:
            target.write(ecodes.EV_KEY, code, 0)
        if held:
            target.syn()
        held.clear()
        ff_bridge.release_all()

    def shutdown(*_args):
        release_all()
        target.close()
        os._exit(0)

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    try:
        while True:
            readable, _, _ = select.select([source.fd, target.fd], [], [])
            if source.fd in readable:
                for event in source.read():
                    if event.type == ecodes.EV_KEY:
                        if event.value:
                            held.add(event.code)
                        else:
                            held.discard(event.code)
                    if event.type in FORWARDED_TYPES:
                        target.write_event(event)
            if target.fd in readable:
                for event in target.read():
                    ff_bridge.handle(event)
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
