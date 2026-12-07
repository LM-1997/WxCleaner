# WxCleaner - 微信重复文件清理工具

WxCleaner 是一款专为清理微信接收文件而设计的轻量级、跨平台桌面工具。它能够高效扫描指定目录，通过智能哈希算法快速识别重复文件，并提供可视化的清理界面，帮助用户安全释放磁盘空间。

## ✨ 核心功能

*   **智能三级扫描**: 采用 "文件大小初筛 -> 头部哈希 (Partial Hash) -> 全量哈希 (Full Hash)" 策略，极大降低磁盘 I/O，极速识别重复文件，确保 100% 准确率。
*   **跨平台兼容**: 原生支持 Windows、macOS 与 Linux，针对不同平台自适应界面字体（微软雅黑 / 苹方 / 思源黑体）与原生文件管理器定位。
*   **可视化预览与排序**: 清晰展示重复文件的序号、路径、大小、修改时间与状态，支持点击表头多维度排序，支持右键直接在系统文件管理器中打开文件位置。
*   **智能标记**: 扫描完成后自动标记建议删除的重复项（默认保留路径较短的文件），支持一键全选。
*   **账号与附件筛选**：识别 Windows 微信 3.x 的 `WeChat Files` 和 4.x 的 `xwechat_files`，按账号、附件类型及月份文件夹扫描。
*   **存储看板**：展示当前扫描范围内的冗余件数、冗余字节及各自占比，并按附件类型绘制对比条形图。
*   **清理暂存**：二次确认后，按原相对路径移动至扫描目录下的 `待删除/批次ID`。移动前复核源文件与每组保留文件的完整哈希。
*   **现代化 UI**: 基于 `ttkbootstrap` 构建的现代化扁平界面，美观易用，支持深色/浅色主题。

---

## 🛠️ 技术栈

*   **语言**: Python 3.8+
*   **GUI 框架**: [ttkbootstrap](https://github.com/israel-dryer/ttkbootstrap) (基于 Tkinter)
*   **打包构建**: PyInstaller (Windows `.exe`)

---

## 🚀 快速开始

### 方式一：运行 Windows 可执行文件
在 [Releases](https://github.com/yqxie1991/WxCleaner/releases) 页面下载最新的 `WxCleaner.exe`，双击即可直接运行，无需配置 Python 环境。

### 方式二：源码运行 (Windows / macOS / Linux)

#### 1. 环境要求
确保系统已安装 **Python 3.8** 或更高版本。

> **提示（macOS / Linux 用户）**：
> 部分 Linux 或 Homebrew 安装的 Python 可能未自带 Tkinter，请根据系统安装：
> - **macOS (Homebrew)**: `brew install python-tk`
> - **Ubuntu / Debian**: `sudo apt-get install python3-tk`
> - **Fedora / RHEL**: `sudo dnf install python3-tkinter`
> - **Arch Linux**: `sudo pacman -S tk`

#### 2. 克隆仓库与安装依赖
```bash
git clone https://github.com/yqxie1991/WxCleaner.git
cd WxCleaner

# 推荐创建虚拟环境
python -m venv venv
# Windows 激活:
venv\Scripts\activate
# macOS / Linux 激活:
source venv/bin/activate

# 安装依赖
pip install -r requirements.txt
```

#### 3. 运行程序
```bash
python main.py
```

---

## 📖 使用指南

1. **选择目录和账号**。浏览至 `WeChat Files`、`xwechat_files` 或账号目录。检测到多个账号时，先选择要扫描的账号。普通文件夹也可扫描。
2. **设定范围**。按文件、图片、视频、语音或其他附件筛选。填写 `YYYY-MM` 可只扫描相应的月份目录，留空扫描全部月份。类型依据已识别的微信附件目录，普通文件夹按扩展名分类。
3. **查看结果**。以当前账号及筛选条件下成功读取文件属性的附件总件数、总字节为分母。每组内容相同的文件保留一份，其余计为冗余。指向同一文件的硬链接在统计范围内只计一次。条形图按类型显示总量及冗余量。
4. **移动前确认**。在清单中选择待移动文件，点击「移至待删除」。文件按批次保存原有相对路径，确认后才移动，之后可手动移回原处。移动到同一磁盘下的暂存目录不会释放该磁盘空间。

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
