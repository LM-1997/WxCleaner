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
from recycle import recycle_file
from scanner import calculate_hash, scan_media
from scan_history import invalidate_scans, list_scans, load_scan, save_scan
from wechat_scope import MONTH, QQNT, WECHAT, QUARANTINE, discover_accounts, file_types, is_link, month_for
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

PRODUCTS = {"微信": WECHAT, "QQ NT": QQNT}


class WxCleanerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("WxCleaner - QQ NT 和微信重复文件清理")
        self.fit_window(self.root, 1100, 800)
        self.root.minsize(min(700, self.root.winfo_screenwidth() - 32),
                          min(520, self.root.winfo_screenheight() - 96))
        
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
        
        self.product = WECHAT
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
        main_frame = ttk.Frame(self.root, padding=8)
        main_frame.pack(fill=BOTH, expand=YES)
        
        self.tabs = ttk.Notebook(main_frame)
        self.scan_page, self.results_page = (ttk.Frame(self.tabs, padding=8) for _ in range(2))
        self.tabs.add(self.scan_page, text="1  扫描")
        self.tabs.add(self.results_page, text="2  查看副本")
        self.tabs.tab(self.results_page, state="disabled")
        self.tabs.bind("<<NotebookTabChanged>>", self.on_page_change)

        scan_actions = ttk.Frame(self.scan_page)
        scan_actions.pack(side=BOTTOM, fill=X, pady=(4, 0))
        self.scan_button = ttk.Button(scan_actions, text="开始新扫描", command=self.start_scan_thread,
                                      bootstyle="primary")
        self.scan_button.pack(side=LEFT)
        self.history_open = ttk.Button(scan_actions, text="打开选中记录", command=self.open_scan_record)
        self.history_open.pack(side=RIGHT)

        product_row = ttk.Frame(self.scan_page)
        product_row.pack(fill=X, pady=(0, 6))
        ttk.Label(product_row, text="清理应用").pack(side=LEFT, padx=(0, 8))
        self.product_box = ttk.Combobox(product_row, state="readonly", values=tuple(PRODUCTS), width=14)
        self.product_box.current(0)
        self.product_box.pack(side=LEFT)
        self.product_box.bind("<<ComboboxSelected>>", self.switch_product)

        top_frame = ttk.Labelframe(self.scan_page, text="应用数据目录", padding=6)
        top_frame.pack(fill=X, pady=(0, 6))
        self.entry = ttk.Entry(top_frame, textvariable=self.scan_path, font=self.ui_font_normal)
        self.entry.pack(side=LEFT, fill=X, expand=YES)
        self.folder_button = ttk.Button(top_frame, text="选择目录", command=self.browse_folder)
        self.folder_button.pack(side=LEFT, padx=(8, 0))

        identity = ttk.Frame(self.scan_page)
        identity.pack(fill=X, pady=(0, 6))
        ttk.Label(identity, text="账号").pack(side=LEFT)
        self.account_box = ttk.Combobox(identity, state="readonly", width=32)
        self.account_box.pack(side=LEFT, padx=8)
        self.account_box.bind("<<ComboboxSelected>>", self.refresh_scan_history)
        self.account_label = ttk.Label(identity, bootstyle="secondary")
        self.account_label.pack(side=LEFT, padx=8)

        filters = ttk.Labelframe(self.scan_page, text="扫描范围", padding=6)
        filters.pack(fill=X, pady=(0, 6))
        ttk.Label(filters, text="附件类型").grid(row=0, column=0, sticky=W)
        self.category_box = ttk.Combobox(filters, state="readonly", values=file_types(self.product), width=12)
        self.category_box.current(0)
        self.category_box.grid(row=0, column=1, padx=(8, 20), sticky=W)
        ttk.Label(filters, text="月份").grid(row=0, column=2, sticky=W)
        self.month = ttk.Entry(filters, width=12)
        self.month.grid(row=0, column=3, padx=8, sticky=W)
        ttk.Label(filters, text="YYYY-MM，留空扫描全部").grid(row=0, column=4, sticky=W)
        self.cross_month = tk.BooleanVar()
        ttk.Checkbutton(filters, text="跨月比较，在结果中只允许删除指定月份",
                        variable=self.cross_month).grid(row=1, column=0, columnspan=5, sticky=W, pady=(8, 0))
        self.setup_scan_history()

        dashboard = ttk.Labelframe(self.results_page, text="存储看板", padding=10)
        dashboard.pack(fill=X, pady=(0, 6))
        self.dashboard_text = ttk.Label(dashboard, text="扫描完成后显示当前范围的统计")
        self.dashboard_text.pack(anchor=W)
        self.dashboard_totals = {}
        controls = ttk.Frame(dashboard)
        controls.pack(fill=X, pady=(6, 2))
        ttk.Label(controls, text="圆环图范围").pack(side=LEFT)
        self.chart_type = ttk.Combobox(controls, state="readonly", values=file_types(self.product), width=14)
        self.chart_type.set(file_types(self.product)[0])
        self.chart_type.pack(side=LEFT, padx=6)
        ttk.Button(controls, text="月度看板", command=self.show_monthly).pack(side=RIGHT)
        self.chart_type.bind("<<ComboboxSelected>>", self.render_dashboard)
        self.chart = tk.Canvas(dashboard, height=120, highlightthickness=0, background=ttk.Style().colors.bg)
        self.chart.pack(fill=X)
        self.chart.bind("<Configure>", self.render_dashboard)
        
        # --- 中间列表区域 ---
        list_frame = ttk.Labelframe(self.results_page, text="重复副本", padding="10")
        cleanup_filters = ttk.Frame(list_frame)
        cleanup_filters.pack(fill=X, pady=(0, 6))
        ttk.Label(cleanup_filters, text="清理类型").pack(side=LEFT)
        self.cleanup_type = ttk.Combobox(cleanup_filters, state="readonly", values=file_types(self.product), width=14)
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
        bottom_frame = ttk.Frame(main_frame, padding=(4, 4, 4, 0))
        bottom_frame.pack(side=BOTTOM, fill=X)
        self.tabs.pack(fill=BOTH, expand=YES)
        
        # 进度条
        self.progress = ttk.Progressbar(bottom_frame, orient=HORIZONTAL, mode='determinate', bootstyle="success-striped")
        self.progress.pack(fill=X, pady=(0, 4))
        
        # 状态与统计信息栏
        info_frame = ttk.Frame(bottom_frame)
        info_frame.pack(fill=X)
        
        self.status_label = ttk.Label(info_frame, text="准备就绪", bootstyle="secondary", font=self.ui_font_normal)
        self.status_label.pack(side=LEFT)
        
        result_actions = ttk.Frame(self.results_page, padding=(0, 4, 0, 0))
        result_actions.pack(side=BOTTOM, fill=X)
        self.results_destination = ttk.Label(self.results_page, bootstyle="secondary", wraplength=1000)
        self.results_destination.pack(side=BOTTOM, fill=X, pady=(4, 0))
        self.selection_label = ttk.Label(result_actions, text="", bootstyle="danger", font=self.ui_font_bold)
        self.selection_label.pack(fill=X, padx=4)
        
        # 按钮
        btn_frame = ttk.Frame(result_actions)
        btn_frame.pack(anchor=E)
        
        ttk.Button(btn_frame, text="打开旧暂存目录", command=self.open_old_staging).pack(side=LEFT, padx=5)
        ttk.Button(btn_frame, text="选择建议删除项", command=self.select_all_duplicates, bootstyle="warning-outline").pack(side=LEFT, padx=5)
        ttk.Button(btn_frame, text="预览并删除", command=self.delete_selected, bootstyle="danger").pack(side=LEFT, padx=5)
        list_frame.pack(fill=BOTH, expand=YES)

    def show_page(self, page):
        self.tabs.select({"scan": self.scan_page, "results": self.results_page}[page])

    def on_page_change(self, _event=None):
        if self.tabs.select() == str(self.scan_page):
            self.refresh_scan_history()

    def switch_product(self, _event=None):
        self.product = PRODUCTS[self.product_box.get()]
        self.clear_results()
        self.scan_settings = None
        self.tabs.tab(self.results_page, state="disabled")
        for selector in (self.category_box, self.cleanup_type, self.chart_type):
            selector.configure(values=file_types(self.product))
            selector.current(0)
        self.scan_path.set(get_default_wechat_path(self.product))

    def browse_folder(self):
        path = filedialog.askdirectory()
        if path:
            self.scan_path.set(path)

    def refresh_accounts(self, *_):
        path = self.scan_path.get().strip()
        self.account_error = None
        try:
            self.accounts = discover_accounts(path, product=self.product) if path and Path(path).is_dir() else {}
        except OSError as error:
            self.accounts = {}
            self.account_error = str(error)
        if path and not self.accounts and not self.account_error:
            app = self.product_box.get()
            self.account_error = f"未找到 {app} 账号，请选择该应用的数据根目录或账号目录"
        self.account_box.configure(values=list(self.accounts))
        self.account_box.set("")
        if len(self.accounts) == 1:
            self.account_box.current(0)
        self.refresh_scan_history()

    def set_busy(self, busy):
        self.busy = busy
        self.product_box.configure(state="disabled" if busy else "readonly")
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
        return not self.full_account or month_for(path, self.scanned_path, product=self.product) == self.scan_month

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
            messagebox.showwarning("扫描设置", "请先选择账号")
            return
        if month and not MONTH.fullmatch(month):
            messagebox.showwarning("扫描设置", "日期文件夹应使用 YYYY-MM 格式")
            return
        if self.cross_month.get() and (not month or not self.accounts):
            messagebox.showwarning("扫描设置", "跨月查重需要选择账号并填写目标月份")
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
                cache_stats=cache_stats, product=self.product,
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
            save_scan(path, category, month, full_account, duplicates, file_stats, product=self.product)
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
        area = ttk.Labelframe(self.scan_page, text="最近的扫描记录", padding=6)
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
            "请先选择账号" if self.accounts and not directory else ""
        ))
        self.history_table.delete(*self.history_table.get_children())
        self.scan_records = []
        if directory:
            try:
                self.scan_records = list_scans(directory, product=self.product)
                detail = "可直接打开记录，无需重扫" if self.scan_records else "该目录尚无扫描记录"
            except (OSError, sqlite3.Error, ValueError) as error:
                detail = f"读取记录失败：{error}"
        else:
            detail = "选择目录和账号后显示扫描记录"
        self.history_status.configure(text=detail)
        for index, record in enumerate(self.scan_records):
            scope = (f"全账号，仅删除 {record.month}" if record.full_account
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
            duplicates, file_stats = load_scan(directory, record.id, product=self.product)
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
        scope = (f"全账号扫描，仅删除 {record.month}" if record.full_account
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
            month = month_for(path, self.scanned_path, product=self.product) or "无月份"
            monthly.setdefault(month, [0, 0, 0])
            monthly[month][0] += 1
            monthly[month][1] += info.st_size
        for paths in self.duplicates.values():
            for path in paths[1:]:
                month = month_for(path, self.scanned_path, product=self.product) or "无月份"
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

    @staticmethod
    def fit_window(window, width, height):
        screen_width = window.winfo_screenwidth()
        available_height = window.winfo_screenheight() - 48
        width = min(width, screen_width - 32)
        height = min(height, available_height - 48)
        left = (screen_width - width) // 2
        top = (available_height - height) // 2
        window.geometry(f"{width}x{height}+{left}+{top}")

    def result_window(self, title, scope, geometry):
        window = tk.Toplevel(self.root)
        window.title(title)
        self.fit_window(window, *map(int, geometry.split("x")))
        window.transient(self.root)
        content = ttk.Frame(window, padding=12)
        content.pack(fill=BOTH, expand=True)
        ttk.Label(content, text=scope).pack(anchor=W, pady=(0, 8))
        return content

    def open_old_staging(self):
        path = self.scanned_path / QUARANTINE
        try:
            if not path.is_dir() or is_link(path):
                messagebox.showinfo("旧暂存目录", f"扫描目录下没有可用的旧暂存目录。\n{path}")
                return
            open_in_file_manager(str(path))
        except OSError as error:
            messagebox.showerror("旧暂存目录", str(error))

    def draw_dashboard(self):
        self.dashboard_totals = {kind: [0, 0, 0, 0] for kind in file_types(self.product)[1:]}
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
        self.dashboard_totals[file_types(self.product)[0]] = tuple(map(sum, zip(*self.dashboard_totals.values())))
        if self.file_stats:
            total, count, extra, extra_count = self.dashboard_totals[file_types(self.product)[0]]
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
        self.results_destination.configure(text="删除的文件将移到系统回收站")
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
            keeper = next((path for path in paths if category not in (file_types(self.product)[0], self.file_stats[path][0])),
                          paths[0])
            for path in paths:
                kind, info = self.file_stats[path]
                if category not in (file_types(self.product)[0], kind):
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
        mode = self.confirm_cleanup(selected)
        if mode is None:
            return
        self.set_busy(True)
        action = "直接删除" if mode == "direct" else "移到回收站"
        self.status_label.config(text=f"正在校验并{action}…")
        threading.Thread(target=self.move_selected, args=(groups, mode), daemon=True).start()

    def confirm_cleanup(self, selected):
        size = sum(self.file_stats[path][1].st_size for path in selected)
        content = self.result_window("清理预览", self.scope_label, "920x480")
        window = content.winfo_toplevel()
        window.grab_set()
        ttk.Label(content, text=f"待删除 {len(selected):,} 件 · {self.format_size(size)}").pack(anchor=W)
        mode = tk.StringVar(value="recycle")
        options = ttk.Frame(content)
        options.pack(fill=X, pady=5)
        ttk.Label(options, text="删除方式").pack(side=LEFT)
        ttk.Radiobutton(options, text="移到回收站", variable=mode, value="recycle").pack(side=LEFT, padx=8)
        ttk.Radiobutton(options, text="直接删除", variable=mode, value="direct").pack(side=LEFT)

        actions = ttk.Frame(content)
        actions.pack(side=BOTTOM, fill=X, pady=(6, 0))
        notice = ttk.Label(content)
        notice.pack(side=BOTTOM, anchor=W, pady=6)
        accepted = None

        def confirm():
            nonlocal accepted
            selected_mode = mode.get()
            if selected_mode == "direct" and not messagebox.askyesno(
                    "确认直接删除", f"永久删除 {len(selected):,} 件文件？此操作无法撤销。",
                    parent=window, default="no"):
                return
            accepted = selected_mode
            window.destroy()

        confirm_button = ttk.Button(actions, command=confirm, bootstyle="danger")
        confirm_button.pack(side=RIGHT)
        ttk.Button(actions, text="返回", command=window.destroy).pack(side=RIGHT, padx=8)

        def update_mode(*_):
            direct = mode.get() == "direct"
            notice.configure(text="文件将永久删除，无法从回收站恢复。" if direct else
                             "可从系统回收站恢复文件。")
            confirm_button.configure(text="直接删除" if direct else "移到回收站")

        mode.trace_add("write", update_mode)
        update_mode()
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
        self.root.wait_window(window)
        return accepted

    def move_selected(self, groups, mode):
        direct = mode == "direct"
        moved = set()
        errors = []

        def verify_metadata(path):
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
            if any(getattr(info, key) != getattr(previous, key) for key in fields):
                raise OSError(f"文件已变化：{path}")

        def verify_content(path, digest):
            verify_metadata(path)
            if calculate_hash(path) != digest:
                raise OSError(f"文件已变化：{path}")
            verify_metadata(path)

        total = sum(len(targets) for _, targets in groups.values())
        processed = 0
        last_update = 0
        action = "直接删除" if direct else "移到回收站"

        def show_progress(count):
            self.progress["value"] = count / total * 100 if total else 0
            self.status_label.config(text=f"校验并{action} · 已处理 {count:,} / {total:,} 件")

        def record_progress(count):
            nonlocal last_update
            now = time.monotonic()
            if count == total or now - last_update >= 0.15:
                self.root.after(0, show_progress, count)
                last_update = now

        record_progress(0)
        for digest, (paths, targets) in groups.items():
            keeper = Path(next(path for path in self.ordered_paths(paths) if path not in targets))
            try:
                verify_content(keeper, digest)
            except OSError as error:
                errors.append(f"跳过 {len(targets)} 件，无法校验保留副本：{error}")
                processed += len(targets)
                record_progress(processed)
                continue
            for source in sorted(targets):
                path = Path(source)
                try:
                    verify_content(path, digest)
                    verify_metadata(keeper)
                    if direct:
                        path.unlink()
                    else:
                        recycle_file(path)
                    moved.add(source)
                except OSError as error:
                    errors.append(str(error))
                processed += 1
                record_progress(processed)

        if moved:
            try:
                invalidate_scans(self.scanned_path, product=self.product)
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
            action = "已直接删除" if direct else "已移到回收站"
            summary = f"{action} {len(moved)} 件文件。"
            self.status_label.config(text=summary)
            if errors:
                messagebox.showwarning("删除结果", f"{summary}\n未删除 {total - len(moved)} 件\n"
                                       + "\n".join(errors[:5]))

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
