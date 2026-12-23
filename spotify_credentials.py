"""Spotify app details for one installation under the signed-in Windows user."""

import ast
from dataclasses import dataclass, field
from pathlib import Path

import pywintypes
import win32cred

from playlists import CACHE_FILE
from playlist_index import INDEX_FILE

REDIRECT_URI = "http://127.0.0.1:25566/callback"
ERROR_NOT_FOUND = 1168


class SetupError(Exception):
    """Safe to display. Never include credential values or raw exception text."""


@dataclass(frozen=True)
class AppCredentials:
    client_id: str
    secret: str = field(repr=False)

    def __post_init__(self):
        for value in (self.client_id, self.secret):
            if not value or any(c.isspace() for c in value) or "\0" in value:
                raise SetupError("Enter both app details without spaces or placeholders.")


def import_legacy(path: Path) -> AppCredentials:
    """Read simple assignments from the old template without executing Python."""
    values = {}
    try:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    except (OSError, SyntaxError, ValueError):
        raise SetupError("Cannot read credentials.py. Enter the app details manually.") from None
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for target in node.targets:
                if isinstance(target, ast.Name) and isinstance(node.value.value, str):
                    values[target.id] = node.value.value.strip()
    if values.get("REDIRECT_URI", REDIRECT_URI) != REDIRECT_URI:
        raise SetupError("Register the displayed redirect URI, then enter both fields manually.")
    return AppCredentials(values.get("CLIENT_ID", ""), values.get("CLIENT_SECRET", ""))


def _windows_error(action, exc):
    code = getattr(exc, "winerror", None) or type(exc).__name__
    return SetupError(
        f"Could not {action} the Spotify entry in Windows Credential Manager ({code}). "
        "Check access to Windows Credentials and try again."
    )


class CredentialStore:
    def __init__(self, directory: Path):
        directory = directory.resolve()
        # Preserve the target convention used by the original local setup helper.
        self.target = "SpotifyWidget:" + directory.as_posix().replace(":/", ":", 1)
        self.cache = directory / ".spotify_cache"

    def read(self) -> AppCredentials | None:
        try:
            item = win32cred.CredRead(self.target, win32cred.CRED_TYPE_GENERIC, 0)
        except pywintypes.error as exc:
            if exc.winerror == ERROR_NOT_FOUND:
                return None
            raise _windows_error("read", exc) from None
        try:
            blob = item["CredentialBlob"]
            secret = blob if isinstance(blob, str) else blob.decode("utf-16-le")
            return AppCredentials(item["UserName"], secret)
        except (AttributeError, KeyError, UnicodeError, TypeError, SetupError):
            raise SetupError("Unreadable Spotify entry. Use Manage Spotify.bat to reset it.") from None

    def _clear_session(self):
        try:
            self.cache.unlink(missing_ok=True)
        except OSError:
            raise SetupError(
                "Cannot clear .spotify_cache. Close the widget and check folder permissions."
            ) from None

    def save(self, details: AppCredentials):
        # Never allow a token from a different Spotify app to survive a change.
        self._clear_session()
        try:
            win32cred.CredWrite({
                "Type": win32cred.CRED_TYPE_GENERIC,
                "TargetName": self.target,
                "UserName": details.client_id,
                # CredWrite takes Unicode text even though CredRead returns bytes.
                "CredentialBlob": details.secret,
                "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
            }, 0)
        except (pywintypes.error, TypeError, ValueError, OverflowError) as exc:
            raise _windows_error("save", exc) from None
        if self.read() != details:
            raise SetupError("Windows did not return the saved app details. Please retry.")

    def reset(self):
        self._clear_session()
        try:
            for filename in (CACHE_FILE, INDEX_FILE):
                self.cache.with_name(filename).unlink(missing_ok=True)
                self.cache.with_name(filename).with_suffix(".tmp").unlink(missing_ok=True)
        except OSError:
            raise SetupError("Cannot clear playlist data. Check folder permissions.") from None
        try:
            win32cred.CredDelete(self.target, win32cred.CRED_TYPE_GENERIC, 0)
        except pywintypes.error as exc:
            if exc.winerror != ERROR_NOT_FOUND:
                raise _windows_error("remove", exc) from None
