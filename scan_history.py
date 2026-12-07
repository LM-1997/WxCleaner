"""Store completed scans locally so they can reopen without walking WeChat data."""

import json
import os
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PureWindowsPath

from hash_cache import default_cache_path

STAT_FIELDS = ("st_dev", "st_ino", "st_size", "st_mtime_ns")
SHA256 = re.compile(r"[a-f0-9]{64}")


@dataclass(frozen=True)
class ScanRecord:
    id: int
    category: str
    month: str
    full_account: bool
    created_at: str
    file_count: int
    stale: bool


@dataclass(frozen=True)
class FileSnapshot:
    st_dev: int
    st_ino: int
    st_size: int
    st_mtime_ns: int

    @property
    def st_mtime(self):
        return self.st_mtime_ns / 1_000_000_000


@contextmanager
def _database():
    path = default_cache_path().with_name("scan-history-v1.sqlite3")
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(str(path), timeout=3)
    try:
        with connection:
            connection.execute("PRAGMA journal_mode=PERSIST")
            connection.execute(
                """CREATE TABLE IF NOT EXISTS scans (
                    id INTEGER PRIMARY KEY,
                    root TEXT NOT NULL,
                    category TEXT NOT NULL,
                    month TEXT NOT NULL,
                    full_account INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    file_count INTEGER NOT NULL,
                    stale INTEGER NOT NULL DEFAULT 0,
                    snapshot TEXT NOT NULL
                )"""
            )
            connection.execute("CREATE INDEX IF NOT EXISTS scans_by_root ON scans (root, id)")
            yield connection
    finally:
        connection.close()


def _key(root, product):
    key = os.path.normcase(os.path.abspath(root))
    return key if product == "wechat" else f"{product}:{key}"


def save_scan(root, category, month, full_account, duplicates, file_stats, *, product="wechat"):
    root = Path(root).absolute()
    relative_paths = {path: Path(path).absolute().relative_to(root).as_posix() for path in file_stats}
    files = [
        [relative_paths[path], kind, *(getattr(info, field) for field in STAT_FIELDS)]
        for path, (kind, info) in file_stats.items()
    ]
    groups = {
        digest: [relative_paths[path] for path in paths] for digest, paths in duplicates.items()
    }
    snapshot = json.dumps({"files": files, "groups": groups}, ensure_ascii=False, separators=(",", ":"))
    with _database() as connection:
        connection.execute(
            """INSERT INTO scans (root, category, month, full_account, created_at, file_count, snapshot)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (_key(root, product), category, month, full_account,
             datetime.now().astimezone().isoformat(timespec="seconds"), len(files), snapshot),
        )


def list_scans(root, *, product="wechat"):
    with _database() as connection:
        rows = connection.execute(
            """SELECT id, category, month, full_account, created_at, file_count, stale
               FROM scans WHERE root = ? ORDER BY id DESC""",
            (_key(root, product),),
        ).fetchall()
    return [ScanRecord(row[0], row[1], row[2], bool(row[3]), row[4], row[5], bool(row[6]))
            for row in rows]


def _from_relative(root, relative):
    path = Path(relative)
    windows_path = PureWindowsPath(relative)
    if (not path.parts or path.anchor or windows_path.anchor
            or ".." in path.parts or ".." in windows_path.parts
            or any(":" in part for part in windows_path.parts)):
        raise ValueError("扫描记录包含无效的附件路径")
    return str(root / path)


def load_scan(root, record_id, *, product="wechat"):
    root = Path(root).absolute()
    with _database() as connection:
        row = connection.execute("SELECT snapshot FROM scans WHERE root = ? AND id = ?",
                                 (_key(root, product), record_id)).fetchone()
    if row is None:
        raise ValueError("当前账号没有这条扫描记录")

    try:
        snapshot = json.loads(row[0])
        file_stats = {}
        for path, kind, *fields in snapshot["files"]:
            if not isinstance(kind, str) or not all(type(field) is int for field in fields):
                raise ValueError("扫描记录包含无效的文件属性")
            file_stats[_from_relative(root, path)] = (kind, FileSnapshot(*fields))
        groups = {}
        for digest, paths in snapshot["groups"].items():
            if not SHA256.fullmatch(digest) or not isinstance(paths, list):
                raise ValueError("扫描记录包含无效的重复组")
            group = [_from_relative(root, path) for path in paths]
            if len(group) < 2 or len(set(group)) != len(group) or any(path not in file_stats for path in group):
                raise ValueError("扫描记录中的文件与重复组不一致")
            groups[digest] = group
    except (TypeError, KeyError, AttributeError) as error:
        raise ValueError("扫描记录格式无效") from error
    return groups, file_stats


def invalidate_scans(root, *, product="wechat"):
    with _database() as connection:
        connection.execute("UPDATE scans SET stale = 1 WHERE root = ? AND stale = 0", (_key(root, product),))
