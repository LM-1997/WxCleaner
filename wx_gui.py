import tkinter as tk
from tkinter import filedialog, messagebox
import ttkbootstrap as ttk
from ttkbootstrap.constants import *
import threading
import os
import sqlite3
import sys
import time
from pathlib import Path
from cleanup_batches import create_batch, list_batches, restore_batch
from scanner import calculate_hash, scan_media
from scan_history import invalidate_scans, list_scans, load_scan, save_scan
from wechat_scope import MONTH, FILE_TYPES, QUARANTINE, discover_accounts, is_link, month_for
from platform_utils import (
    get_platform_font,
    open_in_file_manager,
    get_default_wechat_path,
    should_load_ico,
)

def resource_path(relative_path):
    """ 获取资源绝对路径，适配 PyInstaller 打包后的路径与开发路径 """
    if hasattr(sys, '_MEIPASS'):
        return os.path.join(sys._MEIPASS, relative_path)
    return os.path.join(os.path.abspath("."), relative_path)

class WxCleanerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("WxCleaner - 微信重复文件清理工具")
        self.root.geometry("1100x800")
        
        # 跨平台字体配置
        self.ui_font_normal = get_platform_font(is_bold=False, size=10)
        self.ui_font_bold = get_platform_font(is_bold=True, size=10)
        
        # 设置窗口图标 (仅在 Windows 原生支持时加载)
        if should_load_ico():
            try:
                icon_file = resource_path("icon.ico")
                if os.path.exists(icon_file):
                    self.root.iconbitmap(icon_file)
            except Exception as e:
                print(f"图标加载失败: {e}")
        
        # 设置全局字体大小
        self.root.option_add("*Font", self.ui_font_normal)
        
        # 针对特定的 Treeview 设置样式
        style = ttk.Style()
        style.configure("Treeview", font=self.ui_font_normal, rowheight=30)
        style.configure("Treeview.Heading", font=get_platform_font(is_bold=True, size=11))
        
        self.scan_path = tk.StringVar()
        # 自动探测并预填默认微信路径（若目录存在）
        default_path = get_default_wechat_path()
        if default_path and os.path.exists(default_path):
            self.scan_path.set(default_path)
            
        self.duplicates = {} # {hash: [paths]}
        
        self.file_stats = {}
        self.accounts = {}
        self.account_error = None
        self.rows = {}
        self.marks = {}
        self.snapshot_stale = False
        self.snapshot_time = ""
        self.busy = False
        self.full_account = False
        self.scan_month = ""
        self.cache_stats = {}
        self.scan_settings = None
        self.setup_ui()
        self.scan_path.trace_add("write", self.refresh_accounts)
        self.refresh_accounts()

    def setup_ui(self):
        main_frame = ttk.Frame(self.root, padding="15")
        main_frame.pack(fill=BOTH, expand=YES)
        
        self.tabs = ttk.Notebook(main_frame)
        self.tabs.pack(fill=BOTH, expand=YES)
        self.scan_page, self.results_page, self.staging_page = (
            ttk.Frame(self.tabs, padding=16) for _ in range(3)
        )
        for page, title in ((self.scan_page, "1  扫描"), (self.results_page, "2  查看副本"),
                            (self.staging_page, "3  暂存与恢复")):
            self.tabs.add(page, text=title)
        self.tabs.tab(self.results_page, state="disabled")
        self.build_staging_page(self.staging_page)
        self.tabs.bind("<<NotebookTabChanged>>", self.on_page_change)

        top_frame = ttk.Labelframe(self.scan_page, text="微信数据目录", padding=12)
        top_frame.pack(fill=X, pady=(0, 10))
        self.entry = ttk.Entry(top_frame, textvariable=self.scan_path, font=self.ui_font_normal)
        self.entry.pack(side=LEFT, fill=X, expand=YES)
        self.folder_button = ttk.Button(top_frame, text="选择目录", command=self.browse_folder)
        self.folder_button.pack(side=LEFT, padx=(8, 0))

        identity = ttk.Frame(self.scan_page)
        identity.pack(fill=X, pady=(0, 12))
        ttk.Label(identity, text="微信账号").pack(side=LEFT)
        self.account_box = ttk.Combobox(identity, state="readonly", width=32)
        self.account_box.pack(side=LEFT, padx=8)
        self.account_box.bind("<<ComboboxSelected>>", self.refresh_scan_history)
        self.account_label = ttk.Label(identity, bootstyle="secondary")
        self.account_label.pack(side=LEFT, padx=8)

        filters = ttk.Labelframe(self.scan_page, text="扫描范围", padding=12)
        filters.pack(fill=X, pady=(0, 12))
        ttk.Label(filters, text="附件类型").grid(row=0, column=0, sticky=W)
        self.category_box = ttk.Combobox(filters, state="readonly", values=FILE_TYPES, width=12)
        self.category_box.current(0)
        self.category_box.grid(row=0, column=1, padx=(8, 20), sticky=W)
        ttk.Label(filters, text="月份").grid(row=0, column=2, sticky=W)
        self.month = ttk.Entry(filters, width=12)
        self.month.grid(row=0, column=3, padx=8, sticky=W)
        ttk.Label(filters, text="YYYY-MM，留空扫描全部").grid(row=0, column=4, sticky=W)
        self.cross_month = tk.BooleanVar()
        ttk.Checkbutton(filters, text="跨月比较，在结果中只允许暂存指定月份",
                        variable=self.cross_month).grid(row=1, column=0, columnspan=5, sticky=W, pady=(8, 0))
        self.scan_button = ttk.Button(self.scan_page, text="开始新扫描", command=self.start_scan_thread,
                                      bootstyle="primary")
        self.scan_button.pack(anchor=W, pady=(0, 12))
        self.setup_scan_history()

        dashboard = ttk.Labelframe(self.results_page, text="存储看板", padding=10)
        dashboard.pack(fill=X, pady=(0, 10))
        self.dashboard_text = ttk.Label(dashboard, text="扫描完成后显示当前范围的统计")
        self.dashboard_text.pack(anchor=W)
        self.dashboard_totals = {}
        controls = ttk.Frame(dashboard)
        controls.pack(fill=X, pady=(6, 2))
        ttk.Label(controls, text="圆环图范围").pack(side=LEFT)
        self.chart_type = ttk.Combobox(controls, state="readonly", values=FILE_TYPES, width=14)
        self.chart_type.set(FILE_TYPES[0])
        self.chart_type.pack(side=LEFT, padx=6)
        ttk.Button(controls, text="月度看板", command=self.show_monthly).pack(side=RIGHT)
        self.chart_type.bind("<<ComboboxSelected>>", self.render_dashboard)
        self.chart = tk.Canvas(dashboard, height=120, highlightthickness=0, background=ttk.Style().colors.bg)
        self.chart.pack(fill=X)
        self.chart.bind("<Configure>", self.render_dashboard)
        
        # --- 中间列表区域 ---
        list_frame = ttk.Labelframe(self.results_page, text="重复副本", padding="10")
        list_frame.pack(fill=BOTH, expand=YES)
        cleanup_filters = ttk.Frame(list_frame)
        cleanup_filters.pack(fill=X, pady=(0, 6))
        ttk.Label(cleanup_filters, text="清理类型").pack(side=LEFT)
        self.cleanup_type = ttk.Combobox(cleanup_filters, state="readonly", values=FILE_TYPES, width=14)
        self.cleanup_type.current(0)
        self.cleanup_type.pack(side=LEFT, padx=8)
        self.cleanup_type.bind("<<ComboboxSelected>>", self.render_rows)
        
        # 滚动条容器
        tree_scroll = ttk.Scrollbar(list_frame, bootstyle="round")
        tree_scroll.pack(side=RIGHT, fill=Y)
        
        # 列定义
        columns = ("num", "path", "size", "mtime", "status", "kind")
        self.tree = ttk.Treeview(
            list_frame, 
            columns=columns, 
            show="headings", 
            selectmode="extended",
            bootstyle="info",
            yscrollcommand=tree_scroll.set
        )
        tree_scroll.config(command=self.tree.yview)
        
        # 列标题设置
        self.tree.heading("num", text="重复组", anchor=CENTER, command=lambda: self.sort_column("num", False))
        self.tree.heading("path", text="文件路径", command=lambda: self.sort_column("path", False))
        self.tree.heading("size", text="大小", command=lambda: self.sort_column("size", False))
        self.tree.heading("mtime", text="修改时间", command=lambda: self.sort_column("mtime", False))
        self.tree.heading("status", text="状态", command=lambda: self.sort_column("status", False))
        self.tree.heading("kind", text="目录类型", command=lambda: self.sort_column("kind", False))
        
        # 列宽设置
        self.tree.column("num", width=70, anchor=CENTER, stretch=False)
        self.tree.column("path", width=450, anchor=W)
        self.tree.column("size", width=120, anchor=E)
        self.tree.column("mtime", width=180, anchor=CENTER)
        self.tree.column("status", width=100, anchor=CENTER)
        self.tree.column("kind", width=90, anchor=CENTER, stretch=False)
        
        self.tree.pack(fill=BOTH, expand=YES)
        
        # 绑定选择事件
        self.tree.bind("<<TreeviewSelect>>", self.on_tree_select)
        
        # 右键菜单
        self.menu = tk.Menu(self.root, tearoff=0)
        self.menu.add_command(label="打开文件位置", command=self.open_file_location)
        self.menu.add_separator()
        self.menu.add_command(label="保留此文件 (设为绿色)", command=self.unmark_item)
        self.menu.add_command(label="标记待清理 (设为红色)", command=self.mark_item)
        self.tree.bind("<Button-3>", self.show_menu)
        
        # --- 底部操作栏 ---
        bottom_frame = ttk.Frame(main_frame, padding="10")
        bottom_frame.pack(fill=X, pady=(10, 0))
        
        # 进度条
        self.progress = ttk.Progressbar(bottom_frame, orient=HORIZONTAL, mode='determinate', bootstyle="success-striped")
        self.progress.pack(fill=X, pady=(0, 10))
        
        # 状态与统计信息栏
        info_frame = ttk.Frame(bottom_frame)
        info_frame.pack(fill=X)
        
        self.status_label = ttk.Label(info_frame, text="准备就绪", bootstyle="secondary", font=self.ui_font_normal)
        self.status_label.pack(side=LEFT)
        
        result_actions = ttk.Frame(self.results_page, padding=(0, 10, 0, 0))
        result_actions.pack(fill=X)
        self.results_destination = ttk.Label(self.results_page, bootstyle="secondary", wraplength=1000)
        self.results_destination.pack(fill=X, pady=(6, 0))
        self.selection_label = ttk.Label(result_actions, text="", bootstyle="danger", font=self.ui_font_bold)
        self.selection_label.pack(side=LEFT, padx=20)
        
        # 按钮
        btn_frame = ttk.Frame(result_actions)
        btn_frame.pack(side=RIGHT)
        
        ttk.Button(btn_frame, text="选择建议暂存项", command=self.select_all_duplicates, bootstyle="warning-outline").pack(side=LEFT, padx=5)
        ttk.Button(btn_frame, text="预览并暂存", command=self.delete_selected, bootstyle="danger").pack(side=LEFT, padx=5)

    def show_page(self, page):
        self.tabs.select({"scan": self.scan_page, "results": self.results_page,
                          "staging": self.staging_page}[page])

    def on_page_change(self, _event=None):
        if self.tabs.select() == str(self.staging_page):
            self.refresh_staging_page()
        elif self.tabs.select() == str(self.scan_page):
            self.refresh_scan_history()

    def browse_folder(self):
        path = filedialog.askdirectory()
        if path:
            self.scan_path.set(path)

    def refresh_accounts(self, *_):
        path = self.scan_path.get().strip()
        self.account_error = None
        try:
            self.accounts = discover_accounts(path) if path and Path(path).is_dir() else {}
        except OSError as error:
            self.accounts = {}
            self.account_error = str(error)
        ordinary = "普通文件夹"
        if path and not self.accounts and not self.account_error:
            root = Path(path)
            containers = ("wechat files", "xwechat_files")
            if root.name.lower() in containers or any((root / name).is_dir() for name in containers):
                self.account_error = "未找到可识别的微信账号，请选择账号目录或检查目录权限"
        choices = list(self.accounts) or ([ordinary] if not self.account_error else [])
        self.account_box.configure(values=choices)
        self.account_box.set(ordinary if choices == [ordinary] else "")
        if len(self.accounts) == 1:
            self.account_box.current(0)
        self.refresh_scan_history()

    def set_busy(self, busy):
        self.busy = busy
        self.scan_button.configure(state="disabled" if busy else "normal")
        self.folder_button.configure(state="disabled" if busy else "normal")
        self.entry.configure(state="disabled" if busy else "normal")
        self.account_box.configure(state="disabled" if busy else "readonly")
        self.history_open.configure(state="disabled" if busy or not self.scan_records else "normal")

    def current_settings(self):
        return (self.scan_path.get().strip(), self.account_box.get(),
                self.category_box.get(), self.month.get().strip(), self.cross_month.get())

    def clear_results(self):
        self.duplicates.clear()
        self.file_stats.clear()
        self.rows.clear()
        self.marks.clear()
        self.tree.delete(*self.tree.get_children())
        self.selection_label.config(text="")

    def is_target(self, path):
        return not self.full_account or month_for(path, self.scanned_path) == self.scan_month

    def ordered_paths(self, paths):
        return sorted(paths, key=lambda path: (self.full_account and self.is_target(path),
                                               len(path), path))

    def start_scan_thread(self):
        if self.busy:
            return
        path = Path(self.scan_path.get().strip()).absolute()
        month = self.month.get().strip()
        if not self.scan_path.get().strip() or not path.is_dir():
            messagebox.showwarning("扫描设置", "请选择有效的文件夹")
            return
        try:
            if is_link(path):
                messagebox.showwarning("扫描设置", "请选择实际目录")
                return
        except OSError as error:
            messagebox.showwarning("扫描设置", str(error))
            return
        if self.account_error:
            messagebox.showwarning("扫描设置", self.account_error)
            return
        account = self.account_box.get()
        if self.accounts and account not in self.accounts:
            messagebox.showwarning("扫描设置", "请先选择微信账号")
            return
        if month and not MONTH.fullmatch(month):
            messagebox.showwarning("扫描设置", "日期文件夹应使用 YYYY-MM 格式")
            return
        if self.cross_month.get() and (not month or not self.accounts):
            messagebox.showwarning("扫描设置", "跨月查重需要选择微信账号并填写目标月份")
            return
        self.scanned_path = Path(self.accounts.get(account, path)).absolute()
        self.scan_settings = self.current_settings()
        self.full_account = self.cross_month.get()
        self.snapshot_stale = False
        self.snapshot_time = ""
        self.cleanup_type.current(0)
        self.scan_month = month
        self.scope_label = f"{account} / {self.category_box.get()} / {month or '全部月份'}"
        if self.full_account:
            self.scope_label = f"{account} / {self.category_box.get()} / 全账号扫描，仅移动 {month}"
        self.set_busy(True)
        self.tabs.tab(self.results_page, state="disabled")
        self.clear_results()
        self.dashboard_text.config(text="正在扫描…")
        self.draw_dashboard()
        self.progress["value"] = 0
        threading.Thread(
            target=self.run_scan,
            args=(self.scanned_path, self.category_box.get(), month, self.full_account),
            daemon=True,
        ).start()

    def run_scan(self, path, category, month, full_account):
        def progress_callback(current, total, status_text):
            def update():
                self.status_label.config(text=status_text)
                self.progress["value"] = current / total * 100 if total else 0
            self.root.after(0, update)

        try:
            cache_stats = {}
            duplicates, file_stats = scan_media(
                path, category, month, progress_callback, all_months=full_account,
                cache_stats=cache_stats,
            )
        except Exception as error:
            def failed(reason=str(error)):
                self.set_busy(False)
                self.status_label.config(text="扫描失败", bootstyle="danger")
                self.dashboard_text.config(text="扫描失败")
                messagebox.showerror("扫描失败", reason)
            self.root.after(0, failed)
            return

        history_error = None
        try:
            save_scan(path, category, month, full_account, duplicates, file_stats)
        except (OSError, sqlite3.Error, ValueError) as error:
            history_error = str(error)

        def finished():
            self.duplicates = duplicates
            self.file_stats = file_stats
            self.cache_stats = cache_stats
            self.set_busy(False)
            self.update_results()
            self.refresh_scan_history()
            self.tabs.tab(self.results_page, state="normal")
            self.show_page("results")
            if history_error:
                messagebox.showwarning("扫描记录保存失败", history_error)

        self.root.after(0, finished)

    def setup_scan_history(self):
        area = ttk.Labelframe(self.scan_page, text="最近的扫描记录", padding=12)
        area.pack(fill=BOTH, expand=YES)
        self.history_status = ttk.Label(area, bootstyle="secondary")
        self.history_status.pack(anchor=W, pady=(0, 6))
        table_frame = ttk.Frame(area)
        table_frame.pack(fill=BOTH, expand=YES)
        self.history_table = ttk.Treeview(table_frame, columns=("time", "type", "scope", "count", "state"),
                                          show="headings", selectmode="browse", height=5)
        for column, title, width in (("time", "扫描时间", 200), ("type", "附件", 90),
                                      ("scope", "扫描范围", 190), ("count", "文件数", 80),
                                      ("state", "记录状态", 100)):
            self.history_table.heading(column, text=title)
            self.history_table.column(column, width=width)
        scroll = ttk.Scrollbar(table_frame, command=self.history_table.yview)
        scroll.pack(side=RIGHT, fill=Y)
        self.history_table.configure(yscrollcommand=scroll.set)
        self.history_table.pack(fill=BOTH, expand=YES)
        self.history_table.bind("<Double-1>", self.open_scan_record)
        self.history_open = ttk.Button(area, text="打开选中记录", command=self.open_scan_record)
        self.history_open.pack(anchor=E, pady=(8, 0))
        self.scan_records = []

    def selected_directory(self):
        path, account, *_ = self.current_settings()
        if not path or not Path(path).is_dir() or self.account_error or not account:
            return None
        if self.accounts and account not in self.accounts:
            return None
        return Path(self.accounts.get(account, path)).absolute()

    def refresh_scan_history(self, _event=None):
        directory = self.selected_directory()
        self.account_label.config(text=self.account_error or (
            "请先选择微信账号" if self.accounts and not directory else ""
        ))
        self.history_table.delete(*self.history_table.get_children())
        self.scan_records = []
        if directory:
            try:
                self.scan_records = list_scans(directory)
                detail = "可直接打开记录，无需重扫" if self.scan_records else "该目录尚无扫描记录"
            except (OSError, sqlite3.Error, ValueError) as error:
                detail = f"读取记录失败：{error}"
        else:
            detail = "选择目录和账号后显示扫描记录"
        self.history_status.configure(text=detail)
        for index, record in enumerate(self.scan_records):
            scope = (f"全账号，仅暂存 {record.month}" if record.full_account
                     else record.month or "全部月份")
            self.history_table.insert("", END, iid=str(index), values=(
                record.created_at, record.category, scope, record.file_count,
                "仅供查看" if record.stale else "可打开",
            ))
        if self.scan_records:
            self.history_table.selection_set("0")
        self.history_open.configure(state="normal" if self.scan_records and not self.busy else "disabled")

    def open_scan_record(self, _event=None):
        selected = self.history_table.selection()
        directory = self.selected_directory()
        if self.busy or not selected or directory is None:
            return
        record = self.scan_records[int(selected[0])]
        try:
            duplicates, file_stats = load_scan(directory, record.id)
        except (OSError, sqlite3.Error, ValueError) as error:
            messagebox.showerror("打开扫描记录", str(error))
            return
        self.clear_results()
        self.scanned_path = directory
        self.category_box.set(record.category)
        self.month.delete(0, END)
        self.month.insert(0, record.month)
        self.cross_month.set(record.full_account)
        self.scan_settings = self.current_settings()
        self.full_account = record.full_account
        self.scan_month = record.month
        self.snapshot_time = str(record.created_at)
        self.snapshot_stale = record.stale
        self.cleanup_type.current(0)
        self.cache_stats = {}
        scope = (f"全账号扫描，仅暂存 {record.month}" if record.full_account
                 else record.month or "全部月份")
        self.scope_label = f"{self.account_box.get()} / {record.category} / {scope}"
        self.duplicates, self.file_stats = duplicates, file_stats
        self.update_results()
        self.tabs.tab(self.results_page, state="normal")
        self.show_page("results")

    @staticmethod
    def format_size(size):
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if size < 1024 or unit == "TB":
                return f"{size:.2f} {unit}"
            size /= 1024

    def show_monthly(self):
        if self.busy or not self.file_stats:
            messagebox.showinfo("月度看板", "请先完成扫描")
            return
        monthly = {}
        for path, (_, info) in self.file_stats.items():
            month = month_for(path, self.scanned_path) or "无月份"
            monthly.setdefault(month, [0, 0, 0])
            monthly[month][0] += 1
            monthly[month][1] += info.st_size
        for paths in self.duplicates.values():
            for path in paths[1:]:
                month = month_for(path, self.scanned_path) or "无月份"
                monthly[month][2] += self.file_stats[path][1].st_size

        window = self.result_window("月度看板", self.scope_label, "900x550")
        ttk.Label(window, text="橙色为冗余量，蓝色为总量").pack(anchor=W)
        order = ttk.Combobox(window, state="readonly", values=("按月份", "按总量", "按冗余量"))
        order.current(0)
        order.pack(anchor=W, pady=6)
        frame = ttk.Frame(window)
        frame.pack(fill=BOTH, expand=True)
        chart = tk.Canvas(frame, highlightthickness=0, background=ttk.Style().colors.bg)
        scrollbar = ttk.Scrollbar(frame, orient=VERTICAL, command=chart.yview)
        scrollbar.pack(side=RIGHT, fill=Y)
        chart.configure(yscrollcommand=scrollbar.set)
        chart.pack(side=LEFT, fill=BOTH, expand=True)

        def draw(_event=None):
            chart.delete("all")
            order_index = order.current()
            if order_index == 0:
                rows = sorted(monthly, key=lambda month: (month == "无月份", month))
            else:
                rows = sorted(monthly, key=lambda month: (-monthly[month][order_index], month))
            maximum = max(data[1] for data in monthly.values()) or 1
            bar_width = max(1, chart.winfo_width() - 335)
            colors = ttk.Style().colors
            for index, month in enumerate(rows):
                count, total, redundant = monthly[month]
                y = index * 30 + 10
                chart.create_text(0, y + 7, text=month, anchor=W, fill=colors.fg)
                for size, color in ((total, colors.info), (redundant, colors.warning)):
                    if size:
                        chart.create_rectangle(85, y, 85 + bar_width * size / maximum,
                                               y + 15, fill=color, width=0)
                label = f"{count:,} 件 · {self.format_size(redundant)} / {self.format_size(total)}"
                chart.create_text(95 + bar_width, y + 7, text=label, anchor=W, fill=colors.fg)
            chart.configure(scrollregion=(0, 0, chart.winfo_width(), len(rows) * 30 + 12))

        order.bind("<<ComboboxSelected>>", draw)
        chart.bind("<Configure>", draw)

    def result_window(self, title, scope, geometry):
        window = tk.Toplevel(self.root)
        window.title(title)
        window.geometry(geometry)
        window.transient(self.root)
        content = ttk.Frame(window, padding=12)
        content.pack(fill=BOTH, expand=True)
        ttk.Label(content, text=scope).pack(anchor=W, pady=(0, 8))
        return content

    def build_staging_page(self, parent):
        content = ttk.Frame(parent, padding=12)
        content.pack(fill=BOTH, expand=True)
        self.staging_path = tk.StringVar()
        self.batch_path = tk.StringVar()
        self.staging_status = tk.StringVar()
        self.staging_batches = {}
        self.staging_last = None

        folders = ttk.Frame(content)
        folders.pack(fill=X)
        ttk.Label(folders, text="暂存位置").pack(side=LEFT)
        ttk.Entry(folders, textvariable=self.staging_path, state="readonly").pack(
            side=LEFT, fill=X, expand=True, padx=8)
        ttk.Button(folders, text="打开暂存根目录", command=self.open_staging_root).pack(side=LEFT)
        batch_list = ttk.Frame(content)
        batch_list.pack(fill=X, pady=(10, 6))
        self.staging_rows = ttk.Treeview(batch_list, columns=("date", "batch", "count"),
                                         show="headings", height=6, selectmode="browse")
        for column, title, width in (("date", "暂存时间", 180), ("batch", "批次", 280),
                                     ("count", "待恢复", 120)):
            self.staging_rows.heading(column, text=title)
            self.staging_rows.column(column, width=width)
        rows_scroll = ttk.Scrollbar(batch_list, command=self.staging_rows.yview)
        rows_scroll.pack(side=RIGHT, fill=Y)
        self.staging_rows.configure(yscrollcommand=rows_scroll.set)
        self.staging_rows.pack(side=LEFT, fill=X, expand=True)
        self.staging_rows.bind("<<TreeviewSelect>>", self.show_staging_selection)

        batch_folder = ttk.Frame(content)
        batch_folder.pack(fill=X)
        ttk.Label(batch_folder, text="批次文件目录").pack(side=LEFT)
        ttk.Entry(batch_folder, textvariable=self.batch_path, state="readonly").pack(
            side=LEFT, fill=X, expand=True, padx=8)
        ttk.Button(batch_folder, text="打开批次文件目录", command=self.open_staging_batch).pack(side=LEFT)

        files = ttk.Frame(content)
        files.pack(fill=BOTH, expand=True, pady=8)
        self.staging_files = ttk.Treeview(files, columns=("relative",), show="headings",
                                          selectmode="none")
        self.staging_files.heading("relative", text="待恢复文件的原相对路径")
        scroll = ttk.Scrollbar(files, command=self.staging_files.yview)
        scroll.pack(side=RIGHT, fill=Y)
        self.staging_files.configure(yscrollcommand=scroll.set)
        self.staging_files.pack(side=LEFT, fill=BOTH, expand=True)
        actions = ttk.Frame(content)
        actions.pack(fill=X)
        ttk.Label(actions, textvariable=self.staging_status, wraplength=680).pack(side=LEFT)
        self.restore_button = ttk.Button(actions, text="恢复本批次", command=self.restore_staging_batch)
        self.restore_button.pack(side=RIGHT)

    def show_batches(self):
        self.tabs.select(self.staging_page)
        self.refresh_staging_page()

    def refresh_staging_page(self):
        root = self.selected_directory()
        self.staging_rows.delete(*self.staging_rows.get_children())
        self.staging_batches.clear()
        self.staging_path.set("")
        if root is None:
            self.staging_status.set("请在扫描页选择数据目录和账号。")
            self.show_staging_selection()
            return
        directory = root / QUARANTINE
        self.staging_path.set(str(directory))
        try:
            batches = list_batches(root)
            self.staging_batches.update({str(batch.directory): batch for batch in batches})
            if directory.is_dir():
                for entry in sorted(directory.iterdir()):
                    if entry.is_dir() and not is_link(entry):
                        self.staging_batches.setdefault(str(entry), None)
        except OSError as error:
            self.staging_status.set(str(error))
        else:
            self.staging_status.set("选择批次可打开文件目录或恢复。" if self.staging_batches
                                    else "这个账号还没有暂存批次。")
        for key, batch in self.staging_batches.items():
            values = ((batch.created_at, batch.directory.name, batch.available_count)
                      if batch else ("旧批次", Path(key).name, "手动恢复"))
            self.staging_rows.insert("", END, iid=key, values=values)
        if self.staging_batches:
            first = (self.staging_last if self.staging_last in self.staging_batches
                     else next(iter(self.staging_batches)))
            self.staging_rows.selection_set(first)
        self.show_staging_selection()

    def show_staging_selection(self, _event=None):
        selection = self.staging_rows.selection()
        self.staging_files.delete(*self.staging_files.get_children())
        self.batch_path.set("")
        self.restore_button.configure(state="disabled")
        if not selection:
            return
        key = selection[0]
        batch = self.staging_batches[key]
        self.batch_path.set(str(batch.directory / "files") if batch else key)
        if batch:
            pending = [relative for relative in batch.files
                       if batch.destination(batch.root / relative).is_file()]
            self.staging_status.set(f"本批次还有 {len(pending)} 件文件可恢复。")
            for relative in pending:
                self.staging_files.insert("", END, values=(str(relative),))
            if pending and not self.busy:
                self.restore_button.configure(state="normal")
        else:
            self.staging_status.set("旧批次没有恢复清单。打开目录后按原相对路径手动恢复。")

    def open_staging_root(self):
        self.open_staging_folder(self.staging_path.get())

    def open_staging_batch(self):
        self.open_staging_folder(self.batch_path.get())

    def open_staging_folder(self, value):
        try:
            if not value or not Path(value).is_dir() or is_link(Path(value)):
                messagebox.showinfo("打开目录", "该暂存目录尚不可用。")
                return
            open_in_file_manager(value)
        except OSError as error:
            messagebox.showerror("打开目录", str(error))

    def restore_staging_batch(self):
        selection = self.staging_rows.selection()
        if self.busy or not selection:
            return
        batch = self.staging_batches[selection[0]]
        if not batch or not batch.available_count:
            return
        if not messagebox.askyesno("恢复本批次",
                                   f"将 {batch.available_count} 件文件移回原位置？\n"
                                   f"{batch.root}\n\n原位置已有文件时会跳过该项。"):
            return
        self.set_busy(True)
        self.restore_button.configure(state="disabled")

        def worker():
            try:
                count, errors = restore_batch(batch)
            except OSError as error:
                count, errors = 0, [str(error)]
            if count:
                try:
                    invalidate_scans(batch.root)
                except (OSError, sqlite3.Error, ValueError) as error:
                    errors.append(f"扫描记录更新失败：{error}")

            def finished():
                self.set_busy(False)
                if count and self.scan_settings is not None and self.scanned_path == batch.root:
                    self.clear_results()
                    self.draw_dashboard()
                    self.status_label.config(text="文件已恢复，请重新扫描")
                    self.progress["value"] = 0
                self.refresh_staging_page()
                report = f"已恢复 {count} 件文件。"
                self.staging_status.set(report)
                if errors:
                    messagebox.showwarning("恢复结果", report + "\n" + "\n".join(errors[:8]))

            self.root.after(0, finished)

        threading.Thread(target=worker, daemon=True).start()

    def draw_dashboard(self):
        self.dashboard_totals = {kind: [0, 0, 0, 0] for kind in FILE_TYPES[1:]}
        for kind, info in self.file_stats.values():
            counts = self.dashboard_totals[kind]
            counts[0] += info.st_size
            counts[1] += 1
        for paths in self.duplicates.values():
            for path in self.ordered_paths(paths)[1:]:
                kind, info = self.file_stats[path]
                counts = self.dashboard_totals[kind]
                counts[2] += info.st_size
                counts[3] += 1
        self.dashboard_totals[FILE_TYPES[0]] = tuple(map(sum, zip(*self.dashboard_totals.values())))
        if self.file_stats:
            total, count, extra, extra_count = self.dashboard_totals[FILE_TYPES[0]]
            self.dashboard_text.config(text=(
                f"{self.scope_label} · 总冗余 "
                f"{self.format_size(extra)} / {self.format_size(total)}（{extra / total if total else 0:.1%}）"
                f" · {extra_count:,} / {count:,} 件（{extra_count / count:.1%}）"
            ))
        self.render_dashboard()

    def render_dashboard(self, _event=None):
        self.chart.delete("all")
        if not self.file_stats:
            return
        kind = self.chart_type.get()
        total, count, extra, extra_count = self.dashboard_totals.get(kind, (0, 0, 0, 0))
        ratio = extra / total if total else 0
        colors = ttk.Style().colors
        self.chart.configure(background=colors.bg)
        outer = (6, 6, 112, 112)
        self.chart.create_oval(*outer, fill=colors.info if count else colors.border, outline="")
        if ratio >= 1:
            self.chart.create_oval(*outer, fill=colors.warning, outline="")
        elif ratio > 0:
            self.chart.create_arc(*outer, start=90, extent=-360 * ratio, fill=colors.warning, outline="")
        self.chart.create_oval(24, 24, 94, 94, fill=colors.bg, outline="")
        self.chart.create_text(59, 59, text=f"{ratio:.1%}" if total else "—",
                               fill=colors.fg, font=self.ui_font_bold)
        self.chart.create_text(132, 26, text=f"{kind} · 按字节计算冗余比例", anchor=W,
                               fill=colors.fg, font=self.ui_font_bold)
        self.chart.create_text(132, 51, text=f"冗余空间  {self.format_size(extra)} / {self.format_size(total)}",
                               anchor=W, fill=colors.fg)
        count_ratio = f"{extra_count / count:.1%}" if count else "—"
        self.chart.create_text(132, 74, text=f"冗余文件  {extra_count:,} / {count:,} 件（{count_ratio}）",
                               anchor=W, fill=colors.fg)
        self.chart.create_rectangle(132, 93, 144, 105, fill=colors.warning, outline="")
        self.chart.create_text(150, 99, text="冗余", anchor=W, fill=colors.fg)
        self.chart.create_rectangle(201, 93, 213, 105, fill=colors.info, outline="")
        self.chart.create_text(219, 99, text="保留", anchor=W, fill=colors.fg)

    def update_results(self):
        self.progress["value"] = 100
        self.results_destination.configure(text=f"暂存位置：{self.scanned_path / QUARANTINE}")
        for paths in self.duplicates.values():
            paths[:] = self.ordered_paths(paths)
        self.render_rows()
        self.draw_dashboard()
        if not self.file_stats:
            self.dashboard_text.config(text=f"{self.scope_label} · 没有符合条件的文件")
        if self.snapshot_time:
            state = " · 仅供查看" if self.snapshot_stale else ""
            message = f"扫描记录 {self.snapshot_time}{state}"
        else:
            hits = self.cache_stats.get("hits", 0)
            misses = self.cache_stats.get("misses", 0)
            message = f"完成 · {len(self.duplicates)} 组 · 缓存命中 {hits} · 新计算 {misses}"
        self.status_label.config(text=message, bootstyle="success")

    def render_rows(self, _event=None):
        self.tree.delete(*self.tree.get_children())
        self.rows.clear()
        self.tree.tag_configure("duplicate", foreground="#e74c3c")
        self.tree.tag_configure("original", foreground="#27ae60")
        category = self.cleanup_type.get()
        for group_number, (digest, paths) in enumerate(self.duplicates.items(), 1):
            if self.full_account and not any(self.is_target(path) for path in paths):
                continue
            keeper = next((path for path in paths if category not in (FILE_TYPES[0], self.file_stats[path][0])),
                          paths[0])
            for path in paths:
                kind, info = self.file_stats[path]
                if category not in (FILE_TYPES[0], kind):
                    continue
                status = self.marks.get(path, "保留" if path == keeper else "重复")
                if not self.is_target(path):
                    status = "月外保留"
                tags = ("duplicate",) if status == "重复" else ("original",)
                mtime = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(info.st_mtime))
                item = self.tree.insert("", END, values=(
                    group_number, path, self.format_size(info.st_size), mtime, status, kind,
                ), tags=tags)
                self.rows[item] = (digest, path)
        self.on_tree_select(None)

    def on_tree_select(self, event):
        paths = [self.rows[item][1] for item in self.tree.selection() if item in self.rows]
        size = sum(self.file_stats[path][1].st_size for path in paths)
        self.selection_label.config(text=f"已选 {len(paths)} 件 · {self.format_size(size)}" if paths else "")

    def show_menu(self, event):
        item = self.tree.identify_row(event.y)
        if item:
            if item not in self.tree.selection():
                self.tree.selection_set(item)
            self.menu.post(event.x_root, event.y_root)

    def open_file_location(self):
        selected = self.tree.selection()
        if not selected: return
        path = self.tree.item(selected[0])['values'][1]
        try:
            folder = os.path.dirname(path)
            open_in_file_manager(folder)
        except Exception as e:
            messagebox.showerror("错误", f"无法打开文件夹: {e}")

    def unmark_item(self):
        for item in self.tree.selection():
            if not self.is_target(self.rows[item][1]):
                continue
            vals = list(self.tree.item(item)['values'])
            vals[4] = "保留"
            self.marks[self.rows[item][1]] = "保留"
            self.tree.item(item, values=vals, tags=("original",))
        self.on_tree_select(None)

    def mark_item(self):
        for item in self.tree.selection():
            if not self.is_target(self.rows[item][1]):
                continue
            vals = list(self.tree.item(item)['values'])
            vals[4] = "重复"
            self.marks[self.rows[item][1]] = "重复"
            self.tree.item(item, values=vals, tags=("duplicate",))
        self.on_tree_select(None)

    def select_all_duplicates(self):
        self.tree.selection_remove(self.tree.selection())
        items_to_select = []
        for item in self.tree.get_children():
            if self.tree.item(item)['values'][4] == "重复":
                items_to_select.append(item)
        if items_to_select:
            self.tree.selection_add(items_to_select)
        self.on_tree_select(None)

    def delete_selected(self):
        if self.busy:
            return
        if self.snapshot_stale:
            messagebox.showwarning("清理", "该记录保存后已有文件移动或恢复。请重新扫描后再清理。")
            return
        selected = {self.rows[item][1] for item in self.tree.selection()}
        if not selected:
            messagebox.showinfo("清理", "请先选择要移动的文件")
            return
        if self.current_settings() != self.scan_settings:
            messagebox.showwarning("清理", "扫描设置已改变，请重新扫描后再移动")
            return
        if any(not self.is_target(path) for path in selected):
            messagebox.showwarning("清理", "选中项包含指定月份外的文件，请调整选择")
            return
        groups = {
            digest: (list(paths), selected.intersection(paths))
            for digest, paths in self.duplicates.items()
            if selected.intersection(paths)
        }
        if any(len(paths) == len(targets) for paths, targets in groups.values()):
            messagebox.showwarning("清理", "每组重复文件至少保留一份，请调整选择")
            return
        destination = self.scanned_path / QUARANTINE
        if not self.confirm_cleanup(selected, destination):
            return
        self.set_busy(True)
        self.status_label.config(text="正在校验并移动文件…")
        threading.Thread(target=self.move_selected, args=(groups,), daemon=True).start()

    def confirm_cleanup(self, selected, destination):
        size = sum(self.file_stats[path][1].st_size for path in selected)
        content = self.result_window("清理预览", self.scope_label, "920x480")
        window = content.winfo_toplevel()
        window.grab_set()
        ttk.Label(content, text=f"待暂存 {len(selected):,} 件 · {self.format_size(size)}").pack(anchor=W)
        ttk.Label(content, text=f"暂存根目录：{destination}").pack(anchor=W, pady=5)
        frame = ttk.Frame(content)
        frame.pack(fill=BOTH, expand=True)
        table = ttk.Treeview(frame, columns=("kind", "path", "size"),
                             show="headings", selectmode="none")
        scrollbar = ttk.Scrollbar(frame, command=table.yview)
        scrollbar.pack(side=RIGHT, fill=Y)
        table.configure(yscrollcommand=scrollbar.set)
        table.pack(fill=BOTH, expand=True)
        for name, title, width in (("kind", "目录类型", 110), ("path", "原相对路径", 620),
                                   ("size", "大小", 105)):
            table.heading(name, text=title)
            table.column(name, width=width, stretch=name == "path")
        for path in sorted(selected):
            kind, info = self.file_stats[path]
            table.insert("", END, values=(kind, str(Path(path).relative_to(self.scanned_path)),
                                         self.format_size(info.st_size)))
        ttk.Label(content, text="每次暂存在此目录下建立一个批次。完成后可直接打开批次文件目录，或恢复到原位置。").pack(anchor=W, pady=6)
        actions = ttk.Frame(content)
        actions.pack(fill=X)
        accepted = False

        def confirm():
            nonlocal accepted
            accepted = True
            window.destroy()

        ttk.Button(actions, text="确认暂存", command=confirm, bootstyle="danger").pack(side=RIGHT)
        ttk.Button(actions, text="返回", command=window.destroy).pack(side=RIGHT, padx=8)
        self.root.wait_window(window)
        return accepted

    def move_selected(self, groups):
        moved = set()
        errors = []

        def verify(path, digest=None):
            if is_link(self.scanned_path):
                raise OSError("扫描根目录已变为链接")
            current = path
            while current != self.scanned_path:
                if is_link(current):
                    raise OSError(f"路径已变为链接：{path}")
                current = current.parent
            info = path.stat()
            previous = self.file_stats[str(path)][1]
            fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns")
            if (any(getattr(info, key) != getattr(previous, key) for key in fields)
                    or (digest is not None and calculate_hash(path) != digest)):
                raise OSError(f"文件已变化：{path}")

        try:
            batch = create_batch(self.scanned_path, {
                source: digest for digest, (_, targets) in groups.items()
                for source in sorted(targets)
            })
            destination = batch.directory
        except (OSError, ValueError) as error:
            errors.append(str(error))
            destination = self.scanned_path / QUARANTINE

        for digest, (paths, targets) in groups.items() if not errors else ():
            keeper = Path(next(path for path in self.ordered_paths(paths) if path not in targets))
            for source in sorted(targets):
                path = Path(source)
                try:
                    verify(keeper, digest)
                    verify(path)
                    batch.move(path)
                    moved.add(source)
                except OSError as error:
                    errors.append(str(error))

        if moved:
            try:
                invalidate_scans(self.scanned_path)
            except (OSError, sqlite3.Error, ValueError) as error:
                errors.append(f"扫描记录更新失败：{error}")

        def finished():
            for path in moved:
                self.file_stats.pop(path, None)
            self.duplicates = {
                digest: remaining for digest, paths in self.duplicates.items()
                if len(remaining := [path for path in paths if path not in moved]) > 1
            }
            for item in self.tree.get_children():
                self.tree.delete(item)
            self.rows.clear()
            self.selection_label.config(text="")
            self.set_busy(False)
            self.update_results()
            if moved:
                self.staging_last = str(destination)
                self.show_batches()
                self.root.after_idle(self.staging_status.set,
                                     f"已暂存 {len(moved)} 件文件，可打开批次文件目录或恢复。")
            summary = f"已暂存 {len(moved)} 件文件\n{destination / 'files' if moved else destination}"
            if errors:
                messagebox.showwarning("清理结果", f"{summary}\n失败 {len(errors)} 项\n" + "\n".join(errors[:5]))

        self.root.after(0, finished)

    def sort_column(self, col, reverse):
        l = [(self.tree.set(k, col), k) for k in self.tree.get_children('')]
        if col == "size":
            def get_bytes(s):
                try:
                    parts = s.split()
                    if len(parts) != 2: return 0
                    return float(parts[0]) * {'B':1, 'KB':1024, 'MB':1024**2, 'GB':1024**3}.get(parts[1], 1)
                except: return 0
            l.sort(key=lambda x: get_bytes(x[0]), reverse=reverse)
        elif col == "num":
             l.sort(key=lambda x: int(x[0]), reverse=reverse)
        else:
            l.sort(reverse=reverse)

        for index, (val, k) in enumerate(l):
            self.tree.move(k, '', index)
        self.tree.heading(col, command=lambda: self.sort_column(col, not reverse))
