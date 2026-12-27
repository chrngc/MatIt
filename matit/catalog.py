"""Lightweight SQLite catalog: photos, non-destructive adjustments, albums and
flags.  No cloud, no sidecars — one small database plus a thumbnail cache."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path

from .algorithms import is_identity, normalize_settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    path TEXT NOT NULL UNIQUE,
    filename TEXT NOT NULL,
    folder TEXT NOT NULL DEFAULT '',
    ext TEXT NOT NULL DEFAULT '',
    file_size INTEGER NOT NULL DEFAULT 0,
    raw INTEGER NOT NULL DEFAULT 0,
    width INTEGER NOT NULL DEFAULT 0,
    height INTEGER NOT NULL DEFAULT 0,
    make TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    lens TEXT NOT NULL DEFAULT '',
    iso INTEGER NOT NULL DEFAULT 0,
    shutter TEXT NOT NULL DEFAULT '',
    aperture REAL NOT NULL DEFAULT 0,
    focal REAL NOT NULL DEFAULT 0,
    captured_at TEXT NOT NULL DEFAULT '',
    format TEXT NOT NULL DEFAULT '',
    rating INTEGER NOT NULL DEFAULT 0,
    favorite INTEGER NOT NULL DEFAULT 0,
    flag INTEGER NOT NULL DEFAULT 0,
    edited INTEGER NOT NULL DEFAULT 0,
    imported_at REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS adjustments (
    photo_id INTEGER PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE,
    json TEXT NOT NULL,
    updated_at REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS albums (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    created_at REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS album_photos (
    album_id INTEGER NOT NULL REFERENCES albums(id) ON DELETE CASCADE,
    photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
    position INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (album_id, photo_id)
);
CREATE INDEX IF NOT EXISTS idx_photos_captured ON photos(captured_at);
CREATE INDEX IF NOT EXISTS idx_album_photos_photo ON album_photos(photo_id);
"""

PHOTO_COLS = [
    "id", "path", "filename", "folder", "ext", "file_size", "raw", "width", "height",
    "make", "model", "lens", "iso", "shutter", "aperture", "focal", "captured_at",
    "format", "rating", "favorite", "flag", "edited", "imported_at",
]
META_COLS = [
    "path", "filename", "folder", "ext", "file_size", "raw", "width", "height",
    "make", "model", "lens", "iso", "shutter", "aperture", "focal", "captured_at", "format",
]


def default_data_dir() -> Path:
    env = os.environ.get("MATIT_DATA")
    if env:
        return Path(env).expanduser()
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "share"
    return base / "MatIt"


