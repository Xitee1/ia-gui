"""License picker mirroring the archive.org web uploader."""

from __future__ import annotations

import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

CC0_URL = "https://creativecommons.org/publicdomain/zero/1.0/"
PDM_URL = "https://creativecommons.org/publicdomain/mark/1.0/"
_CC_RE = re.compile(r"creativecommons\.org/licenses/([a-z-]+)/")


class LicenseSelector(QWidget):
    """Same choices as the web uploader: blank, CC0, Creative Commons with
    remix/share-alike/commercial checkboxes, or Public Domain Mark."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self._blank = QRadioButton("Leave license blank")
        self._cc0 = QRadioButton("CC0 — “No Rights Reserved”")
        self._cc = QRadioButton("Creative Commons")
        self._pd = QRadioButton("Public Domain Mark")
        self._custom = QRadioButton()
        self._custom.hide()
        self._custom_url = ""

        self._group = QButtonGroup(self)
        for radio in (self._blank, self._cc0, self._cc, self._pd, self._custom):
            self._group.addButton(radio)

        self._remix = QCheckBox("Allow remixing")
        self._share_alike = QCheckBox("Require share-alike")
        self._non_commercial = QCheckBox("Prohibit commercial use")

        layout.addWidget(self._blank)
        layout.addWidget(self._cc0)
        layout.addWidget(self._cc)
        for checkbox, indent in (
            (self._remix, 24),
            (self._share_alike, 44),
            (self._non_commercial, 24),
        ):
            host = QWidget()
            row = QHBoxLayout(host)
            row.setContentsMargins(indent, 0, 0, 0)
            row.addWidget(checkbox)
            layout.addWidget(host)
        layout.addWidget(self._pd)
        layout.addWidget(self._custom)

        self._result = QLabel("")
        self._result.setEnabled(False)
        self._result.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self._result)

        self._blank.setChecked(True)
        self._remix.setChecked(True)
        for widget in (
            self._blank, self._cc0, self._cc, self._pd, self._custom,
            self._remix, self._share_alike, self._non_commercial,
        ):
            widget.toggled.connect(self._update_state)
        self._update_state()

    # ---------------- value ----------------

    def license_url(self) -> str:
        if self._cc0.isChecked():
            return CC0_URL
        if self._pd.isChecked():
            return PDM_URL
        if self._custom.isChecked():
            return self._custom_url
        if self._cc.isChecked():
            parts = ["by"]
            if self._non_commercial.isChecked():
                parts.append("nc")
            if not self._remix.isChecked():
                parts.append("nd")
            elif self._share_alike.isChecked():
                parts.append("sa")
            return f"https://creativecommons.org/licenses/{'-'.join(parts)}/4.0/"
        return ""

    def set_license_url(self, url: str) -> None:
        url = (url or "").strip()
        self._custom.hide()
        self._custom_url = ""
        match = _CC_RE.search(url)
        if not url:
            self._blank.setChecked(True)
        elif "publicdomain/zero" in url:
            self._cc0.setChecked(True)
        elif "publicdomain/mark" in url:
            self._pd.setChecked(True)
        elif match:
            parts = match.group(1).split("-")
            self._cc.setChecked(True)
            self._remix.setChecked("nd" not in parts)
            self._share_alike.setChecked("sa" in parts)
            self._non_commercial.setChecked("nc" in parts)
        else:
            self._custom_url = url
            shown = url if len(url) <= 60 else url[:57] + "…"
            self._custom.setText(f"Keep current license ({shown})")
            self._custom.setToolTip(url)
            self._custom.show()
            self._custom.setChecked(True)
        self._update_state()

    # ---------------- internals ----------------

    def _update_state(self) -> None:
        cc = self._cc.isChecked()
        self._remix.setEnabled(cc and self.isEnabled())
        self._non_commercial.setEnabled(cc and self.isEnabled())
        self._share_alike.setEnabled(cc and self._remix.isChecked() and self.isEnabled())
        if cc and not self._remix.isChecked():
            self._share_alike.setChecked(False)

        url = self.license_url()
        if self._cc.isChecked():
            match = _CC_RE.search(url)
            code = match.group(1).upper() if match else "BY"
            self._result.setText(f"CC {code} 4.0 — {url}")
        elif url:
            self._result.setText(url)
        else:
            self._result.setText("No license will be set.")

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type().name == "EnabledChange":
            self._update_state()
