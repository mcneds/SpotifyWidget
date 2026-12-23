"""Playlist data and per-installation ordering. No OAuth tokens in this file."""

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from playlist_index import TrackIndex


CACHE_FILE = ".spotify_playlists.json"
PLAYLIST_SCOPES = {
    "playlist-read-private", "playlist-read-collaborative",
    "playlist-modify-private", "playlist-modify-public",
}


@dataclass
class Playlist:
    id: str
    name: str
    count: int | None
    pinned: bool = False


class PlaylistCache:
    def __init__(self, path: Path):
        self.path = path
        self.owner = None
        self.updated = 0
        self.rows = []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            rows = [Playlist(**row) for row in data["rows"]]
            if not all(isinstance(r.id, str) and r.id.isalnum() and isinstance(r.name, str)
                       and isinstance(r.pinned, bool) and (r.count is None or isinstance(r.count, int))
                       for r in rows):
                return
            self.updated = float(data["updated"])
            self.owner = data["owner"]
            self.rows = sorted(rows, key=lambda r: not r.pinned)
        except (OSError, KeyError, ValueError, TypeError):
            pass  # A missing or damaged cache is refetched on open.

    def persist(self):
        data = {"owner": self.owner, "updated": self.updated, "rows": [asdict(r) for r in self.rows]}
        temp = self.path.with_suffix(".tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        temp.replace(self.path)

    def merge(self, owner, fresh):
        # Match by stable ID, preserving local order across renames and Spotify reordering.
        remaining = {row.id: row for row in fresh}
        ordered = []
        if owner == self.owner:
            for old in self.rows:
                row = remaining.pop(old.id, None)
                if row:
                    row.pinned = old.pinned
                    ordered.append(row)
        self.owner = owner
        self.rows = ordered + list(remaining.values())
        self.updated = time.time()

    def pin(self, index):
        row = self.rows.pop(index)
        row.pinned = not row.pinned
        self.rows.insert(sum(r.pinned for r in self.rows), row)

    def move(self, index, destination):
        """Destination is an insertion gap in the original list."""
        row = self.rows.pop(index)
        boundary = sum(r.pinned for r in self.rows)
        destination -= int(destination > index)
        if row.pinned:
            destination = min(destination, boundary)
        else:
            destination = max(destination, boundary)
        self.rows.insert(destination, row)


def fetch_playlists(client):
    owner = client.current_user()["id"]
    rows = []
    offset = 0
    while True:
        page = client.current_user_playlists(limit=50, offset=offset)
        for item in page["items"]:
            if not item or not item.get("id"):
                continue
            if (item.get("owner") or {}).get("id") != owner and not item.get("collaborative"):
                continue
            summary = item.get("items") or item.get("tracks") or {}
            rows.append(Playlist(item["id"], item.get("name") or "Untitled", summary.get("total")))
        if not page.get("next"):
            return owner, rows
        if not page["items"]:
            raise ValueError("Incomplete playlist page")
        offset += len(page["items"])


def _contains(client, playlist_id, uri):
    """A small playlist normally needs just one request and no disk lookup."""
    offset = 0
    while True:
        page = client.playlist_items(
            playlist_id, fields="next,items(item(uri),track(uri))", limit=100, offset=offset
        )
        for entry in page["items"]:
            if entry is None:
                continue
            if "item" not in entry and "track" not in entry:
                raise ValueError("Playlist items unavailable")
            song = entry.get("item") or entry.get("track") or {}
            if song.get("uri") == uri:
                return True
        if not page.get("next"):
            return False
        if not page["items"]:
            raise ValueError("Incomplete playlist contents")
        offset += len(page["items"])


def add_once(client, playlist_id, track_id, owner, *, index_path=None, progress=None):
    """Inspect only the selected playlist. Never retry an ambiguous append."""
    if not playlist_id.isalnum() or not track_id.isalnum():
        raise ValueError("Invalid Spotify ID")
    if client.current_user()["id"] != owner:
        raise ValueError("Account changed")
    uri = "spotify:track:" + track_id
    if index_path is None:
        if _contains(client, playlist_id, uri):
            return False
    else:
        index = TrackIndex(index_path, owner)
        uris = index.get(client, playlist_id, progress)
        if uri in uris:
            return False

    # Spotipy 2.26 sends a bare list in playlist_add_items. Use the API's
    # documented {"uris": [...]} body with the same OAuth and proxy session.
    response = client._post(f"playlists/{playlist_id}/items", payload={"uris": [uri]})
    if index_path is not None and isinstance(response, dict) and response.get("snapshot_id"):
        # Use the version returned by our append. The next check still compares
        # both the live version and count, including any intervening edits.
        index.save(playlist_id, response["snapshot_id"], uris + [uri])
    return True
