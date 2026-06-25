#!/usr/bin/env python3
"""
🍅 桌面番茄钟 — Desktop Pomodoro Timer
========================================
功能: 25分钟工作 / 5分钟短休息 / 15分钟长休息
- 置顶窗口 | 系统托盘 | 统计记录 | 声音通知
"""

import tkinter as tk
from tkinter import ttk
import threading
import time
import json
import winsound
from datetime import datetime, timedelta
from pathlib import Path

# ============================================================
# 可选依赖检测
# ============================================================
try:
    import pystray
    from PIL import Image, ImageDraw
    PYSTRAY_AVAILABLE = True
except ImportError:
    PYSTRAY_AVAILABLE = False


# ============================================================
# 配置常量
# ============================================================
WORK_MINUTES = 25
SHORT_BREAK_MINUTES = 5
LONG_BREAK_MINUTES = 15
POMODOROS_PER_LONG_BREAK = 4     # 每4个番茄后触发长休息

WORK_DURATION = WORK_MINUTES * 60
SHORT_BREAK_DURATION = SHORT_BREAK_MINUTES * 60
LONG_BREAK_DURATION = LONG_BREAK_MINUTES * 60


# ============================================================
# 图标生成
# ============================================================
def create_tomato_icon(color="red", size=64):
    """用 Pillow 程序化生成一个番茄图标。"""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    palette = {
        "red":   ((220, 60, 40),   (255, 130, 100)),
        "green": ((60, 180, 80),   (130, 220, 140)),
        "gray":  ((150, 150, 150), (200, 200, 200)),
    }
    dark, light = palette.get(color, palette["gray"])

    m = 3  # margin
    draw.ellipse([m, m + 2, size - m, size - m + 2], fill=dark)

    # 高光
    hl_x, hl_y, hl_r = size // 4, size // 6, size // 7
    draw.ellipse([hl_x, hl_y, hl_x + hl_r, hl_y + hl_r], fill=light)

    # 小叶子
    leaf_color = (50, 170, 70)
    cx = size // 2
    draw.ellipse([cx - 3, 0, cx + 5, 12], fill=leaf_color)

    return img


