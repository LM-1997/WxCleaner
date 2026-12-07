import os
import hashlib
from pathlib import Path
from wechat_scope import FILE_TYPES, media_files
from collections import defaultdict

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


def scan_media(scan_path, category=FILE_TYPES[0], month="", progress_callback=None):
    if progress_callback:
        progress_callback(0, 0, "正在统计文件总数...")

    size_groups = defaultdict(list)
    file_stats = {}
    seen = set()
    for path, kind, info in media_files(scan_path, category, month):
        identity = (info.st_dev, info.st_ino)
        if info.st_ino and identity in seen:
            continue
        seen.add(identity)
        path = str(path)
        file_stats[path] = (kind, info)
        if info.st_size > 0:
            size_groups[info.st_size].append(path)

    total_files = len(file_stats)

    # 2. 对大小相同的文件，计算头部哈希 (Partial Hash)
    # 此时进度条可以跳过一部分，或者重新映射。
    # 为了简化，我们假设"筛选"占进度的50%，"哈希"占50%。
    # 或者，我们只在重头戏（计算哈希）时更新剩余的进度。
    
    # 这里我们采用一个简单策略：
    # 第一阶段(Walk)完成后，进度设为 50%
    # 第二阶段(Hash)处理剩下的 50%
    
    potential_duplicates_count = sum(len(paths) for paths in size_groups.values() if len(paths) > 1)
    current_hash_processed = 0
    
    partial_hash_groups = defaultdict(list)
    for size, paths in size_groups.items():
        if len(paths) < 2:
            continue
        for path in paths:
            h = calculate_hash(path, partial=True)
            if h:
                partial_hash_groups[(size, h)].append(path)
            
            current_hash_processed += 1
            if progress_callback and current_hash_processed % 10 == 0:
                 # 映射到 50% - 75% 区间
                 p = 0.5 * total_files + 0.25 * total_files * (current_hash_processed / potential_duplicates_count)
                 progress_callback(p, total_files, "正在计算头部哈希...")

    # 3. 对头部哈希相同的文件，计算全量哈希 (Full Hash)
    potential_full_hash_count = sum(len(paths) for paths in partial_hash_groups.values() if len(paths) > 1)
    current_full_hash_processed = 0
    
    duplicates = defaultdict(list)
    for (size, phash), paths in partial_hash_groups.items():
        if len(paths) < 2:
            continue
        for path in paths:
            h = calculate_hash(path, partial=False)
            if h:
                duplicates[h].append(path)
            
            current_full_hash_processed += 1
            if progress_callback:
                # 映射到 75% - 100% 区间
                p = 0.75 * total_files + 0.25 * total_files * (current_full_hash_processed / potential_full_hash_count)
                progress_callback(p, total_files, "正在进行全量校验...")

    # 4. 过滤掉没有重复的文件
    return {h: paths for h, paths in duplicates.items() if len(paths) > 1}, file_stats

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
