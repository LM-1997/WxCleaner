import os
import sqlite3
import sys
from pathlib import Path


def default_cache_path():
    if sys.platform == "win32":
        directory = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        directory = Path.home() / "Library" / "Caches"
    else:
        directory = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return directory / "WxCleaner" / "hashes-v1.sqlite3"


def file_signature(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


class HashCache:
    def __init__(self, cache_path):
        self.path = Path(cache_path) if cache_path is not None else default_cache_path()
        self.connection = None
        self.pending = []
        self.hits = 0
        self.misses = 0

    def __enter__(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.connection = sqlite3.connect(str(self.path), timeout=0.5, isolation_level=None)
            self.connection.execute("PRAGMA journal_mode=PERSIST")
            self.connection.execute(
                "CREATE TABLE IF NOT EXISTS hashes ("
                "path TEXT, partial INTEGER, signature TEXT, digest TEXT, "
                "PRIMARY KEY (path, partial))"
            )
        except (OSError, sqlite3.Error):
            if self.connection is not None:
                self.connection.close()
            self.connection = None
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        if self.connection is None:
            return
        try:
            if exc_type is None and self.pending:
                self.connection.execute("BEGIN")
                self.connection.executemany(
                    "INSERT OR REPLACE INTO hashes VALUES (?, ?, ?, ?)", self.pending
                )
                self.connection.commit()
        except sqlite3.Error:
            pass
        finally:
            self.connection.close()

    def hash(self, path, info, partial, calculate):
        signature = file_signature(info)
        try:
            if file_signature(os.stat(path, follow_symlinks=False)) != signature:
                return None
            cacheable = self.connection is not None and bool(info.st_ino)
            if cacheable:
                key = (os.path.normcase(os.path.abspath(path)), int(partial), repr(signature))
                try:
                    cached = self.connection.execute(
                        "SELECT digest FROM hashes WHERE path=? AND partial=? AND signature=?", key
                    ).fetchone()
                except sqlite3.Error:
                    cached = None
                if cached is not None:
                    self.hits += 1
                    return cached[0]
            self.misses += 1
            digest = calculate(path, partial=partial)
            if file_signature(os.stat(path, follow_symlinks=False)) != signature:
                return None
            if cacheable and digest:
                self.pending.append((*key, digest))
            return digest
        except OSError:
            return None
