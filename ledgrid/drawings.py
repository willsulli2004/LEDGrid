"""Saved drawings, kept in one JSON file next to the display's state.

Changes come from the web server's threads and are on disk before the call returns.
Reading never waits for a write, so the display loop can read at any time: the
list is replaced as a whole, never changed in place.
"""

import json
import logging
import os
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path

from .layout import NUM_PIXELS

log = logging.getLogger(__name__)

MAX_DRAWINGS = 100
MAX_NAME = 40


class DrawingsFull(Exception):
    pass


def clean_name(name) -> str:
    """A name on one line, or "" for none."""
    if name is None:
        return ""
    if not isinstance(name, str):
        raise ValueError("the name must be text")
    name = " ".join(name.split())
    if len(name) > MAX_NAME:
        raise ValueError(f"the name is longer than {MAX_NAME} characters")
    return name


def _valid(item) -> bool:
    return (isinstance(item, dict)
            and all(isinstance(item.get(k), str) for k in ("id", "name", "saved_at"))
            and isinstance(item.get("pixels"), list) and len(item["pixels"]) == NUM_PIXELS)


class Drawings:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._items: list[dict] = []         # oldest first
        self.version = 0                     # goes up with every change
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, list) or not all(_valid(d) for d in data):
                raise ValueError("not a list of drawings")
            self._items = data
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as err:
            # Keep the damaged file: the next save would overwrite it.
            kept = path.with_suffix(".damaged.json")
            log.error("could not read %s (%s); moving it to %s", path, err, kept)
            try:
                path.replace(kept)
            except OSError as move_err:
                log.error("could not move it: %s", move_err)

    def _store(self, items: list[dict]) -> None:
        """Write first, then switch over, so a failed write changes nothing."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(items, f)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(self._path)
        self._items = items
        self.version += 1

    def all(self) -> list[dict]:
        """Newest first."""
        return self._items[::-1]

    def names(self) -> list[str]:
        return [d["name"] for d in self.all()]

    def get(self, drawing_id: str) -> dict | None:
        return next((d for d in self._items if d["id"] == drawing_id), None)

    def named(self, name: str) -> dict | None:
        return next((d for d in self._items if d["name"] == name), None)

    def name_of(self, pixels: list[str]) -> str | None:
        return next((d["name"] for d in self._items if d["pixels"] == pixels), None)

    def save(self, pixels: list[str], name: str = "") -> dict:
        """Save a drawing. The same picture twice stays one drawing; a new name renames it."""
        with self._lock:
            same = next((d for d in self._items if d["pixels"] == pixels), None)
            if same and name in ("", same["name"]):
                return same
            if not same and len(self._items) >= MAX_DRAWINGS:
                raise DrawingsFull(f"{MAX_DRAWINGS} drawings are saved; delete one first")
            taken = {d["name"] for d in self._items if d is not same}
            if not name:
                name = next(n for i in range(1, MAX_DRAWINGS + 2)
                            if (n := f"Drawing {i}") not in taken)
            elif name in taken:              # never replace another drawing
                name = next(n for i in range(2, MAX_DRAWINGS + 3)
                            if (n := f"{name} ({i})") not in taken)
            if same:
                saved = {**same, "name": name}
                self._store([saved if d is same else d for d in self._items])
            else:
                saved = {"id": secrets.token_hex(4), "name": name,
                         "saved_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                         "pixels": pixels}
                self._store(self._items + [saved])
            return saved

    def delete(self, drawing_id: str) -> bool:
        with self._lock:
            left = [d for d in self._items if d["id"] != drawing_id]
            if len(left) == len(self._items):
                return False
            self._store(left)
            return True
