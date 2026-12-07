import os
import hashlib
from wechat_scope import FILE_TYPES, WECHAT, media_files
from collections import defaultdict
from hash_cache import HashCache

def calculate_hash(file_path, block_size=65536, partial=False):
    """
    计算文件哈希值。
    partial=True 时只计算前 1024 字节，用于快速筛选。
    """
    hasher = hashlib.sha256()
    try:
        with open(file_path, 'rb') as f:
            if partial:
                buf = f.read(1024)
                hasher.update(buf)
            else:
                buf = f.read(block_size)
                while len(buf) > 0:
                    hasher.update(buf)
                    buf = f.read(block_size)
        return hasher.hexdigest()
    except (OSError, IOError):
        return None

def find_duplicates(scan_path, progress_callback=None):
    """
    扫描目录并找出重复文件。
    返回格式: {hash: [path1, path2, ...]}
    progress_callback: function(current, total, status_text)
    """
    return scan_media(scan_path, progress_callback=progress_callback)[0]


def scan_media(scan_path, category=FILE_TYPES[0], month="", progress_callback=None, *,
               all_months=False, cache_path=None, cache_stats=None, product=WECHAT):
    if progress_callback:
        progress_callback(0, 0, "正在统计文件总数...")

    size_groups = defaultdict(list)
    file_stats = {}
    seen = set()
    scan_month = "" if all_months else month
    for path, kind, info in media_files(scan_path, category, scan_month, product):
        identity = (info.st_dev, info.st_ino)
        if info.st_ino and identity in seen:
            continue
        seen.add(identity)
        path = str(path)
        file_stats[path] = (kind, info)
        if info.st_size > 0:
            size_groups[info.st_size].append(path)

    total_files = len(file_stats)

    def hash_groups(groups, cache, partial, initial, status):
        candidates = [paths for paths in groups.values() if len(paths) > 1]
        total = sum(map(len, candidates))
        processed = 0
        matches = defaultdict(list)
        if progress_callback:
            progress_callback(initial * total_files, total_files, status)
        for paths in candidates:
            for path in paths:
                info = file_stats[path][1]
                digest = cache.hash(path, info, partial, calculate_hash)
                if digest:
                    key = (info.st_size, digest) if partial else digest
                    matches[key].append(path)
                processed += 1
                if progress_callback and (processed % 10 == 0 or processed == total):
                    progress_callback((initial + 0.25 * processed / total) * total_files,
                                      total_files, status)
        return matches

    with HashCache(cache_path) as cache:
        partial_matches = hash_groups(size_groups, cache, True, 0.5, "正在计算头部哈希...")
        full_matches = hash_groups(partial_matches, cache, False, 0.75, "正在进行全量校验...")

    if cache_stats is not None:
        cache_stats.update(hits=cache.hits, misses=cache.misses)
    return {digest: paths for digest, paths in full_matches.items() if len(paths) > 1}, file_stats


if __name__ == "__main__":
    # 简单测试逻辑
    test_dir = "./test_folder"
    if not os.path.exists(test_dir):
        os.makedirs(test_dir)
        # 创建一些重复文件用于测试
        with open(os.path.join(test_dir, "file1.txt"), "w") as f: f.write("hello world")
        with open(os.path.join(test_dir, "file2.txt"), "w") as f: f.write("hello world")
        with open(os.path.join(test_dir, "file3.txt"), "w") as f: f.write("different content")
    
    results = find_duplicates(test_dir)
    print(f"找到 {len(results)} 组重复文件:")
    for h, paths in results.items():
        print(f"Hash {h[:8]}: {paths}")
