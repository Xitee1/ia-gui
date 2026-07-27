"""Account sign-in dialog (wraps `ia configure`)."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
)

from ia_gui import ia_client
from ia_gui.workers import FnWorker


class AccountDialog(QDialog):
    """Sign in to archive.org. Credentials go straight to the internetarchive
    library, which stores only the derived S3 keys and cookies in its ia.ini."""

    def __init__(self, current_email: str | None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("archive.org account")
        self.setMinimumWidth(380)
        self._worker: FnWorker | None = None

        layout = QVBoxLayout(self)
        status = (
            f"Currently signed in as {current_email}."
            if current_email
            else "Not signed in. Drafts and templates work offline; uploading needs an account."
        )
        status_label = QLabel(status)
        status_label.setWordWrap(True)
        layout.addWidget(status_label)

        form = QFormLayout()
        self._email = QLineEdit()
        self._email.setPlaceholderText("you@example.org")
        form.addRow("E-mail:", self._email)
        self._password = QLineEdit()
        self._password.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Password:", self._password)
        layout.addLayout(form)

        note = QLabel(
            "Your password is only used once to obtain API keys and is not stored. "
            "Keys are written to the internetarchive library's own config file (ia.ini)."
        )
        note.setWordWrap(True)
        note.setEnabled(False)
        layout.addWidget(note)

        self._status = QLabel("")
        self._status.setWordWrap(True)
        layout.addWidget(self._status)

        self._buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self._buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Sign in")
        self._buttons.accepted.connect(self._sign_in)
        self._buttons.rejected.connect(self.reject)
        layout.addWidget(self._buttons)

    def _sign_in(self) -> None:
        email = self._email.text().strip()
        password = self._password.text()
        if not email or not password:
            self._status.setText("Enter your archive.org e-mail and password.")
            return
        self._buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        self._status.setText("Signing in…")
        self._worker = FnWorker(lambda: ia_client.configure(email, password), parent=self)
        self._worker.result.connect(self._signed_in)
        self._worker.error.connect(self._sign_in_failed)
        self._worker.start()

    def _signed_in(self, config_path: object) -> None:
        self._status.setText(f"Signed in. Config written to {config_path}.")
        self.accept()

    def _sign_in_failed(self, message: str) -> None:
        self._buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(True)
        self._status.setText(f"Sign-in failed: {message}")
