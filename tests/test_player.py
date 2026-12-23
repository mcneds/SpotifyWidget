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

    def test_hover_labels_are_accessible_without_popups(self):
        w = self.widget
        w.apply_track_state({"item": self.track}, None, None)
        for control in (w.song_title_label, w.artist_label, w.like_button,
                        w.collapse_button, w.close_button):
            self.assertTrue(control.accessibleName())
            self.assertEqual(control.toolTip(), "")
        w.artist_label.setText("Long artist name " * 10)
        w.collapse_button.click()
        self.assertEqual(w.artist_label.toolTip(), "")
        self.assertEqual(w.collapse_button.toolTip(), "")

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

    def test_collapse_hides_body_then_shrinks_header(self):
        w = self.widget
        controls = (w.album_art_label, w.artist_label, w.play_button, w.prev_button,
                    w.next_button, w.song_title_label, w.like_button)
        w.collapse_button.click()
        half = w.fold.duration() // 2
        w.fold.setCurrentTime(half // 2)
        self.assertLess(w.height(), main.widget_height)
        self.assertEqual(w.width(), main.widget_width)
        w.fold.setCurrentTime(half)
        self.assertEqual(w.height(), w.grab_area.height())
        self.assertEqual(w.width(), main.widget_width)
        self.assertTrue(all(not control.isVisible() for control in controls))
        w.fold.setCurrentTime(w.fold.duration())
        self.app.processEvents()
        self.assertLess(w.width(), main.widget_width // 2)
        self.assertEqual(w.grab_area.geometry(), w.rect())
        for button in (w.collapse_button, w.grab_visual, w.close_button):
            self.assertTrue(button.isVisible())
            self.assertTrue(w.grab_area.rect().contains(button.geometry()))
        w.collapse_button.click()
        w.fold.setCurrentTime(half)
        self.assertEqual(w.width(), main.widget_width)
        self.assertEqual(w.height(), w.grab_area.height())
        w.fold.setCurrentTime(0)
        self.assertTrue(all(control.isVisible() for control in controls))
        self.assertEqual(w.height(), main.widget_height)

    def test_can_reverse_mid_fold(self):
        w = self.widget
        w.collapse_button.click()
        w.fold.setCurrentTime(240)
        size = w.size()
        w.collapse_button.click()
        self.assertEqual(w.size(), size)
        w.fold.setCurrentTime(0)
        self.assertTrue(w.body.isVisible())
        self.assertEqual(w.grab_area.width(), main.widget_width - 28)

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
        self.assertTrue(w.like_button.isEnabled())
        self.assertEqual(w.like_button.accessibleName(), "Remove from Liked Songs")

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
        self.assertTrue(w.like_button.isEnabled())
        self.assertEqual(w.like_button.accessibleName(), "Remove from Liked Songs")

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

    def test_second_click_removes_and_third_click_saves_again(self):
        w = self.widget
        w.set_track(self.track)
        with patch.object(main.threading, "Thread") as thread:
            for expected in ("saved", "plus", "saved"):
                w.like_button.click()
                self.assertFalse(w.like_button.isEnabled())
                thread.call_args.kwargs["target"]()
                self.assertTrue(w.like_button.isEnabled())
                self.assertEqual(w.like_button.symbol, expected)
        self.library.current_user_saved_tracks_delete.assert_called_once_with(["song"])
        self.assertEqual(self.library.current_user_saved_tracks_add.call_count, 2)

    def test_failed_removal_preserves_check_and_can_retry(self):
        w = self.widget
        w.library_ready = True
        self.playback.current_user_saved_tracks_contains.return_value = [True]
        self.library.current_user_saved_tracks_delete.side_effect = [RuntimeError(), None]
        with patch.object(main.threading, "Thread") as thread, patch.object(main.QToolTip, "showText") as hint:
            w.set_track(self.track)
            thread.call_args.kwargs["target"]()
            w.like_button.click()
            thread.call_args.kwargs["target"]()
            hint.assert_called_once()
            self.assertEqual(w.like_button.symbol, "saved")
            self.assertTrue(w.like_button.isEnabled())
            w.like_button.click()
            thread.call_args.kwargs["target"]()
        self.assertEqual(w.like_button.symbol, "plus")
        self.library.current_user_saved_tracks_add.assert_not_called()

    def test_removal_stays_on_clicked_song_after_skip(self):
        w = self.widget
        w.library_ready = True
        self.playback.current_user_saved_tracks_contains.return_value = [True]
        with patch.object(main.threading, "Thread") as thread:
            w.set_track(self.track)
            thread.call_args.kwargs["target"]()
            w.like_button.click()
            w.set_track(dict(self.track, id="other"))
            thread.call_args.kwargs["target"]()
            thread.call_args.kwargs["target"]()
        self.library.current_user_saved_tracks_delete.assert_called_once_with(["song"])
        self.playback.current_user_saved_tracks_contains.assert_called_with(["other"])
        self.assertEqual(w.like_button.symbol, "saved")
