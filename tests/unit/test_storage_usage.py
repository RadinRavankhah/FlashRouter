from __future__ import annotations

from pathlib import Path

from flashrouter.config import DEFAULT_STORAGE_CAP_BYTES
from flashrouter.storage.usage import data_dir_bytes


def test_default_storage_cap_is_ten_gibibytes():
    assert DEFAULT_STORAGE_CAP_BYTES == 10 * 1024**3


def test_data_dir_bytes_sums_nested_files(tmp_path: Path):
    (tmp_path / "flashrouter.db").write_bytes(b"x" * 100)
    nested = tmp_path / "exports" / "deep"
    nested.mkdir(parents=True)
    (nested / "archive.jsonl").write_bytes(b"y" * 250)

    assert data_dir_bytes(tmp_path) == 350


def test_data_dir_bytes_missing_dir_is_zero(tmp_path: Path):
    assert data_dir_bytes(tmp_path / "missing") == 0
