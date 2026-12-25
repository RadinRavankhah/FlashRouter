"""Disk-usage accounting for FlashRouter's data directory."""

from __future__ import annotations

import os
from pathlib import Path


def data_dir_bytes(data_dir: Path) -> int:
    """Best-effort total size in bytes of every file under ``data_dir``.

    Used for the storage cap and the Settings usage bar: it counts the SQLite
    database (with any -wal/-shm sidecars), exports, backups and logs.
    """
    total = 0
    for root, _dirs, files in os.walk(data_dir):
        for name in files:
            try:
                total += os.stat(os.path.join(root, name)).st_size
            except OSError:
                continue
    return total
