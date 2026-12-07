"""Record each cleanup plan before moving any files, then recover by location."""

import ctypes
import json
import os
import re
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PureWindowsPath
from uuid import uuid4

from scanner import calculate_hash
from wechat_scope import QUARANTINE, is_link

MANIFEST = "batch.json"
DIGEST = re.compile(r"[a-f0-9]{64}")


def _safe_relative(value):
    relative = Path(value)
    windows = PureWindowsPath(value)
    if (not relative.parts or relative.anchor or windows.anchor
            or ".." in relative.parts or ".." in windows.parts
            or any(":" in part for part in windows.parts)
            or any(part.casefold() == QUARANTINE.casefold() for part in relative.parts)):
        raise ValueError(f"无效的批次相对路径：{value}")
    return relative


def _check_path(path):
    for segment in (*reversed(path.parents), path):
        try:
            if is_link(segment):
                raise OSError(f"批次路径包含链接：{segment}")
        except FileNotFoundError:
            continue


def _verified_file(path, digest):
    _check_path(path)
    if not path.is_file() or calculate_hash(path) != digest:
        raise OSError(f"文件不存在或内容已变化：{path}")


def _move(source, target):
    _check_path(target)
    if target.exists():
        raise FileExistsError(f"目标路径已有文件：{target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        source.rename(target)
        return

    # POSIX rename() can replace files that appear after the existence check.
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == "darwin" and hasattr(libc, "renamex_np"):
        result = libc.renamex_np(os.fsencode(source), os.fsencode(target), 4)
    elif sys.platform.startswith("linux") and hasattr(libc, "renameat2"):
        result = libc.renameat2(-100, os.fsencode(source), -100, os.fsencode(target), 1)
    else:
        raise OSError("当前系统缺少禁止覆盖的文件移动操作")
    if result:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(target))


@dataclass
class Batch:
    root: Path
    directory: Path
    created_at: str
    files: dict

    def destination(self, source):
        relative = _safe_relative(Path(source).absolute().relative_to(self.root))
        return self.directory / "files" / relative

    def move(self, source):
        source = Path(source).absolute()
        relative = source.relative_to(self.root)
        if relative not in self.files:
            raise ValueError(f"源文件不在批次清单中：{source}")
        _verified_file(source, self.files[relative])
        _move(source, self.destination(source))

    @property
    def available_count(self):
        return sum((self.directory / "files" / relative).is_file() for relative in self.files)


def create_batch(root, planned_files):
    root = Path(root).absolute()
    directory = root / QUARANTINE / uuid4().hex
    _check_path(directory)
    created_at = datetime.now().astimezone().isoformat(timespec="seconds")
    files = {}
    for source, digest in planned_files.items():
        source = Path(source).absolute()
        relative = _safe_relative(source.relative_to(root))
        _check_path(source)
        if not isinstance(digest, str) or not DIGEST.fullmatch(digest):
            raise ValueError(f"清理候选缺少有效的扫描哈希：{source}")
        files[relative] = digest
    if not files:
        raise ValueError("没有选中的清理文件")

    directory.mkdir(parents=True)
    details = {"created_at": created_at, "files": {str(path): digest for path, digest in files.items()}}
    with (directory / MANIFEST).open("x", encoding="utf-8") as manifest:
        json.dump(details, manifest, ensure_ascii=False)
        manifest.flush()
        os.fsync(manifest.fileno())
    return Batch(root, directory, created_at, files)


def list_batches(root):
    root = Path(root).absolute()
    quarantine = root / QUARANTINE
    _check_path(quarantine)
    if not quarantine.is_dir():
        return []
    batches = []
    for directory in quarantine.iterdir():
        try:
            manifest = directory / MANIFEST
            _check_path(manifest)
            with manifest.open(encoding="utf-8") as stream:
                details = json.load(stream)
            files = {_safe_relative(path): digest for path, digest in details["files"].items()}
            if not all(isinstance(digest, str) and DIGEST.fullmatch(digest) for digest in files.values()):
                continue
            batch = Batch(root, directory, str(details["created_at"]), files)
            batches.append(batch)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return sorted(batches, key=lambda batch: batch.created_at, reverse=True)


def restore_batch(batch):
    count = 0
    errors = []
    for relative, digest in batch.files.items():
        original = batch.root / relative
        stored = batch.destination(original)
        try:
            _check_path(stored)
            if not stored.exists():
                continue
            _verified_file(stored, digest)
            _move(stored, original)
            count += 1
        except (OSError, ValueError) as error:
            errors.append(str(error))
    return count, errors
