"""Desktop window for teachers: pick PDFs, get Word files next to them."""
from __future__ import annotations

import ctypes
import json
import os
import queue
import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageDraw, ImageFont, ImageTk

from .batch import plan, run
from .core import Note, Report
from .softui import Badge, Button, Card, Segmented, Theme

SETTINGS = Path(os.environ.get("APPDATA", Path.home())) / "pdf2word" / "settings.json"
CHECK_MESSAGE = "Xong. Hãy kiểm tra các dòng có dấu “!”."
INTRO = "Chọn một hoặc nhiều file PDF. File Word được lưu cùng thư mục với PDF."

WARNING_TEXT = {
    "not_word": "File này không được tạo bằng Microsoft Word: công thức có thể sai, hãy đối chiếu với PDF.",
    "no_text": "Trang {page}: không có chữ (ảnh quét?), trang này chưa được chuyển.",
    "unreadable": "Trang {page}: {count} ký hiệu không đọc được, hiển thị là �.",
    "pictures": "Trang {page}: {count} hình ảnh chưa được chép sang.",
    "latex": "File LaTeX (tính năng mới): hãy đối chiếu công thức, bảng và hình với PDF.",
    "scan": "Đây là file quét (ảnh chụp), công cụ chưa đọc được.",
    "failed": "Không chuyển được file này. Chi tiết: {detail}",
}


def describe(note: Note) -> str:
    return WARNING_TEXT[note.code].format(page=note.page, count=note.count, detail=note.detail)


def load_theme() -> str:
    """The saved choice, else the Windows light/dark setting."""
    try:
        return "dark" if json.loads(SETTINGS.read_text(encoding="utf-8"))["theme"] == "dark" else "light"
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        import winreg

        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        return "light" if winreg.QueryValueEx(key, "AppsUseLightTheme")[0] else "dark"
    except (ImportError, OSError):
        return "light"


def save_theme(name: str):
    try:
        SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS.write_text(json.dumps({"theme": name}), encoding="utf-8")
    except OSError:
        pass  # a read-only profile only loses the preference


