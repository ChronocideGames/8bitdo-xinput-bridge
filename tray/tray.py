#!/usr/bin/env python3
"""8BitDo Xinput Bridge tray icon.

Shows whether the bridge service is running (green square, black "X") or
not (greyed out), and toggles it: left-click, or the single item in its
right-click menu, run `systemctl --user start/stop 8bitdo-xinput-bridge`.

This talks to the bridge purely through systemctl, polled every 2 seconds -
no IPC of its own, since there's nothing to ask it beyond "are you running".

Needs PyQt6 (on Mint/Ubuntu: sudo apt install python3-pyqt6).
"""

import fcntl
import os
import subprocess
import sys
import time

try:
    from PyQt6.QtCore import QRectF, Qt, QTimer
    from PyQt6.QtGui import QColor, QCursor, QFont, QIcon, QPainter, QPixmap
    from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon
except ImportError:
    sys.exit("PyQt6 is missing. Install it with: sudo apt install python3-pyqt6")

SERVICE = "8bitdo-xinput-bridge"
POLL_MS = 2000
TRAY_WAIT_SECONDS = 30

ACTIVE_FILL = QColor("#3fb950")    # green
INACTIVE_FILL = QColor("#6e7681")  # grey
ACTIVE_X = QColor("black")
INACTIVE_X = QColor("#30363d")     # dark grey: still legible, reads as "off"


def make_icon(active):
    """A rounded square with a black "X", green when active or grey (with a
    darker X) when not, drawn at a few sizes."""
    icon = QIcon()
    for size in (16, 22, 24, 32, 48, 64):
        pix = QPixmap(size, size)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(ACTIVE_FILL if active else INACTIVE_FILL)
        p.setPen(Qt.PenStyle.NoPen)
        r = size * 0.18
        p.drawRoundedRect(QRectF(0, 0, size, size), r, r)
        font = QFont()
        font.setBold(True)
        font.setPixelSize(int(size * 0.72))
        p.setFont(font)
        p.setPen(ACTIVE_X if active else INACTIVE_X)
        p.drawText(QRectF(0, -size * 0.04, size, size),
                   Qt.AlignmentFlag.AlignCenter, "X")
        p.end()
        icon.addPixmap(pix)
    return icon


def runtime_dir():
    return os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"


def service_state():
    """The service's systemctl state string ("active", "inactive", "failed",
    "activating", ...), or "unknown" if systemctl itself couldn't be run."""
    try:
        result = subprocess.run(
            ["systemctl", "--user", "is-active", SERVICE],
            capture_output=True, text=True, timeout=2,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    return result.stdout.strip() or "unknown"


def set_service_active(active):
    try:
        subprocess.run(
            ["systemctl", "--user", "start" if active else "stop", SERVICE],
            capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


class Tray:
    def __init__(self, app):
        self.app = app
        self.icons = {True: make_icon(True), False: make_icon(False)}
        self.active = False

        self.tray = QSystemTrayIcon(self.icons[False])
        self.menu = QMenu()
        # Created via the menu itself, not held only in a bare variable: a
        # QAction with no Qt parent is deleted as soon as Python drops its
        # last reference, and silently disappears from the menu.
        self.toggle_action = self.menu.addAction("Start bridge")
        self.toggle_action.triggered.connect(self.toggle)
        self.menu.addSeparator()
        self.quit_action = self.menu.addAction("Quit tray icon")
        self.quit_action.triggered.connect(app.quit)

        # Deliberately not self.tray.setContextMenu(self.menu): that makes Qt
        # export the menu over D-Bus (DBusMenu/"/MenuBar") alongside the tray
        # item itself, and if that export fails the whole tray icon gets torn
        # down with it, not just the menu - observed in testing as the icon
        # registering and immediately unregistering a few hundred ms later.
        # Popping the menu ourselves avoids depending on that working.
        self.tray.activated.connect(self.clicked)
        self.tray.show()

        self.timer = QTimer()
        self.timer.timeout.connect(self.poll)
        self.timer.start(POLL_MS)
        # Not an immediate self.poll(): show() registers the tray item over
        # D-Bus asynchronously, and calling setIcon()/setToolTip() again
        # (poll() does, the very first time it runs) before that finishes
        # was observed to race it - Qt would register the item and then
        # immediately unregister it, with no error. A single-shot timer, even
        # at 0ms, defers poll() to the next event loop iteration, after the
        # registration has gone out.
        QTimer.singleShot(0, self.poll)

    def poll(self):
        state = service_state()
        active = state == "active"
        if active == self.active and state != "unknown":
            return
        self.active = active
        self.tray.setIcon(self.icons[active])
        self.tray.setToolTip(f"8BitDo Xinput Bridge: {state}")
        self.toggle_action.setText("Stop bridge" if active else "Start bridge")

    def toggle(self):
        set_service_active(not self.active)
        self.poll()

    def clicked(self, reason):
        # Left-click toggles directly. Right-click pops up the same menu we
        # would have handed to setContextMenu() (see __init__ for why that's
        # not used): its one real item reaches the same toggle().
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle()
        elif reason == QSystemTrayIcon.ActivationReason.Context:
            self.menu.popup(QCursor.pos())


def single_instance_lock():
    """Return an open lock file, or None if another tray already holds it."""
    f = open(os.path.join(runtime_dir(), "8bitdo-xinput-bridge-tray.lock"), "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        return None
    return f


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("8BitDo Xinput Bridge")
    app.setQuitOnLastWindowClosed(False)

    lock = single_instance_lock()  # noqa: F841 (held for the process lifetime)
    if lock is None:
        print("The 8BitDo Xinput Bridge tray icon is already running.")
        return 0

    # At login the tray may start before the desktop's panel is ready.
    for _ in range(TRAY_WAIT_SECONDS):
        if QSystemTrayIcon.isSystemTrayAvailable():
            break
        app.processEvents()
        time.sleep(1)
    else:
        print("No system tray available on this desktop.", file=sys.stderr)
        return 1

    tray = Tray(app)  # noqa: F841 (held for the process lifetime)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
