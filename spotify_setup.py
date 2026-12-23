"""Interactive first launch and credential changes, before playback polling starts."""

from PyQt6.QtWidgets import (
    QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
)

from spotify_credentials import REDIRECT_URI, AppCredentials, SetupError, import_legacy


class SetupDialog(QDialog):
    def __init__(self, store, current=None, error=None):
        super().__init__()
        self.store = store
        self.details = None
        self.setWindowTitle("Connect Spotify Widget")
        form = QFormLayout(self)
        form.setSpacing(12)
        intro = QLabel(
            'Open your app in the <a href="https://developer.spotify.com/dashboard">'
            'Spotify Developer Dashboard</a>.<br>Register the redirect URI below, '
            'then enter the app details.'
        )
        intro.setOpenExternalLinks(True)
        form.addRow(intro)
        uri = QLineEdit(REDIRECT_URI)
        uri.setReadOnly(True)
        form.addRow("Redirect URI", uri)
        self.client_id = QLineEdit(current.client_id if current else "")
        self.secret = QLineEdit()
        self.secret.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Client ID", self.client_id)
        form.addRow("Client secret", self.secret)
        self.legacy = store.cache.parent / "credentials.py"
        if self.legacy.is_file():
            load = QPushButton("Fill from credentials.py")
            load.clicked.connect(self.fill_legacy)
            form.addRow(load)
        form.addRow(QLabel(
            "Windows Credential Manager saves these details for this installation.\n"
            "Saving clears the local Spotify session and opens browser sign-in."
        ))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.reset_button = buttons.addButton("Reset", QDialogButtonBox.ButtonRole.ResetRole)
        self.reset_button.setEnabled(bool(current or error or store.cache.exists()))
        self.reset_button.clicked.connect(self.reset)
        self.save = buttons.addButton("Save and connect", QDialogButtonBox.ButtonRole.AcceptRole)
        self.save.setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.client_id.textChanged.connect(self.validate)
        self.secret.textChanged.connect(self.validate)
        self.validate()
        self.status = QLabel(str(error) if error else "")
        self.status.setWordWrap(True)
        self.status.setVisible(bool(error))
        form.addRow(self.status)
        self.client_id.setFocus()

    def validate(self):
        self.save.setEnabled(bool(self.client_id.text().strip() and self.secret.text().strip()))

    def fill_legacy(self):
        try:
            details = import_legacy(self.legacy)
        except SetupError as exc:
            QMessageBox.warning(self, "Import failed", str(exc))
            return
        self.client_id.setText(details.client_id)
        self.secret.setText(details.secret)

    def accept(self):
        try:
            details = AppCredentials(self.client_id.text().strip(), self.secret.text().strip())
            self.store.save(details)
        except SetupError as exc:
            QMessageBox.warning(self, "Setup failed", str(exc))
            return
        self.details = details
        super().accept()

    def reset(self):
        answer = QMessageBox.question(
            self, "Reset Spotify Widget",
            "Remove this installation's saved app details, Spotify session and playlist order?\n"
            "Any old credentials.py file will remain on disk.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.store.reset()
        except SetupError as exc:
            QMessageBox.warning(self, "Reset failed", str(exc))
            return
        self.client_id.clear()
        self.secret.clear()
        self.reset_button.setEnabled(False)
        self.status.setText("Saved details and local session removed.")
        self.status.show()
        self.client_id.setFocus()


def get_credentials(store, manage=False):
    try:
        current = store.read()
    except SetupError as exc:
        if not manage:
            QMessageBox.critical(None, "Spotify Widget", str(exc))
            return None
        dialog = SetupDialog(store, error=exc)
    else:
        if current and not manage:
            return current
        dialog = SetupDialog(store, current)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        return dialog.details
    return None