def app_icon(size: int = 64) -> Image.Image:
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, size - 1, size - 1), size // 4, fill="#253d50")
    try:
        font = ImageFont.truetype("seguisb.ttf", size * 5 // 8)
    except OSError:
        font = ImageFont.load_default(size * 5 // 8)
    draw.text((size / 2, size / 2), "W", fill="#ffffff", font=font, anchor="mm")
    return image


def short_path(folder: Path, limit: int = 56) -> str:
    """Keep the drive and the last folders, which are what people recognise."""
    text, parts = str(folder), folder.parts
    if len(text) <= limit or len(parts) < 4:
        return text
    tail = parts[-1]
    for part in reversed(parts[2:-1]):
        if len(parts[0]) + len(part) + len(tail) + 4 > limit:
            break
        tail = f"{part}\\{tail}"
    return f"{parts[0]}…\\{tail}"


def show_in_explorer(path: str):
    """Open File Explorer with the result selected (or its folder if it was moved)."""
    path = os.path.normpath(path)
    if os.path.exists(path):
        subprocess.Popen(f'explorer /select,"{path}"')
    else:
        os.startfile(os.path.dirname(path))


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.scale = root.winfo_fpixels("1i") / 96
        self.theme_name = load_theme()
        self.results: list[Report] = []   # newest first
        self.batch: list[Report] = []     # the latest selection of files
        self.total = 0
        self.busy = False
        self.messages: queue.Queue = queue.Queue()

        root.title("PDF → Word")
        self.icon = ImageTk.PhotoImage(app_icon())
        root.iconphoto(True, self.icon)
        width = min(round(880 * self.scale), root.winfo_screenwidth() - 60)
        height = min(round(660 * self.scale), root.winfo_screenheight() - 100)
        root.geometry(f"{width}x{height}")
        root.minsize(min(width, round(720 * self.scale)), min(height, round(540 * self.scale)))
        root.bind_all("<MouseWheel>", self.scroll)
        self.build()
        self.poll()

    # -------------------------------------------------------------- layout ---
    def build(self):
        for child in self.root.winfo_children():
            child.destroy()
        t = self.theme = Theme(self.theme_name, self.scale)
        c = t.c
        self.root.configure(bg=c["bg"])
        self.dark_title_bar()

        shell = Card(self.root, t, c["bg"], c["surface"], radius=24, pad=12, inner=12, stretch=True)
        shell.pack(fill="both", expand=True)
        page = shell.body
        page.columnconfigure(0, weight=1)
        page.rowconfigure(2, weight=1)

        # header: title and context on the left, theme switch and main action on the right
        head = tk.Frame(page, bg=c["surface"])
        head.grid(row=0, column=0, sticky="ew", padx=t.px(9))
        head.columnconfigure(0, weight=1)
        tk.Label(head, text="PDF → Word", font=t.font(22, True), fg=c["ink"], bg=c["surface"]
                 ).grid(row=0, column=0, sticky="w")
        tk.Label(head, text="Công thức sửa được · Chạy ngoại tuyến", font=t.font(12), fg=c["muted"],
                 bg=c["surface"]).grid(row=1, column=0, sticky="w")
        Segmented(head, t, c["surface"], [("light", "Sáng"), ("dark", "Tối")], self.theme_name,
                  self.set_theme).grid(row=0, column=1, rowspan=2)
        self.pick_button = Button(head, t, c["surface"], "Chọn file PDF…", self.choose, variant="primary")
        self.pick_button.grid(row=0, column=2, rowspan=2)

        # summary tiles
        tiles = tk.Frame(page, bg=c["surface"])
        tiles.grid(row=1, column=0, sticky="ew", pady=(t.px(6), 0))
        self.numbers = {}
        for i, (key, label) in enumerate((("done", "Đã chuyển"), ("check", "Cần kiểm tra"),
                                          ("failed", "Không chuyển được"))):
            tiles.columnconfigure(i, weight=1, uniform="tile")
            card = Card(tiles, t, c["surface"], c["hi"], inner=10)
            card.grid(row=0, column=i, sticky="ew")
            tk.Label(card.body, text=label, font=t.font(12), fg=c["muted"], bg=c["hi"]).pack(anchor="w")
            number = tk.Label(card.body, text="0", font=t.font(24, True), fg=c["ink"], bg=c["hi"])
            number.pack(anchor="w")
            self.numbers[key] = number
            card.fit()

        # result list
        card = Card(page, t, c["surface"], c["hi"], inner=12, stretch=True)
        card.grid(row=2, column=0, sticky="nsew")
        body = card.body
        body.columnconfigure(0, weight=1)
        body.rowconfigure(1, weight=1)
        tk.Label(body, text="Kết quả", font=t.font(14, True), fg=c["ink"], bg=c["hi"]
                 ).grid(row=0, column=0, sticky="w", pady=(0, t.px(4)))
        self.view = tk.Canvas(body, bg=c["hi"], highlightthickness=0, bd=0, width=1, height=1)
        self.view.grid(row=1, column=0, sticky="nsew")
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.layout("Soft.Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        style.configure("Soft.Vertical.TScrollbar", troughcolor=c["hi"], background=c["line"], borderwidth=0,
                        bordercolor=c["hi"], lightcolor=c["line"], darkcolor=c["line"], width=t.px(8))
        style.configure("Soft.Vertical.TScrollbar", gripcount=0, arrowsize=t.px(8))
        style.map("Soft.Vertical.TScrollbar", background=[("active", c["control"])])
        self.bar = ttk.Scrollbar(body, style="Soft.Vertical.TScrollbar", command=self.view.yview)
        self.view.configure(yscrollcommand=self.bar.set)
        self.list = tk.Frame(self.view, bg=c["hi"])
        self.list_window = self.view.create_window(0, 0, window=self.list, anchor="nw")
        self.wrapping: list[tk.Label] = []
        self.list.bind("<Configure>", lambda e: self.update_scroll())
        self.view.bind("<Configure>", self.resize_list)

        # footer: what to do next, and the way to the files
        foot = tk.Frame(page, bg=c["surface"])
        foot.grid(row=3, column=0, sticky="ew", padx=t.px(9))
        foot.columnconfigure(0, weight=1)
        self.status = tk.Label(foot, font=t.font(13, True), bg=c["surface"], anchor="w", justify="left")
        self.status.grid(row=0, column=0, sticky="ew")
        self.status.bind("<Configure>", lambda e: self.status.configure(wraplength=e.width - t.px(8)))
        self.open_button = Button(foot, t, c["surface"], "Mở thư mục kết quả", self.open_folder)
        self.open_button.grid(row=0, column=1)

        self.fill_list()
        self.refresh()

    def dark_title_bar(self):
        try:
            self.root.update_idletasks()
            window = ctypes.windll.user32.GetParent(self.root.winfo_id())
            value = ctypes.c_int(self.theme_name == "dark")
            ctypes.windll.dwmapi.DwmSetWindowAttribute(window, 20, ctypes.byref(value), 4)
        except (AttributeError, OSError):
            pass

    def set_theme(self, name: str):
        self.theme_name = name
        save_theme(name)
        self.root.after_idle(self.build)  # not while the switch is still handling its click

    # ------------------------------------------------------------- results ---
    def fill_list(self):
        t, c = self.theme, self.theme.c
        for child in self.list.winfo_children():
            child.destroy()
        self.wrapping = []
        if not self.results:
            text = ("Chưa có file nào.\n\n1. Bấm “Chọn file PDF…”\n2. Đợi vài giây\n"
                    "3. Bấm “Mở thư mục kết quả” để lấy file Word")
            tk.Label(self.list, text=text, font=t.font(13), fg=c["muted"], bg=c["hi"], justify="left"
                     ).pack(pady=t.px(24))
        for index, report in enumerate(self.results):
            if index:
                tk.Frame(self.list, bg=c["line"], height=1).pack(fill="x")
            self.add_row(report)
        self.resize_list()
        self.view.yview_moveto(0)

    def add_row(self, report: Report):
        t, c = self.theme, self.theme.c
        failed = report.failed
        label, tone = (("Lỗi", "err") if failed else
                       ("Cần kiểm tra", "warn") if report.warnings else ("Xong", "ok"))
        row = tk.Frame(self.list, bg=c["hi"])
        row.pack(fill="x", pady=t.px(6))
        row.columnconfigure(1, weight=1)
        Badge(row, t, c["hi"], label, tone).grid(row=0, column=0, sticky="n", padx=(0, t.px(8)))

        def text(value, line, colour, bold=False, size=12):
            item = tk.Label(row, text=value, font=t.font(size, bold), fg=colour, bg=c["hi"],
                            anchor="w", justify="left")
            item.grid(row=line, column=1, sticky="ew")
            self.wrapping.append(item)

        shown = Path(report.source if failed else report.output)
        seconds = f"{report.seconds:.1f}".replace(".", ",")
        folder = short_path(shown.parent)
        meta = folder if failed else f"{report.pages} trang · {seconds} giây · {folder}"
        text(shown.name, 0, c["ink"], bold=True, size=14)
        text(meta, 1, c["muted"])
        for n, note in enumerate(report.warnings):
            text("!  " + describe(note), 2 + n, c["err" if failed else "warn"], size=13)
        if not failed:
            Button(row, t, c["hi"], "Mở file", lambda p=report.output: self.open_file(p),
                   height=28, padx=12, size=12).grid(row=0, column=2, rowspan=2, sticky="ne")

    def resize_list(self, _event=None):
        width = self.view.winfo_width()
        if width > 1:
            self.view.itemconfigure(self.list_window, width=width)
            for item in self.wrapping:
                item.configure(wraplength=max(self.theme.px(200), width - self.theme.px(230)))
        self.update_scroll()

    def update_scroll(self):
        height = self.list.winfo_reqheight()
        visible = self.view.winfo_height()
        self.view.configure(scrollregion=(0, 0, 0, max(height, visible)))
        if height > visible > 1:
            self.bar.grid(row=1, column=1, sticky="ns", padx=(self.theme.px(6), 0))
        else:
            self.bar.grid_remove()

    def scroll(self, event):
        if self.list.winfo_reqheight() > self.view.winfo_height():
            self.view.yview_scroll(int(-event.delta / 120), "units")

    # --------------------------------------------------------------- state ---
    def refresh(self):
        c = self.theme.c
        counts = {
            "done": sum(not r.failed for r in self.results),
            "check": sum(bool(r.warnings) and not r.failed for r in self.results),
            "failed": sum(r.failed for r in self.results),
        }
        for key, tone in (("done", "ok"), ("check", "warn"), ("failed", "err")):
            self.numbers[key].configure(text=str(counts[key]), fg=c[tone] if counts[key] else c["ink"])

        needs_check = any(r.warnings for r in self.batch) or (not self.busy and len(self.batch) < self.total)
        if self.busy:
            text, colour = f"Đang chuyển {len(self.batch)}/{self.total} file…", c["muted"]
        elif not self.total:
            text, colour = INTRO, c["muted"]
        elif needs_check:
            text, colour = CHECK_MESSAGE, c["warn"]
        else:
            text, colour = "Xong.", c["ok"]
        self.status.configure(text=text, fg=colour)

        self.pick_button.set(text="Đang chuyển…" if self.busy else "Chọn file PDF…", enabled=not self.busy)
        ready = not self.busy and any(not r.failed for r in self.batch)
        self.open_button.set(variant=("warn" if needs_check else "ok") if ready else "default", enabled=ready)

    # ------------------------------------------------------------- actions ---
    def choose(self):
        files = filedialog.askopenfilenames(parent=self.root, title="Chọn file PDF", filetypes=[("PDF", "*.pdf")])
        if files:
            self.start([Path(f) for f in files])

    def start(self, files: list[Path]):
        jobs = plan(files, None)
        self.batch, self.total, self.busy = [], len(jobs), True
        self.refresh()
        threading.Thread(target=self.work, args=(jobs,), daemon=True).start()

    def work(self, jobs):
        """Runs off the UI thread; only talks to it through the queue."""
        try:
            for report in run(jobs, os.cpu_count() or 1):
                self.messages.put(report)
        finally:
            self.messages.put(None)

    def poll(self):
        changed = False
        while not self.messages.empty():
            item = self.messages.get()
            changed = True
            if item is None:
                self.busy = False
            else:
                self.batch.append(item)
                self.results.insert(0, item)
        if changed:
            self.fill_list()
            self.refresh()
        self.root.after(150, self.poll)

    def open_folder(self):
        outputs = [r.output for r in self.batch if not r.failed]
        if outputs:
            show_in_explorer(outputs[-1])

    def open_file(self, path: str):
        try:
            os.startfile(path)
        except OSError as exc:
            messagebox.showwarning("Không mở được file", str(exc), parent=self.root)


def main():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on scaled screens
    except (AttributeError, OSError):
        pass
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