# ============================================================
# StatsManager — 统计持久化
# ============================================================
class StatsManager:
    """管理每日番茄完成数，存储到 data/stats.json。"""

    def __init__(self, data_dir="data"):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.file_path = self.data_dir / "stats.json"
        self._data = self._load()

    def _load(self):
        if self.file_path.exists():
            try:
                return json.loads(self.file_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                return {}
        return {}

    def _save(self):
        self.file_path.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def add_pomodoro(self):
        today = datetime.now().strftime("%Y-%m-%d")
        self._data[today] = self._data.get(today, 0) + 1
        self._save()

    def get_today_count(self):
        today = datetime.now().strftime("%Y-%m-%d")
        return self._data.get(today, 0)

    def get_week_summary(self):
        """返回最近7天的 (日期标签, 数量) 列表。"""
        summary = []
        now = datetime.now()
        for i in range(6, -1, -1):
            day = now - timedelta(days=i)
            key = day.strftime("%Y-%m-%d")
            label = day.strftime("%m/%d") + ["一", "二", "三", "四", "五", "六", "日"][day.weekday()]
            summary.append((label, self._data.get(key, 0)))
        return summary


# ============================================================
# TimerEngine — 计时核心
# ============================================================
class TimerEngine:
    """纯计时逻辑，与 UI 解耦。通过回调通知外部。"""

    def __init__(self):
        self.state = "idle"          # idle | working | short_break | long_break
        self.remaining = 0           # 剩余秒数
        self.pomodoro_count = 0      # 当前周期已完成的番茄数

        self._running = False
        self._pause_event = threading.Event()
        self._pause_event.set()      # set = 运行中, clear = 暂停
        self._thread = None

        # 回调注册
        self.callbacks = {
            "tick": [],              # (remaining_seconds,)
            "state_change": [],      # (new_state,)
            "complete": [],          # (finished_state,)
        }

    def on(self, event, callback):
        if event in self.callbacks:
            self.callbacks[event].append(callback)

    def _emit(self, event, *args):
        for cb in self.callbacks[event]:
            try:
                cb(*args)
            except Exception:
                pass

    # ---- 状态切换 ----

    def start_work(self):
        self.state = "working"
        self.remaining = WORK_DURATION
        self._emit("state_change", self.state)
        self._start_countdown()

    def start_break(self):
        self.pomodoro_count += 1
        if self.pomodoro_count % POMODOROS_PER_LONG_BREAK == 0:
            self.state = "long_break"
            self.remaining = LONG_BREAK_DURATION
        else:
            self.state = "short_break"
            self.remaining = SHORT_BREAK_DURATION
        self._emit("state_change", self.state)
        self._start_countdown()

    # ---- 计时线程 ----

    def _start_countdown(self):
        self._running = True
        self._pause_event.set()
        self._thread = threading.Thread(target=self._countdown, daemon=True)
        self._thread.start()

    def _countdown(self):
        while self._running and self.remaining > 0:
            self._pause_event.wait()          # pause 时阻塞在此
            if not self._running:
                break
            time.sleep(1)
            if not self._running:
                break
            self.remaining -= 1
            self._emit("tick", self.remaining)

        if self._running and self.remaining <= 0:
            self._running = False
            self._emit("complete", self.state)

    # ---- 控制 ----

    def pause(self):
        self._pause_event.clear()

    def resume(self):
        self._pause_event.set()

    def reset(self):
        self._running = False
        self._pause_event.set()       # 释放可能阻塞的线程
        self.state = "idle"
        self.remaining = 0
        self.pomodoro_count = 0
        self._emit("state_change", self.state)
        self._emit("tick", 0)

    def skip(self):
        """跳过当前阶段，强制触发完成。"""
        self._running = False
        self._pause_event.set()
        self.remaining = 0
        self._emit("complete", self.state)

    # ---- 便捷属性 ----

    @property
    def is_running(self):
        return self._running

    @property
    def is_paused(self):
        return not self._pause_event.is_set() and self._running


# ============================================================
# TrayManager — 系统托盘
# ============================================================
class TrayManager:
    """管理 pystray 系统托盘图标和菜单。"""

    def __init__(self, app):
        self.app = app      # PomodoroApp 引用
        self.icon = None

    # ---- 菜单构建 ----

    def _build_menu(self):
        timer = self.app.timer

        def mk(cb):
            """包装回调：调度到 tkinter 主线程。"""
            return lambda: self.app.root.after(0, cb)

        items = [
            pystray.MenuItem("📋 显示窗口", mk(self.app.show_window), default=True),
            pystray.Menu.SEPARATOR,
        ]

        if timer.state == "idle":
            items.append(pystray.MenuItem("▶ 开始工作", mk(self.app.on_start)))
        elif timer.is_paused:
            items.append(pystray.MenuItem("▶ 继续", mk(self.app.on_start)))
            items.append(pystray.MenuItem("⏭ 跳过", mk(self.app.on_skip)))
            items.append(pystray.MenuItem("⏹ 重置", mk(self.app.on_reset)))
        elif timer.is_running:
            items.append(pystray.MenuItem("⏸ 暂停", mk(self.app.on_pause)))
            items.append(pystray.MenuItem("⏭ 跳过", mk(self.app.on_skip)))
            items.append(pystray.MenuItem("⏹ 重置", mk(self.app.on_reset)))

        items.extend([
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("❌ 退出", mk(self.app.quit_app)),
        ])
        return pystray.Menu(*items)

    def _refresh_menu(self):
        if self.icon:
            self.icon.menu = self._build_menu()

    # ---- 托盘生命周期 ----

    def start(self):
        if not PYSTRAY_AVAILABLE:
            return
        icon_img = create_tomato_icon("gray", 64)
        self.icon = pystray.Icon(
            "pomodoro_tray",
            icon_img,
            "🍅 番茄钟 - 就绪",
            menu=self._build_menu(),
        )
        t = threading.Thread(target=self.icon.run, daemon=True)
        t.start()

    def stop(self):
        if self.icon:
            self.icon.stop()
            self.icon = None

    def set_tooltip(self, text):
        if self.icon:
            self.icon.title = text

    def set_state_icon(self, state):
        if not self.icon:
            return
        color = {"idle": "gray", "working": "red",
                 "short_break": "green", "long_break": "green"}.get(state, "gray")
        self.icon.icon = create_tomato_icon(color, 64)
        self._refresh_menu()

    def notify(self, title, message):
        if self.icon and hasattr(self.icon, "notify"):
            try:
                self.icon.notify(message, title)
            except Exception:
                pass


# ============================================================
# PomodoroApp — 主界面
# ============================================================
class PomodoroApp:
    """tkinter 主窗口，组装所有组件。"""

    STATE_LABELS = {
        "idle":        "🍅 番茄钟",
        "working":     "🔴 专注工作中…",
        "short_break": "🟢 短休息",
        "long_break":  "🟢 长休息",
    }

    def __init__(self):
        self.root = tk.Tk()
        self.root.title("🍅 番茄钟")
        self.root.geometry("400x460")
        self.root.resizable(False, False)
        self.root.configure(bg="#FAFAFA")

        # 组件
        self.stats = StatsManager()
        self.timer = TimerEngine()
        self.tray = TrayManager(self)

        # 定时器回调 → 调度到主线程
        self.timer.on("tick",         lambda r: self.root.after(0, self._on_tick, r))
        self.timer.on("state_change", lambda s: self.root.after(0, self._on_state_change, s))
        self.timer.on("complete",     lambda s: self.root.after(0, self._on_complete, s))

        # 窗口状态
        self.always_on_top = tk.BooleanVar(value=False)

        self._build_ui()
        self._refresh_all()

        # 关闭 → 隐藏到托盘
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ================================================================
    # UI 构建
    # ================================================================

    def _build_ui(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TButton", font=("Microsoft YaHei UI", 10))
        style.configure("TLabel", font=("Microsoft YaHei UI", 10), background="#FAFAFA")
        style.configure("TLabelframe", background="#FAFAFA")
        style.configure("TLabelframe.Label", font=("Microsoft YaHei UI", 10, "bold"), background="#FAFAFA")

        pad = {"padx": 20, "pady": 4}

        # ---- 状态标题 ----
        self.lbl_state = ttk.Label(self.root, text="", font=("Microsoft YaHei UI", 13, "bold"))
        self.lbl_state.pack(pady=(15, 2))

        # ---- 倒计时 ----
        timer_frame = tk.Frame(self.root, bg="#F0F0F0", highlightthickness=1,
                               highlightbackground="#DDDDDD")
        timer_frame.pack(pady=8, ipadx=20, ipady=10)

        self.lbl_timer = tk.Label(
            timer_frame, text="25:00",
            font=("Consolas", 58, "bold"),
            fg="#333333", bg="#F0F0F0",
        )
        self.lbl_timer.pack()

        # ---- 进度条 ----
        self.progress = ttk.Progressbar(self.root, length=320, mode="determinate")
        self.progress.pack(pady=5)

        # ---- 番茄计数 ----
        self.lbl_session = ttk.Label(self.root, text="")
        self.lbl_session.pack()

        # ---- 按钮区 ----
        btn_frame = ttk.Frame(self.root)
        btn_frame.pack(pady=12)

        self.btn_start = ttk.Button(btn_frame, text="▶ 开始工作", command=self.on_start, width=11)
        self.btn_start.pack(side=tk.LEFT, padx=4)

        self.btn_pause = ttk.Button(btn_frame, text="⏸ 暂停", command=self.on_pause, width=8, state=tk.DISABLED)
        self.btn_pause.pack(side=tk.LEFT, padx=4)

        self.btn_skip = ttk.Button(btn_frame, text="⏭ 跳过", command=self.on_skip, width=8, state=tk.DISABLED)
        self.btn_skip.pack(side=tk.LEFT, padx=4)

        self.btn_reset = ttk.Button(btn_frame, text="⏹ 重置", command=self.on_reset, width=8, state=tk.DISABLED)
        self.btn_reset.pack(side=tk.LEFT, padx=4)

        # ---- 置顶 + 退出 ----
        opt_frame = ttk.Frame(self.root)
        opt_frame.pack(pady=4)
        ttk.Checkbutton(
            opt_frame, text="📌 窗口置顶",
            variable=self.always_on_top,
            command=self._toggle_on_top,
        ).pack(side=tk.LEFT, padx=10)
        ttk.Button(opt_frame, text="退出程序", command=self.quit_app, width=9).pack(side=tk.LEFT, padx=10)

        # ---- 统计区 ----
        stats_frame = ttk.LabelFrame(self.root, text="📊 今日统计", padding=8)
        stats_frame.pack(fill=tk.X, padx=20, pady=(8, 4))

        self.lbl_today = ttk.Label(stats_frame, text="", font=("Microsoft YaHei UI", 12, "bold"))
        self.lbl_today.pack(side=tk.LEFT, padx=10)

        ttk.Button(stats_frame, text="📅 本周", command=self._show_week_popup, width=7).pack(side=tk.RIGHT, padx=10)

        self._update_stats_label()

    # ================================================================
    # 界面刷新
    # ================================================================

    def _refresh_all(self):
        """根据当前 timer 状态刷新整个界面。"""
        self._refresh_timer_display()
        self._refresh_buttons()
        self._refresh_session_label()
        self._refresh_tray()

    def _refresh_timer_display(self):
        timer = self.timer

        if timer.state == "idle":
            text = f"{WORK_MINUTES:02d}:00"
            self.lbl_timer.config(text=text, fg="#555555", bg="#F0F0F0")
            self.progress.config(value=0)
        else:
            self.lbl_timer.config(text=self._fmt(timer.remaining))

            if timer.state == "working":
                self.lbl_timer.config(fg="#C0392B", bg="#FDEDEC")
                total = WORK_DURATION
            elif timer.state == "short_break":
                self.lbl_timer.config(fg="#27AE60", bg="#EAFAF1")
                total = SHORT_BREAK_DURATION
            else:  # long_break
                self.lbl_timer.config(fg="#1E8449", bg="#EAFAF1")
                total = LONG_BREAK_DURATION

            elapsed = total - timer.remaining
            self.progress.config(value=(elapsed / total) * 100)

        self.lbl_state.config(text=self.STATE_LABELS.get(timer.state, ""))

    def _refresh_buttons(self):
        timer = self.timer

        if timer.state == "idle":
            self.btn_start.config(text="▶ 开始工作", state=tk.NORMAL)
            self.btn_pause.config(state=tk.DISABLED)
            self.btn_skip.config(state=tk.DISABLED)
            self.btn_reset.config(state=tk.DISABLED)
        elif timer.is_paused:
            self.btn_start.config(text="▶ 继续", state=tk.NORMAL)
            self.btn_pause.config(state=tk.DISABLED)
            self.btn_skip.config(state=tk.NORMAL)
            self.btn_reset.config(state=tk.NORMAL)
        elif timer.is_running:
            self.btn_start.config(state=tk.DISABLED)
            self.btn_pause.config(state=tk.NORMAL)
            self.btn_skip.config(state=tk.NORMAL)
            self.btn_reset.config(state=tk.NORMAL)

    def _refresh_session_label(self):
        timer = self.timer
        if timer.pomodoro_count > 0:
            next_break = "长休息(15分钟)" if timer.pomodoro_count % POMODOROS_PER_LONG_BREAK == 0 else "短休息(5分钟)"
            self.lbl_session.config(
                text=f"本轮已完成 🍅 × {timer.pomodoro_count}  |  下一个休息: {next_break}"
            )
        else:
            self.lbl_session.config(text="")

    def _refresh_tray(self):
        timer = self.timer
        if timer.state == "idle":
            tip = "🍅 番茄钟 - 就绪"
        elif timer.is_paused:
            tip = f"⏸ 已暂停 - {self._fmt(timer.remaining)}"
        else:
            cn = {"working": "工作中", "short_break": "短休息", "long_break": "长休息"}.get(timer.state, "")
            tip = f"{cn} - {self._fmt(timer.remaining)}"
        self.tray.set_tooltip(tip)
        self.tray.set_state_icon(timer.state)

    def _update_stats_label(self):
        self.lbl_today.config(text=f"今日完成: 🍅 × {self.stats.get_today_count()}")

    # ================================================================
    # 定时器回调（均已在主线程）
    # ================================================================

    def _on_tick(self, remaining):
        self._refresh_all()

    def _on_state_change(self, new_state):
        self._refresh_all()

    def _on_complete(self, finished_state):
        # 声音在子线程播放，避免阻塞 UI
        threading.Thread(target=_play_notification_sound, daemon=True).start()

        if finished_state == "working":
            self.stats.add_pomodoro()
            self._update_stats_label()
            self.tray.notify("🍅 番茄钟", "工作完成！休息一下吧～")
            self.timer.start_break()
        elif finished_state in ("short_break", "long_break"):
            self.tray.notify("🍅 番茄钟", "休息结束！开始新的番茄吧～")
            self.timer.start_work()

        self._refresh_all()

    # ================================================================
    # 按钮事件
    # ================================================================

    def on_start(self):
        timer = self.timer
        if timer.state == "idle":
            timer.start_work()
        elif timer.is_paused:
            timer.resume()
        self._refresh_all()

    def on_pause(self):
        self.timer.pause()
        self._refresh_all()

    def on_skip(self):
        self.timer.skip()
        self._refresh_all()

    def on_reset(self):
        self.timer.reset()
        self._refresh_all()

    def _toggle_on_top(self):
        self.root.attributes("-topmost", self.always_on_top.get())

    # ================================================================
    # 窗口管理
    # ================================================================

    def _on_close(self):
        """窗口关闭 → 最小化到托盘（如可用），否则直接退出。"""
        if PYSTRAY_AVAILABLE:
            self.root.withdraw()
            self.tray.notify("🍅 番茄钟", "已最小化到系统托盘，计时继续运行中")
        else:
            self.quit_app()

    def show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def quit_app(self):
        self.timer.reset()
        self.tray.stop()
        self.root.destroy()

    # ================================================================
    # 统计弹窗
    # ================================================================

    def _show_week_popup(self):
        summary = self.stats.get_week_summary()

        win = tk.Toplevel(self.root)
        win.title("📅 本周番茄统计")
        win.geometry("300x300")
        win.resizable(False, False)
        win.transient(self.root)

        # 居中
        win.update_idletasks()
        px = self.root.winfo_x() + (self.root.winfo_width() - 300) // 2
        py = self.root.winfo_y() + (self.root.winfo_height() - 300) // 2
        win.geometry(f"+{px}+{py}")

        ttk.Label(win, text="最近 7 天", font=("Microsoft YaHei UI", 13, "bold")).pack(pady=12)

        body = ttk.Frame(win)
        body.pack(padx=25, pady=5, fill=tk.BOTH, expand=True)

        total_week = 0
        for label, count in summary:
            total_week += count
            row = ttk.Frame(body)
            row.pack(fill=tk.X, pady=4)

            ttk.Label(row, text=f"{label} 周{label[-1]}", width=10, anchor=tk.W).pack(side=tk.LEFT)

            bar = "█" * min(count, 20) if count > 0 else "·"
            ttk.Label(row, text=f"{bar}  {count}", anchor=tk.W).pack(side=tk.LEFT, padx=6)

        ttk.Label(win, text=f"本周合计: 🍅 × {total_week}",
                  font=("Microsoft YaHei UI", 11, "bold")).pack(pady=8)
        ttk.Button(win, text="关闭", command=win.destroy).pack(pady=8)

    # ================================================================
    # 启动
    # ================================================================

    def run(self):
        self.tray.start()
        self.root.mainloop()

    # ================================================================
    # 工具
    # ================================================================

    @staticmethod
    def _fmt(seconds):
        m, s = divmod(seconds, 60)
        return f"{m:02d}:{s:02d}"


# ============================================================
# 声音通知
# ============================================================
def _play_notification_sound():
    """播放提示音（线程安全，可任意线程调用）。"""
    try:
        winsound.MessageBeep(winsound.MB_ICONINFORMATION)
        # 三段提示音
        for freq in (800, 1000, 800):
            winsound.Beep(freq, 200)
            time.sleep(0.08)
    except Exception:
        pass


# ============================================================
# 入口
# ============================================================
def main():
    app = PomodoroApp()
    app.run()


if __name__ == "__main__":
    main()