def default_cache_dir() -> Path:
    env = os.environ.get("MATIT_CACHE")
    if env:
        return Path(env).expanduser()
    xdg = os.environ.get("XDG_CACHE_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".cache"
    return base / "MatIt"


class Catalog:
    def __init__(self, db_path=None, cache_dir=None):
        data_dir = default_data_dir()
        data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = Path(db_path) if db_path else (data_dir / "catalog.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_dir = Path(cache_dir) if cache_dir else default_cache_dir()
        self.thumb_dir = self.cache_dir / "thumbs"
        self.thumb_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False, timeout=15)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    # ------------------------------------------------------------------ photos
    def _row(self, row) -> dict | None:
        return dict(row) if row is not None else None

    def photo_paths(self) -> set[str]:
        with self._lock:
            return {r["path"] for r in self._conn.execute("SELECT path FROM photos")}

    def find_by_path(self, path: str):
        with self._lock:
            r = self._conn.execute("SELECT * FROM photos WHERE path=?", (str(path),)).fetchone()
            return self._row(r)

    def add_or_update(self, meta: dict) -> int:
        meta = dict(meta)
        meta["path"] = str(Path(meta["path"]).resolve())
        with self._lock:
            r = self._conn.execute("SELECT id FROM photos WHERE path=?", (meta["path"],)).fetchone()
            if r:
                pid = int(r["id"])
                cols = [c for c in META_COLS if c in meta and c != "path"]
                if cols:
                    self._conn.execute(
                        f"UPDATE photos SET {', '.join(c + '=?' for c in cols)} WHERE id=?",
                        [meta[c] for c in cols] + [pid],
                    )
                self._conn.commit()
                return pid
            vals = {c: meta.get(c, "" if c in ("filename", "folder", "ext", "make", "model", "lens",
                                               "shutter", "captured_at", "format") else 0)
                    for c in META_COLS}
            vals["imported_at"] = time.time()
            cols = META_COLS + ["imported_at"]
            cur = self._conn.execute(
                f"INSERT INTO photos ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
                [vals[c] for c in cols],
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def get_photo(self, photo_id: int) -> dict | None:
        with self._lock:
            return self._row(self._conn.execute("SELECT * FROM photos WHERE id=?", (photo_id,)).fetchone())

    def delete_photo(self, photo_id: int):
        with self._lock:
            self._conn.execute("DELETE FROM photos WHERE id=?", (photo_id,))
            self._conn.execute("DELETE FROM adjustments WHERE photo_id=?", (photo_id,))
            self._conn.commit()
        try:
            (self.thumb_dir / f"{photo_id}.jpg").unlink(missing_ok=True)
        except Exception:
            pass

    def list_photos(self, album_id=None, favorites=False, raw_only=False, edited_only=False,
                    min_rating=0, folder=None, search="", sort="newest") -> list[dict]:
        sql = ["SELECT p.* FROM photos p"]
        where, args = [], []
        if album_id is not None:
            sql.append("JOIN album_photos ap ON ap.photo_id = p.id AND ap.album_id = ?")
            args.append(album_id)
        if favorites:
            where.append("p.favorite = 1")
        if raw_only:
            where.append("p.raw = 1")
        if edited_only:
            where.append("p.edited = 1")
        if min_rating and int(min_rating) > 0:
            where.append("p.rating >= ?")
            args.append(int(min_rating))
        if folder:
            where.append("p.folder = ?")
            args.append(folder)
        if search:
            where.append("(p.filename LIKE ? OR p.model LIKE ? OR p.lens LIKE ? OR p.make LIKE ?)")
            like = f"%{search}%"
            args += [like, like, like, like]
        if where:
            sql.append("WHERE " + " AND ".join(where))
        order = {
            "newest": "p.imported_at DESC, p.id DESC",
            "oldest": "p.imported_at ASC, p.id ASC",
            "date_desc": "COALESCE(NULLIF(p.captured_at,''), datetime(p.imported_at,'unixepoch')) DESC, p.id DESC",
            "date_asc": "COALESCE(NULLIF(p.captured_at,''), datetime(p.imported_at,'unixepoch')) ASC, p.id ASC",
            "name": "p.filename COLLATE NOCASE ASC",
            "name_desc": "p.filename COLLATE NOCASE DESC",
            "rating": "p.rating DESC, p.imported_at DESC",
            "size": "p.file_size DESC",
        }.get(sort, "p.imported_at DESC, p.id DESC")
        sql.append(f"ORDER BY {order}")
        with self._lock:
            return [dict(r) for r in self._conn.execute(" ".join(sql), args).fetchall()]

    def update_flags(self, photo_id: int, *, rating=None, favorite=None, flag=None):
        sets, args = [], []
        if rating is not None:
            sets.append("rating=?")
            args.append(max(0, min(5, int(rating))))
        if favorite is not None:
            sets.append("favorite=?")
            args.append(1 if favorite else 0)
        if flag is not None:
            sets.append("flag=?")
            args.append(int(flag))
        if not sets:
            return
        args.append(photo_id)
        with self._lock:
            self._conn.execute(f"UPDATE photos SET {', '.join(sets)} WHERE id=?", args)
            self._conn.commit()

    # ------------------------------------------------------------ adjustments
    def get_settings(self, photo_id: int) -> dict:
        with self._lock:
            r = self._conn.execute("SELECT json FROM adjustments WHERE photo_id=?", (photo_id,)).fetchone()
        if not r:
            return normalize_settings(None)
        try:
            return normalize_settings(json.loads(r["json"]))
        except Exception:
            return normalize_settings(None)

    def save_settings(self, photo_id: int, settings: dict):
        data = json.dumps(settings, separators=(",", ":"))
        edited = 0 if is_identity(settings) else 1
        with self._lock:
            self._conn.execute(
                "INSERT INTO adjustments(photo_id, json, updated_at) VALUES (?,?,?) "
                "ON CONFLICT(photo_id) DO UPDATE SET json=excluded.json, updated_at=excluded.updated_at",
                (photo_id, data, time.time()),
            )
            self._conn.execute("UPDATE photos SET edited=? WHERE id=?", (edited, photo_id))
            self._conn.commit()

    def copy_settings(self, from_id: int, to_ids: list[int]):
        s = self.get_settings(from_id)
        for pid in to_ids:
            if pid != from_id:
                self.save_settings(pid, s)

    # ------------------------------------------------------------------ albums
    def albums(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT a.*, (SELECT COUNT(*) FROM album_photos ap WHERE ap.album_id=a.id) AS count "
                "FROM albums a ORDER BY a.name COLLATE NOCASE"
            ).fetchall()
            return [dict(r) for r in rows]

    def get_album(self, album_id: int) -> dict | None:
        with self._lock:
            return self._row(self._conn.execute("SELECT * FROM albums WHERE id=?", (album_id,)).fetchone())

    def create_album(self, name: str) -> int:
        name = (name or "").strip()[:60] or "Untitled album"
        with self._lock:
            r = self._conn.execute("SELECT id FROM albums WHERE name=?", (name,)).fetchone()
            if r:
                return int(r["id"])
            cur = self._conn.execute("INSERT INTO albums(name, created_at) VALUES (?,?)", (name, time.time()))
            self._conn.commit()
            return int(cur.lastrowid)

    def rename_album(self, album_id: int, name: str):
        name = (name or "").strip()[:60]
        if not name:
            return
        with self._lock:
            self._conn.execute("UPDATE albums SET name=? WHERE id=?", (name, album_id))
            self._conn.commit()

    def delete_album(self, album_id: int):
        with self._lock:
            self._conn.execute("DELETE FROM albums WHERE id=?", (album_id,))
            self._conn.execute("DELETE FROM album_photos WHERE album_id=?", (album_id,))
            self._conn.commit()

    def add_to_album(self, album_id: int, photo_ids: list[int]):
        with self._lock:
            pos = self._conn.execute("SELECT COALESCE(MAX(position),0) FROM album_photos WHERE album_id=?",
                                     (album_id,)).fetchone()[0]
            for pid in photo_ids:
                if not self._conn.execute("SELECT 1 FROM album_photos WHERE album_id=? AND photo_id=?",
                                          (album_id, pid)).fetchone():
                    pos += 1
                    self._conn.execute("INSERT INTO album_photos(album_id, photo_id, position) VALUES (?,?,?)",
                                       (album_id, pid, pos))
            self._conn.commit()

    def remove_from_album(self, album_id: int, photo_ids: list[int]):
        with self._lock:
            for pid in photo_ids:
                self._conn.execute("DELETE FROM album_photos WHERE album_id=? AND photo_id=?", (album_id, pid))
            self._conn.commit()

    def albums_for_photo(self, photo_id: int) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT a.* FROM albums a JOIN album_photos ap ON ap.album_id=a.id WHERE ap.photo_id=? "
                "ORDER BY a.name COLLATE NOCASE", (photo_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    def album_photo_ids(self, album_id: int) -> list[int]:
        with self._lock:
            rows = self._conn.execute("SELECT photo_id FROM album_photos WHERE album_id=? ORDER BY position",
                                      (album_id,)).fetchall()
            return [int(r["photo_id"]) for r in rows]

    # ------------------------------------------------------------------- stats
    def folders(self) -> list[dict]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT folder, COUNT(*) AS count FROM photos GROUP BY folder ORDER BY folder COLLATE NOCASE"
            ).fetchall()
            return [dict(r) for r in rows]

    def counts(self) -> dict:
        with self._lock:
            r = self._conn.execute(
                "SELECT COUNT(*) AS total, COALESCE(SUM(raw),0) AS raw, COALESCE(SUM(edited),0) AS edited, "
                "COALESCE(SUM(favorite),0) AS favorites FROM photos"
            ).fetchone()
            d = dict(r)
            d["albums"] = self._conn.execute("SELECT COUNT(*) FROM albums").fetchone()[0]
            return d

    def thumb_path(self, photo_id: int, version: int | None = None) -> Path:
        return self.thumb_dir / f"{photo_id}.jpg"

    def settings_path(self, photo_id: int) -> Path:
        """Not used for storage, kept for potential sidecar export."""
        return self.thumb_dir / f"{photo_id}.settings.json"

    def close(self):
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass
