"""Sleep inhibition while an upload runs (Qt shell, not core: needs QtDBus).

Suspend mid-upload drops the HTTPS connection and leaves the item half
uploaded, so an active upload holds a sleep inhibitor. Primary mechanism is
systemd-logind's block:sleep lock — it stops both idle auto-suspend and
manual suspend on every systemd desktop, and it is a file descriptor, so a
crash or plain process exit releases it automatically. Non-systemd setups
fall back to org.freedesktop.PowerManagement (its cookie dies with our bus
connection, so exit cleans that up too). Only sleep is blocked — the screen
may still lock and turn off. Without any D-Bus (CI, containers) every call
is a silent no-op; keeping the machine awake is best-effort, never an error.
"""

from __future__ import annotations

import os

try:
    from PySide6.QtDBus import QDBusConnection, QDBusInterface, QDBusMessage
except ImportError:  # non-Linux wheels ship no QtDBus
    QDBusConnection = QDBusInterface = QDBusMessage = None


class SleepInhibitor:
    def __init__(self) -> None:
        self._fd: int | None = None  # logind lock, held while the fd is open
        self._cookie: int | None = None  # PowerManagement fallback

    @property
    def active(self) -> bool:
        return self._fd is not None or self._cookie is not None

    def acquire(self, reason: str) -> None:
        if self.active or QDBusConnection is None:
            return
        self._fd = self._logind_inhibit(reason)
        if self._fd is None:
            self._cookie = self._pm_inhibit(reason)

    def release(self) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None
        if self._cookie is not None:
            cookie, self._cookie = self._cookie, None
            self._pm_iface().call("UnInhibit", cookie)

    @staticmethod
    def _logind_inhibit(reason: str) -> int | None:
        bus = QDBusConnection.systemBus()
        if not bus.isConnected():
            return None
        iface = QDBusInterface(
            "org.freedesktop.login1",
            "/org/freedesktop/login1",
            "org.freedesktop.login1.Manager",
            bus,
        )
        reply = iface.call("Inhibit", "sleep", "ia-gui", reason, "block")
        if reply.type() != QDBusMessage.MessageType.ReplyMessage or not reply.arguments():
            return None
        qfd = reply.arguments()[0]
        fd = qfd.fileDescriptor() if hasattr(qfd, "fileDescriptor") else -1
        return os.dup(fd) if fd >= 0 else None  # the reply owns fd; our dup outlives it

    @staticmethod
    def _pm_iface() -> QDBusInterface:
        return QDBusInterface(
            "org.freedesktop.PowerManagement",
            "/org/freedesktop/PowerManagement/Inhibit",
            "org.freedesktop.PowerManagement.Inhibit",
            QDBusConnection.sessionBus(),
        )

    @classmethod
    def _pm_inhibit(cls, reason: str) -> int | None:
        if not QDBusConnection.sessionBus().isConnected():
            return None
        reply = cls._pm_iface().call("Inhibit", "ia-gui", reason)
        if reply.type() != QDBusMessage.MessageType.ReplyMessage or not reply.arguments():
            return None
        cookie = reply.arguments()[0]
        return cookie if isinstance(cookie, int) else None
