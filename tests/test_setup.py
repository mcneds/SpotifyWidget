"""Windows setup tests use synthetic credentials and a temporary installation."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch

if sys.platform != "win32":
    raise unittest.SkipTest("Windows Credential Manager requires Windows")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pywintypes
import win32cred
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox

import main

from spotify_credentials import AppCredentials, CredentialStore, SetupError, import_legacy
from spotify_setup import SetupDialog, get_credentials


class SetupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = CredentialStore(self.root)
        self.details = AppCredentials("example", "test-secret")
        self.missing = pywintypes.error(1168, "CredRead", "not found")

    def test_first_run_cancel_and_settings(self):
        with patch.object(SetupDialog, "exec", return_value=QDialog.DialogCode.Rejected) as show, \
             patch.object(self.store, "read", return_value=None) as read, \
             patch.object(self.store, "save") as save:
            self.assertIsNone(get_credentials(self.store))
            read.return_value = self.details
            self.assertEqual(get_credentials(self.store), self.details)
            self.assertIsNone(get_credentials(self.store, manage=True))
            self.assertEqual(show.call_count, 2)
            save.assert_not_called()

    def test_first_launch_opens_widget_after_save(self):
        # Run both Qt event loops with a mock Spotify client and no network.
        spotify = Mock()
        spotify.auth_manager.cache_handler.get_cached_token.return_value = None
        observed = []

        def fill():
            for window in self.app.topLevelWidgets():
                if isinstance(window, SetupDialog) and window.isVisible():
                    window.client_id.setText(self.details.client_id)
                    window.secret.setText(self.details.secret)
                    window.save.click()

        def check_window():
            for window in self.app.topLevelWidgets():
                if isinstance(window, main.SpotifyWidget) and window.isVisible():
                    observed.append(window.spotify)
            self.app.quit()

        with patch.object(main, "BASE_DIR", self.root), \
             patch.object(main, "QApplication", return_value=self.app), \
             patch.object(main, "make_spotify_client", return_value=spotify) as create, \
             patch.object(CredentialStore, "read", return_value=None), \
             patch.object(CredentialStore, "save") as save, \
             patch.object(main.SpotifyWidget, "request_update_song_info"):
            QTimer.singleShot(0, fill)
            QTimer.singleShot(250, check_window)
            self.assertEqual(main.main(), 0)
        save.assert_called_once_with(self.details)
        self.assertEqual(create.call_args_list, [call(self.details), call(self.details, library=True)])
        self.assertEqual(observed, [spotify])

    def test_dialog_requires_both_values_and_verifies_save(self):
        dialog = SetupDialog(self.store)
        dialog.client_id.setText(" example ")
        self.assertFalse(dialog.save.isEnabled())
        dialog.secret.setText(" test-secret ")
        self.store.cache.write_text("old OAuth session")
        with patch.object(win32cred, "CredWrite") as write, \
             patch.object(win32cred, "CredRead", return_value={
                 "UserName": "example", "CredentialBlob": "test-secret".encode("utf-16-le")
             }):
            dialog.save.click()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        self.assertEqual(dialog.details, self.details)
        entry = write.call_args.args[0]
        self.assertEqual(entry["CredentialBlob"], "test-secret")
        self.assertEqual(entry["TargetName"], self.store.target)
        self.assertFalse(self.store.cache.exists())
        self.assertNotIn("test-secret", repr(dialog.details))

    def test_missing_is_different_from_access_denied(self):
        with patch.object(win32cred, "CredRead", side_effect=self.missing):
            self.assertIsNone(self.store.read())
        denied = pywintypes.error(5, "CredRead", "sensitive diagnostic")
        with patch.object(win32cred, "CredRead", side_effect=denied):
            with self.assertRaisesRegex(SetupError, "read.*5") as error:
                self.store.read()
        self.assertNotIn("sensitive", str(error.exception))

    def test_failed_verification_keeps_dialog_open(self):
        dialog = SetupDialog(self.store, self.details)
        self.assertFalse(dialog.secret.text())
        dialog.secret.setText("new-secret")
        with patch.object(win32cred, "CredWrite"), \
             patch.object(self.store, "read", return_value=self.details), \
             patch.object(QMessageBox, "warning") as warning:
            dialog.save.click()
        self.assertIsNone(dialog.details)
        self.assertIn("saved app details", warning.call_args.args[-1])
        self.assertNotIn("new-secret", warning.call_args.args[-1])

    def test_write_error_reports_stage_without_secret(self):
        with patch.object(win32cred, "CredWrite", side_effect=TypeError("test-secret")):
            with self.assertRaisesRegex(SetupError, "save.*TypeError") as error:
                self.store.save(self.details)
        self.assertNotIn("test-secret", str(error.exception))

    def test_cache_error_prevents_replacement(self):
        self.store.cache.mkdir()
        with patch.object(win32cred, "CredWrite") as write:
            with self.assertRaisesRegex(SetupError, "spotify_cache"):
                self.store.save(self.details)
        write.assert_not_called()

    def test_reset_requires_confirmation_and_only_clears_this_install(self):
        self.store.cache.write_text("old session")
        playlists = self.root / ".spotify_playlists.json"
        playlists.write_text("{}")
        index = self.root / ".spotify_track_index.json"
        index.write_text("{}")
        dialog = SetupDialog(self.store, self.details)
        with patch.object(win32cred, "CredDelete", side_effect=self.missing) as delete, \
             patch.object(QMessageBox, "question", side_effect=[
                 QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes
             ]):
            dialog.reset()
            delete.assert_not_called()
            self.assertTrue(self.store.cache.exists())
            dialog.reset()
            delete.assert_called_once_with(self.store.target, win32cred.CRED_TYPE_GENERIC, 0)
        self.assertFalse(self.store.cache.exists())
        self.assertFalse(playlists.exists())
        self.assertFalse(index.exists())
        self.assertFalse(dialog.client_id.text())
        self.assertNotEqual(self.store.target, CredentialStore(self.root / "other").target)

    def test_legacy_import_never_runs_python_or_accepts_placeholders(self):
        path = self.root / "credentials.py"
        path.write_text('CLIENT_ID = "client ID"\nCLIENT_SECRET = "client Secret"\n')
        with self.assertRaises(SetupError):
            import_legacy(path)
        path.write_text('raise RuntimeError()\nCLIENT_ID = "example"\nCLIENT_SECRET = "test-secret"')
        self.assertEqual(import_legacy(path), self.details)

    @unittest.skipUnless(os.environ.get("SPOTIFY_WIDGET_TEST_VAULT") == "1",
                         "Opt in to a temporary Windows Credential Manager entry")
    def test_real_windows_round_trip(self):
        self.assertIsNone(self.store.read())
        self.addCleanup(self.store.reset)
        self.store.save(self.details)
        self.assertEqual(self.store.read(), self.details)
        self.store.reset()
        self.assertIsNone(self.store.read())
