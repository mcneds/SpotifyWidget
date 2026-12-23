"""Snapshot-validated membership for the playlists checked on this installation."""

import json
from pathlib import Path


INDEX_FILE = ".spotify_track_index.json"


class PlaylistChanged(Exception):
    """The playlist changed while its pages were being read."""


def _version(client, playlist_id):
    info = client.playlist(playlist_id, fields="snapshot_id,items(total),tracks(total)")
    total = (info.get("items") or info.get("tracks") or {}).get("total")
    snapshot = info.get("snapshot_id")
    if not isinstance(snapshot, str) or not snapshot or not isinstance(total, int) or total < 0:
        raise ValueError("Missing playlist version or item count")
    return snapshot, total


class TrackIndex:
    def __init__(self, path: Path, owner: str):
        self.path = path
        self.owner = owner
        self.entries = {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("owner") == owner and isinstance(data.get("entries"), dict):
                self.entries = data["entries"]
        except (OSError, ValueError):
            pass  # Always rebuild missing or unreadable entries from Spotify.

    def save(self, playlist_id, snapshot, uris):
        self.entries[playlist_id] = {"snapshot": snapshot, "uris": uris}
        temp = self.path.with_suffix(".tmp")
        try:
            temp.write_text(json.dumps({"owner": self.owner, "entries": self.entries},
                                       separators=(",", ":")), encoding="utf-8")
            temp.replace(self.path)
        except OSError:
            # A local cache write failure must never cause a repeat Spotify POST.
            pass

    def get(self, client, playlist_id, progress=None):
        snapshot, total = _version(client, playlist_id)
        entry = self.entries.get(playlist_id)
        if isinstance(entry, dict) and entry.get("snapshot") == snapshot:
            cached = entry.get("uris")
            if (isinstance(cached, list) and len(cached) == total
                    and all(uri is None or isinstance(uri, str) for uri in cached)):
                return cached

        # Preserve one slot per item, including unavailable tracks and duplicates.
        uris = []
        while len(uris) < total:
            page = client.playlist_items(
                playlist_id, fields="total,items(item(uri),track(uri))",
                limit=100, offset=len(uris),
            )
            if page.get("total") != total or not page["items"]:
                raise PlaylistChanged()
            for entry in page["items"]:
                if entry is not None and "item" not in entry and "track" not in entry:
                    raise ValueError("Missing playlist item data")
                item = (entry or {}).get("item") or (entry or {}).get("track")
                uris.append(item["uri"] if item else None)
            if progress:
                progress(len(uris), total)

        # Reject mixed snapshots, even if a replacement kept the length unchanged.
        if len(uris) != total or _version(client, playlist_id) != (snapshot, total):
            raise PlaylistChanged()
        self.save(playlist_id, snapshot, uris)
        return uris
