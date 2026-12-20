"""Network settings for this application only."""

from __future__ import annotations

from dataclasses import asdict, replace

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
)

from ia_gui.proxy import Proxy
from ia_gui.widgets.common import make_secondary


def saved_proxy() -> Proxy:
    try:
        return Proxy(**QSettings().value("proxy", {}))
    except TypeError:
        raise ValueError("Check the saved proxy settings.") from None


class ProxyDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Proxy settings")
        self.setMinimumWidth(390)
        layout = QVBoxLayout(self)
        self._form = QFormLayout()
        layout.addLayout(self._form)
        self._type = QComboBox()
        self._type.addItem("System default", "system")
        self._type.addItem("HTTP", "http")
        self._type.addItem("HTTPS", "https")
        self._type.addItem("SOCKS5", "socks5h")
        self._form.addRow("Proxy type:", self._type)
        self._host = QLineEdit()
        self._form.addRow("Server:", self._host)
        self._port = QSpinBox()
        self._port.setRange(1, 65535)
        self._form.addRow("Port:", self._port)
        self._username = QLineEdit()
        self._username.setPlaceholderText("Optional")
        self._form.addRow("Username:", self._username)
        self._password = QLineEdit()
        self._password.setEchoMode(QLineEdit.EchoMode.Password)
        self._password.setPlaceholderText("Optional")
        self._form.addRow("Password:", self._password)
        self._note = make_secondary(QLabel())
        self._note.setWordWrap(True)
        layout.addWidget(self._note)
        self._error = QLabel()
        self._error.setWordWrap(True)
        self._error.hide()
        layout.addWidget(self._error)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        try:
            self._original = saved_proxy()
        except ValueError as exc:
            self._original = Proxy()
            self._show_error(str(exc))
        self._type.setCurrentIndex(self._type.findData(self._original.protocol))
        self._host.setText(self._original.host)
        self._port.setValue(self._original.port or 8080)
        self._username.setText(self._original.username)
        self._type_changed()
        try:
            self._password.setText(self._original.password())
        except ValueError as exc:
            self._show_error(str(exc))

        self._type.currentIndexChanged.connect(self._type_changed)
        self._host.textChanged.connect(self._clear_saved_password)
        self._port.valueChanged.connect(self._clear_saved_password)
        self._username.textChanged.connect(self._clear_saved_password)

    def _type_changed(self) -> None:
        protocol = self._type.currentData()
        manual = protocol != "system"
        if manual and not self._host.text():
            self._port.setValue({"https": 443, "socks5h": 1080}.get(protocol, 8080))
        for field in (self._host, self._port, self._username, self._password):
            self._form.setRowVisible(field, manual)
        self._note.setText(
            "Only ia-gui uses this setting. Proxy passwords are saved in the system keyring."
            if manual
            else "Use the default network settings for this computer."
        )
        self._clear_saved_password()
        self.adjustSize()

    def _clear_saved_password(self) -> None:
        # Never forward a saved password to a different proxy or account.
        if not self._password.isModified():
            self._password.clear()

    def _show_error(self, message: str) -> None:
        self._error.setText(message)
        self._error.show()

    def _save(self) -> None:
        proxy = Proxy()
        if self._type.currentData() != "system":
            password = self._password.text()
            proxy = Proxy(
                protocol=self._type.currentData(),
                host=self._host.text().strip(),
                port=self._port.value(),
                username=self._username.text().strip(),
                has_password=bool(password),
            )
            try:
                proxy.url(password)
                if password and (proxy != self._original or self._password.isModified()):
                    proxy.save_password(password)
                elif (
                    not password
                    and self._password.isModified()
                    and self._original == replace(proxy, has_password=True)
                ):
                    proxy.save_password("")
            except ValueError as exc:
                self._show_error(str(exc))
                return
        settings = QSettings()
        settings.setValue("proxy", asdict(proxy))
        settings.sync()
        if settings.status() != QSettings.Status.NoError:
            self._show_error("Could not save proxy settings.")
            return
        self.accept()
