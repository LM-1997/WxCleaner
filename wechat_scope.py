import os
import re
import stat
from pathlib import Path

MONTH = re.compile(r"[0-9]{4}-(?:0[1-9]|1[0-2])")
WECHAT = "wechat"
QQNT = "qqnt"
QUARANTINE = "待删除"
FILE_TYPES = ("全部类型", "文件", "图片", "视频", "语音", "其他")
QQ_TYPES = {"file": "文件", "pic": "图片", "video": "视频", "ptt": "语音", "emoji": "表情"}
QQ_DATED_FOLDER = re.compile(r"[0-9]{4}-(?:0[1-9]|1[0-2])(?:-(?:0[1-9]|[12][0-9]|3[01]))?")
MEDIA_FOLDERS = {
    "file": "文件", "img": "图片", "image": "图片",
    "video": "视频", "audio": "语音", "voice": "语音",
}
STORAGE_ATTACH = {"filestorage": "msgattach", "msg": "attach"}
EXTENSIONS = {
    "图片": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic"},
    "视频": {".mp4", ".mov", ".mkv", ".avi", ".webm"},
    "语音": {".amr", ".silk", ".mp3", ".wav", ".m4a"},
}


def is_link(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def account_layout(path):
    return any((path / folder).is_dir() for folder in ("FileStorage", "msg"))


def file_types(product=WECHAT):
    return (FILE_TYPES[0], *QQ_TYPES.values()) if product == QQNT else FILE_TYPES


def _qq_data_roots(account):
    if not account.is_dir() or is_link(account):
        return []
    data_roots = []
    direct = account / "nt_data"
    if account.name.casefold() == "nt_data":
        data_roots.append(account)
    elif direct.is_dir() and not is_link(direct):
        data_roots.append(direct)
    for child in account.iterdir():
        name = child.name.casefold()
        if name == "nt_qq" or (account.name.isdecimal() and name.startswith("nt_qq_")):
            data = child / "nt_data"
            if child.is_dir() and not is_link(child) and data.is_dir() and not is_link(data):
                data_roots.append(data)
    return data_roots


def _discover_qq_accounts(root):
    if _qq_data_roots(root):
        return {root.name: root}
    accounts = {}
    for container in (root, root / "Tencent Files"):
        if not container.is_dir() or is_link(container):
            continue
        for child in sorted(container.iterdir()):
            if _qq_data_roots(child):
                accounts[str(child.relative_to(root))] = child
    return accounts


def discover_accounts(root, product=WECHAT):
    root = Path(root)
    if is_link(root):
        raise OSError("扫描根目录是链接")
    if product == QQNT:
        return _discover_qq_accounts(root)
    if account_layout(root):
        return {root.name: root}
    accounts = {}
    for container in (root, root / "WeChat Files", root / "xwechat_files"):
        if not container.is_dir() or is_link(container):
            continue
        for child in sorted(container.iterdir()):
            if child.is_dir() and not is_link(child) and account_layout(child):
                accounts[str(child.relative_to(root))] = child
    return accounts


def media_type(path, account, scoped):
    directories = [part.lower() for part in path.relative_to(account).parts[:-1]]
    if not scoped:
        return next((kind for kind, types in EXTENSIONS.items()
                     if path.suffix.lower() in types), "文件")
    if len(directories) < 2 or directories[0] not in STORAGE_ATTACH:
        return None
    if directories[1] in MEDIA_FOLDERS:
        return MEDIA_FOLDERS[directories[1]]
    if directories[1] == STORAGE_ATTACH[directories[0]] and len(directories) > 3:
        kind_position = 4 if MONTH.fullmatch(directories[3]) else 3
        if kind_position < len(directories):
            return MEDIA_FOLDERS.get(directories[kind_position])
    return None


def _qq_media_files(account, category, month):
    data_roots = _qq_data_roots(account)
    parents = [(root, QQ_TYPES) for root in data_roots]
    if data_roots and account.name.casefold() != "nt_data":
        parents.append((account, {"filerecv": "文件"}))
    for parent, types in parents:
        for candidate in parent.iterdir():
            kind = types.get(candidate.name.casefold())
            if not kind or category not in (FILE_TYPES[0], kind):
                continue
            try:
                if not candidate.is_dir() or is_link(candidate):
                    continue
            except OSError:
                continue
            for directory, subdirs, files in os.walk(candidate):
                base = Path(directory)
                subdirs[:] = safe_subdirectories(base, subdirs)
                for name in files:
                    path = base / name
                    if month and month_for(path, account, QQNT) != month:
                        continue
                    try:
                        info = path.lstat()
                        if stat.S_ISREG(info.st_mode) and not is_link(path):
                            yield path, kind, info
                    except OSError:
                        continue


def safe_subdirectories(base, subdirs):
    safe_subdirs = []
    for name in subdirs:
        try:
            if name.casefold() != QUARANTINE.casefold() and not is_link(base / name):
                safe_subdirs.append(name)
        except OSError:
            continue
    return safe_subdirs


def media_files(account, category, month, product=WECHAT):
    account = Path(account)
    if product == QQNT:
        yield from _qq_media_files(account, category, month)
        return
    scoped = account_layout(account)
    for directory, subdirs, files in os.walk(account):
        base = Path(directory)
        safe_subdirs = safe_subdirectories(base, subdirs)
        if scoped:
            relative = base.relative_to(account)
            if not relative.parts:
                safe_subdirs = [name for name in safe_subdirs if name.lower() in STORAGE_ATTACH]
            elif len(relative.parts) == 1:
                attachment_folder = STORAGE_ATTACH[relative.name.lower()]
                safe_subdirs = [name for name in safe_subdirs
                                if name.lower() in MEDIA_FOLDERS or name.lower() == attachment_folder]
        subdirs[:] = safe_subdirs
        for name in files:
            path = base / name
            kind = media_type(path, account, scoped)
            if kind is None or category not in (FILE_TYPES[0], kind):
                continue
            if month and month_for(path, account) != month:
                continue
            try:
                info = path.lstat()
                if stat.S_ISREG(info.st_mode) and not is_link(path):
                    yield path, kind, info
            except OSError:
                continue


def month_for(path, account, product=WECHAT):
    directories = Path(path).relative_to(account).parts[:-1]
    if product == QQNT:
        for part in directories:
            if QQ_DATED_FOLDER.fullmatch(part):
                return part[:7]
        return None
    return next((part for part in directories if MONTH.fullmatch(part)), None)
