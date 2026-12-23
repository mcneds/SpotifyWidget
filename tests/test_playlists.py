"""Picker tests use temporary metadata and simulated Spotify calls."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QWidget

from player_controls import SaveButton
from playlist_picker import PlaylistPicker
from playlists import Playlist, PlaylistCache, add_once, fetch_playlists


def sample(ids):
    return [Playlist(key, "Playlist " + key, 23) for key in ids]


class PlaylistTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "playlists.json"
        self.cache = PlaylistCache(self.path)

    def test_refresh_keeps_custom_order_updates_names_and_drops_removed_lists(self):
        self.cache.merge("owner", sample("abcd"))
        self.cache.pin(2)
        self.cache.move(3, 1)
        self.cache.persist()
        loaded = PlaylistCache(self.path)
        self.assertEqual([r.id for r in loaded.rows], list("cdab"))
        fresh = sample("eacdf")
        fresh[2].name = "New name"
        loaded.merge("owner", fresh)
        self.assertEqual([r.id for r in loaded.rows], list("cdaef"))
        self.assertEqual(loaded.rows[0].name, "New name")
        self.assertTrue(loaded.rows[0].pinned)

    def test_pins_and_drag_are_separate_groups(self):
        self.cache.merge("owner", sample("abcd"))
        self.cache.pin(0)
        self.cache.pin(2)
        self.cache.move(1, 0)
        self.cache.move(3, 0)
        self.assertEqual([r.id for r in self.cache.rows], list("cadb"))
        self.cache.pin(0)
        self.assertEqual([r.pinned for r in self.cache.rows], [True, False, False, False])
        self.cache.merge("other", sample("ca"))
        self.assertFalse(any(r.pinned for r in self.cache.rows))

    def test_damaged_cache_recovers(self):
        self.path.write_text("{")
        self.assertFalse(PlaylistCache(self.path).rows)

    def test_fetch_filters_followed_playlists_and_pages(self):
        client = Mock()
        client.current_user.return_value = {"id": "me"}
        client.current_user_playlists.side_effect = [
            {"items": [{"id": "a", "owner": {"id": "me"}, "items": {"total": 5}},
                       {"id": "b", "owner": {"id": "other"}}], "next": "page"},
            {"items": [None, {"id": "c", "collaborative": True}], "next": None},
        ]
        owner, rows = fetch_playlists(client)
        self.assertEqual(owner, "me")
        self.assertEqual([r.id for r in rows], ["a", "c"])
        self.assertEqual(rows[0].count, 5)
        client.current_user_playlists.assert_called_with(limit=50, offset=2)

    def test_duplicate_on_second_page_does_not_write(self):
        client = Mock()
        client.current_user.return_value = {"id": "me"}
        client.playlist_items.side_effect = [
            {"items": [{"item": {"uri": "spotify:track:another"}}], "next": "next"},
            {"items": [{"track": {"uri": "spotify:track:abc"}}]},
        ]
        self.assertFalse(add_once(client, "list", "abc", "me"))
        client._post.assert_not_called()

    def test_only_selected_playlist_is_changed(self):
        client = Mock()
        client.current_user.return_value = {"id": "me"}
        client.playlist_items.return_value = {"items": []}
        with self.assertRaises(ValueError):
            add_once(client, "list", "abc", "other")
        self.assertTrue(add_once(client, "list", "abc", "me"))
        client._post.assert_called_once_with("playlists/list/items", payload={"uris": ["spotify:track:abc"]})
        client.current_user_saved_tracks_add.assert_not_called()


class PickerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "playlists.json"
        cache = PlaylistCache(self.path)
        cache.merge("me", sample("abcd"))
        cache.persist()
        self.parent = QWidget()
        self.button = SaveButton()
        self.button.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.button.show()
        self.client = Mock()
        self.picker = PlaylistPicker(self.parent, self.client, self.path)
        self.picker.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.picker.open_for("abc", "Test song", self.button)
        self.app.processEvents()
        self.addCleanup(self.picker.close)
        self.addCleanup(self.button.close)

    def test_cache_search_pin_and_reorder_do_not_write_to_spotify(self):
        p = self.picker
        p.search.setText("List B")
        self.assertTrue(p.rows.isRowHidden(0))
        self.assertFalse(p.rows.isRowHidden(1))
        self.assertFalse(p.rows.allow_move)
        p.search.clear()
        viewport = p.rows.viewport()
        QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=QPoint(15, 70))
        self.assertEqual(p.cache.rows[0].id, "b")
        self.assertTrue(p.cache.rows[0].pinned)
        self.app.processEvents()
        QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=QPoint(94, 165))
        QTest.mouseMove(viewport, QPoint(94, 54))
        QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=QPoint(94, 54))
        self.assertEqual([r.id for r in PlaylistCache(self.path).rows], list("bdac"))
        self.assertEqual(self.client.method_calls, [])

    def test_failed_refresh_keeps_order_and_cached_rows(self):
        p = self.picker
        p.pin(2)
        self.client.current_user.side_effect = RuntimeError()
        with patch("playlist_picker.threading.Thread") as thread:
            p.reload()
            thread.call_args.kwargs["target"]()
        self.assertTrue(p.rows.isEnabled())
        self.assertEqual(PlaylistCache(self.path).rows[0].id, "c")
        self.assertTrue(p.cache.rows[0].pinned)
        self.assertEqual(p.rows.count(), 4)

    def test_large_playlist_uses_index_on_repeat_add(self):
        from playlist_index import INDEX_FILE
        p = self.picker
        p.cache.rows[0].count = 101
        self.client.current_user.return_value = {"id": "me"}
        self.client.playlist.return_value = {"snapshot_id": "a", "items": {"total": 101}}
        self.client.playlist_items.side_effect = [
            {"total": 101, "items": [None] * 100},
            {"total": 101, "items": [{"item": {"uri": "spotify:track:abc"}}]},
        ]
        with patch("playlist_picker.threading.Thread") as thread:
            for _ in range(2):
                p.rows.added.clear()
                p.add(0)
                thread.call_args.kwargs["target"]()
                self.assertIn("a", p.rows.added)
        self.assertTrue(self.path.with_name(INDEX_FILE).exists())
        self.assertEqual(self.client.playlist_items.call_count, 2)
        self.client._post.assert_not_called()

    def test_plus_adds_captured_track_once(self):
        p = self.picker
        self.client.current_user.return_value = {"id": "me"}
        self.client.playlist_items.return_value = {"items": []}
        viewport = p.rows.viewport()
        with patch("playlist_picker.threading.Thread") as thread:
            QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=QPoint(viewport.width()-16, 21))
            p.add(0)
            thread.assert_called_once()
            thread.call_args.kwargs["target"]()
            p.add(0)
            thread.assert_called_once()
        self.client._post.assert_called_once_with("playlists/a/items", payload={"uris": ["spotify:track:abc"]})
        self.assertEqual(PlaylistCache(self.path).rows[0].count, 24)

    def test_gestures_do_not_toggle_liked_songs(self):
        liked, opened = Mock(), Mock()
        self.button.clicked.connect(liked)
        self.button.playlists_requested.connect(opened)
        QTest.mouseClick(self.button, Qt.MouseButton.RightButton)
        QTest.mousePress(self.button, Qt.MouseButton.LeftButton)
        self.button.open_held()
        QTest.mouseRelease(self.button, Qt.MouseButton.LeftButton)
        self.assertEqual(opened.call_count, 2)
        liked.assert_not_called()
        QTest.mouseClick(self.button, Qt.MouseButton.LeftButton)
        liked.assert_called_once()
