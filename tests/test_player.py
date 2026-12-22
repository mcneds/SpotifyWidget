"""No network calls or user credentials are needed to exercise the player."""
import os
import sys
import unittest
from unittest.mock import Mock, patch

if sys.platform != "win32":
    raise unittest.SkipTest("The player uses Windows Credential Manager")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import QAbstractAnimation, Qt
from PyQt6.QtWidgets import QApplication
import main


class PlayerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.playback = Mock()
        self.library = Mock()
        with patch.object(main.QTimer, "singleShot"):
            self.widget = main.SpotifyWidget(self.playback, self.library)
        self.widget.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.widget.show()
        self.app.processEvents()
        self.addCleanup(self.widget.close)
        self.track = {"id": "song", "type": "track", "name": "A",
                      "artists": [{"name": "B"}]}

    def test_wrap_and_both_holds_survive_polling(self):
        self.track["name"] = "Long title " * 12
        self.track["artists"][0]["name"] = "Long artist " * 12
        for label in (self.widget.song_title_label, self.widget.artist_label):
            self.widget.apply_track_state({"item": self.track}, None, None)
            loop = label.animation
            self.assertEqual(loop.loopCount(), -1)
            loop.setCurrentTime(900)
            self.assertEqual(label.offset, 0)
            loop.setCurrentTime(5200)
            self.assertGreater(label.offset, 0)
            before = label.offset
            self.widget.apply_track_state({"item": self.track}, None, None)
            self.assertEqual(label.offset, before)
            wrap = round((label.width() + label.GAP) * 1000 / 30)
            for time in (1000, 100):
                loop.setCurrentTime(loop.duration() - wrap - time)
                self.assertAlmostEqual(label.offset, label.length - label.width())
            loop.setCurrentTime(loop.duration() - 200)
            self.assertGreater(label.offset, label.length)
            loop.setCurrentTime(loop.duration() + 200)
            self.assertEqual(label.offset, 0)
            label.setText("Hi")
            self.assertEqual(loop.state(), QAbstractAnimation.State.Stopped)
            self.assertEqual(label.offset, 0)

    def test_system_close_quits_the_tool_window(self):
        self.assertTrue(self.widget.testAttribute(Qt.WidgetAttribute.WA_QuitOnClose))

    def test_collapse_preserves_controls(self):
        w = self.widget
        w.collapse_button.click()
        self.app.processEvents()
        self.assertLess(w.height(), main.widget_height)
        self.assertFalse(w.album_art_label.isVisible())
        self.assertFalse(w.artist_label.isVisible())
        for control in (w.play_button, w.song_title_label, w.like_button, w.grab_area):
            self.assertTrue(control.isVisible())
        self.assertLess(w.play_button.geometry().bottom(), w.height())
        w.collapse_button.click()
        self.assertTrue(w.artist_label.isVisible())
        self.assertEqual(w.height(), main.widget_height)

    def test_save_only_on_explicit_click(self):
        w = self.widget
        w.set_track(self.track)
        self.playback.current_user_saved_tracks_contains.assert_not_called()
        self.library.current_user_saved_tracks_add.assert_not_called()
        with patch.object(main.threading, "Thread") as thread:
            w.like_button.click()
            w.like_button.click()
            thread.assert_called_once()
            thread.call_args.kwargs["target"]()
        self.library.current_user_saved_tracks_add.assert_called_once_with(["song"])
        self.assertEqual(w.like_button.symbol, "saved")
        self.assertFalse(w.like_button.isEnabled())

    def test_track_change_during_save(self):
        w = self.widget
        self.playback.current_user_saved_tracks_contains.return_value = [False]
        w.set_track(self.track)
        with patch.object(main.threading, "Thread") as thread:
            w.like_button.click()
            w.set_track(dict(self.track, id="other"))
            thread.call_args.kwargs["target"]()
            thread.call_args.kwargs["target"]()
        self.library.current_user_saved_tracks_add.assert_called_once_with(["song"])
        self.playback.current_user_saved_tracks_contains.assert_called_once_with(["other"])
        self.assertEqual(w.like_button.symbol, "plus")
        self.assertTrue(w.like_button.isEnabled())

    def test_no_add_for_local_files_episodes_or_missing_tracks(self):
        for track in (None, {}, dict(self.track, is_local=True), dict(self.track, type="episode")):
            self.widget.set_track(track)
            self.assertFalse(self.widget.like_button.isEnabled())

    def test_existing_like_checked_once_per_track(self):
        w = self.widget
        w.library_ready = True
        self.playback.current_user_saved_tracks_contains.return_value = [True]
        with patch.object(main.threading, "Thread") as thread:
            w.set_track(self.track)
            thread.call_args.kwargs["target"]()
            w.set_track(self.track)
            thread.assert_called_once()
        self.assertEqual(w.like_button.symbol, "saved")
        self.assertFalse(w.like_button.isEnabled())

    def test_failure_allows_retry(self):
        w = self.widget
        w.set_track(self.track)
        self.library.current_user_saved_tracks_add.side_effect = RuntimeError()
        with patch.object(main.threading, "Thread") as thread, patch.object(main.QToolTip, "showText") as hint:
            w.like_button.click()
            thread.call_args.kwargs["target"]()
            hint.assert_called_once()
        self.assertTrue(w.like_button.isEnabled())
        self.assertFalse(w.auth_failed)
