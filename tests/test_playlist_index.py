"""Synthetic Spotify responses. No playlist edits or network access."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from playlist_index import INDEX_FILE, PlaylistChanged, TrackIndex
from playlists import add_once


def version(name, total):
    return {"snapshot_id": name, "items": {"total": total}}


def page(total, *ids):
    return {"total": total, "items": [
        {"item": {"uri": "spotify:track:" + i}} if i else None for i in ids
    ]}


class IndexTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / INDEX_FILE
        self.client = Mock()
        self.client.current_user.return_value = {"id": "me"}
        self.client.playlist.return_value = version("v1", 2)
        self.client.playlist_items.return_value = page(2, "a", "b")
        self.client._post.return_value = {"snapshot_id": "v2"}

    def add(self, track, progress=None):
        return add_once(self.client, "list", track, "me", index_path=self.path, progress=progress)

    def test_4792_items_then_zero_page_checks_across_reloads(self):
        self.client.playlist.return_value = version("big", 4792)
        self.client.playlist_items.side_effect = lambda _, offset, **kw: page(
            4792, *(str(i) for i in range(offset, min(offset + 100, 4792)))
        )
        progress = Mock()
        self.assertFalse(self.add("4791", progress))
        progress.assert_called_with(4792, 4792)
        self.assertEqual(self.client.playlist_items.call_count, 48)
        self.client.reset_mock()
        self.assertFalse(self.add("2200"))
        self.client.playlist_items.assert_not_called()
        self.client.playlist.assert_called_once()
        self.client._post.assert_not_called()

    def test_successful_append_updates_membership_and_snapshot(self):
        self.assertTrue(self.add("new"))
        self.client.playlist.return_value = version("v2", 3)
        self.assertFalse(self.add("new"))
        self.client.playlist_items.assert_called_once()
        self.client._post.assert_called_once()

    def test_external_replacement_at_same_length_forces_reload(self):
        self.assertFalse(self.add("a"))
        self.client.playlist.return_value = version("other", 2)
        self.client.playlist_items.return_value = page(2, "x", "b")
        self.assertFalse(self.add("x"))
        self.assertEqual(self.client.playlist_items.call_count, 2)
        self.client._post.assert_not_called()

    def test_incomplete_or_changed_playlist_blocks_write(self):
        self.client.playlist.side_effect = [version("a", 2), version("b", 2)]
        with self.assertRaises(PlaylistChanged):
            self.add("new")
        self.assertFalse(self.path.exists())
        self.client._post.assert_not_called()

    def test_duplicate_and_unavailable_slots_preserve_total(self):
        self.client.playlist.return_value = version("v1", 3)
        self.client.playlist_items.return_value = page(3, "a", None, "a")
        self.assertFalse(self.add("a"))
        self.assertFalse(self.add("a"))
        self.client.playlist_items.assert_called_once()

    def test_wrong_owner_and_damaged_file_rebuild(self):
        TrackIndex(self.path, "other").save("list", "v1", [None, None])
        self.assertFalse(self.add("b"))
        self.path.write_text("{")
        self.assertFalse(self.add("b"))
        self.client._post.assert_not_called()
        self.assertEqual(self.client.playlist_items.call_count, 2)

    def test_unknown_append_outcome_never_retries_or_marks_as_added(self):
        self.client._post.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.add("new")
        self.client._post.assert_called_once()
        self.assertEqual(TrackIndex(self.path, "me").entries["list"]["snapshot"], "v1")

    def test_cache_io_failure_does_not_repeat_post(self):
        with patch.object(Path, "replace", side_effect=OSError()):
            self.assertTrue(self.add("new"))
        self.client._post.assert_called_once()
