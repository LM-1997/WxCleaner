# WxCleaner - 微信重复文件清理工具

WxCleaner 是一款专为清理微信接收文件而设计的轻量级、跨平台桌面工具。它能够高效扫描指定目录，通过智能哈希算法快速识别重复文件，并提供可视化的清理界面，帮助用户安全释放磁盘空间。

## ✨ 核心功能

*   **智能三级扫描**: 采用 "文件大小初筛 -> 头部哈希 (Partial Hash) -> 全量哈希 (Full Hash)" 策略，极大降低磁盘 I/O，极速识别重复文件，确保 100% 准确率。
*   **跨平台兼容**: 原生支持 Windows、macOS 与 Linux，针对不同平台自适应界面字体（微软雅黑 / 苹方 / 思源黑体）与原生文件管理器定位。
*   **可视化预览与排序**: 清晰展示重复文件的序号、路径、大小、修改时间与状态，支持点击表头多维度排序，支持右键直接在系统文件管理器中打开文件位置。
*   **智能标记**: 扫描完成后自动标记建议删除的重复项（默认保留路径较短的文件），支持一键全选。
*   **账号与附件筛选**：识别 Windows 微信 3.x 的 `WeChat Files` 和 4.x 的 `xwechat_files`，按账号、附件类型及月份文件夹扫描。
*   **跨月查重**：可在选定账号内查找跨月副本，并将本次允许移动的文件限定在指定月份。
*   **存储看板**：用圆环图显示整体和单个附件类型的冗余占比，可另开月度看板比较各月占用。
*   **清理暂存与批次恢复**：确认后按原相对路径移到 `待删除/批次ID`，可通过清理批次恢复。移动前复核源文件与每组保留文件的完整哈希。
*   **扫描记录**：完成的扫描结果保存在本机。重新打开记录可直接查看看板和重复清单。
*   **增量扫描**：复用上次扫描后没有变化的文件哈希，减少重复读取。
*   **现代化 UI**: 基于 `ttkbootstrap` 构建的现代化扁平界面，美观易用，支持深色/浅色主题。

---

## 🛠️ 技术栈

*   **语言**: Python 3.8+
*   **GUI 框架**: [ttkbootstrap](https://github.com/israel-dryer/ttkbootstrap) (基于 Tkinter)
*   **打包构建**: PyInstaller (Windows `.exe`)

---

## 🚀 快速开始

### 源码运行 (Windows / macOS / Linux)

#### 1. 环境要求
确保系统已安装 **Python 3.8** 或更高版本。

> **提示（macOS / Linux 用户）**：
> 部分 Linux 或 Homebrew 安装的 Python 可能未自带 Tkinter，请根据系统安装：
> - **macOS (Homebrew)**: `brew install python-tk`
> - **Ubuntu / Debian**: `sudo apt-get install python3-tk`
> - **Fedora / RHEL**: `sudo dnf install python3-tkinter`
> - **Arch Linux**: `sudo pacman -S tk`

#### 2. 克隆仓库与安装依赖
```powershell
git clone --branch feature/wechat-directory-dashboard https://github.com/LM-1997/WxCleaner.git
cd WxCleaner
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

macOS 和 Linux 使用 `venv/bin/python -m pip install -r requirements.txt` 安装依赖。

#### 3. 运行程序
```powershell
.\venv\Scripts\python.exe main.py
```

macOS 和 Linux 使用 `venv/bin/python main.py` 启动。

---

## 📖 使用指南

1. **扫描**。选择 `WeChat Files`、`xwechat_files` 或账号目录，再选择账号。可开始扫描或在同一页打开历史记录。需要缩小范围时，可设定附件类型和 `YYYY-MM`；启用跨月查重后仅允许移动指定月份的副本。
2. **查看副本**。结果页显示重复占比和清单。可按类型筛选并选择建议项。点「预览并暂存」会列出所选文件及暂存位置，确认后每组至少保留一份。
3. **暂存与恢复**。清理完成后自动进入这个页面并选中本次批次。点「打开批次文件目录」可查看 `账号目录/待删除/批次ID/files/`，其中保留了原相对路径。也可选历史批次，查看待恢复文件并点「恢复本批次」。原位置有文件时跳过该项，暂存副本继续保留。同盘暂存仍占用磁盘空间。

要找之前暂存的文件，先在「扫描」页选回当时的目录和账号，再进入「暂存与恢复」。旧版没有恢复清单的批次也可以打开目录，按原相对路径手动恢复。

### 微信附件类型如何判定

识别为微信账号后，按附件目录归类。例如，`FileStorage/File` 和 `msg/file` 中的条目属于「文件」，即使它们的扩展名是 `.jpg`。会话附件目录中的 `Image` 或 `Img` 条目属于「图片」，包括以 `.dat` 保存的图片。普通文件夹按扩展名归类。

| 类型 | 微信附件目录名称 |
| --- | --- |
| 文件 | `File` |
| 图片 | `Image`、`Img` |
| 视频 | `Video` |
| 语音 | `Audio`、`Voice` |

支持 `FileStorage/MsgAttach/<会话>/<类型>/<月份>` 和 `msg/attach/<会话>/<月份>/<类型>` 两种会话附件布局。数据库和未识别的微信目录不进入附件清理范围。

---

## 📦 打包构建 (Windows EXE)

如果您想自行打包生成单文件可执行程序：

```bash
pip install pyinstaller
pyinstaller WxCleaner.spec
```
打包完成后，单文件 `WxCleaner.exe` 将输出在 `dist/` 目录下。

---

## ⚠️ 免责声明

本工具旨在帮助用户管理和清理冗余文件，移动前请核对文件内容与重要程度。作者不对因误操作或第三方软件冲突导致的任何数据丢失承担责任。

---

## 📄 许可证

本项目采用 [MIT 许可证](LICENSE)。
