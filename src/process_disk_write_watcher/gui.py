from __future__ import annotations

import argparse
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

from process_disk_write_watcher.gui_support import (
    GuiMonitorConfig,
    GuiProcessManager,
    format_timestamp,
    load_gui_view_model,
    save_gui_summary,
)
from process_disk_write_watcher.paths import project_root


STATUS_IDLE = "未运行"
STATUS_RUNNING = "运行中"
STATUS_STOPPING = "停止中"
STATUS_ERROR = "错误"


class DiskWriteWatcherApp:
    def __init__(self, root: Path | str | None) -> None:
        self.project_root = project_root(root)
        self.manager = GuiProcessManager(self.project_root)
        self.window = tk.Tk()
        self.window.title("硬盘读写监控")
        self.window.geometry("1120x760")
        self.window.minsize(940, 620)

        self.runtime_status = tk.StringVar(value=STATUS_IDLE)
        self.started_at = tk.StringVar(value="")
        self.last_sample = tk.StringVar(value="")
        self.filter_text = tk.StringVar(value="")
        self.sample_interval = tk.StringVar(value="60")
        self.summary_interval = tk.StringVar(value="300")
        self.process_enabled = tk.BooleanVar(value=True)
        self.codex_enabled = tk.BooleanVar(value=True)
        self.auto_refresh = tk.BooleanVar(value=True)
        self.auto_refresh_interval = tk.StringVar(value="15")
        self.card_vars: dict[str, tuple[tk.StringVar, tk.StringVar]] = {}
        self.current_snapshot: dict[str, object] = {}
        self._auto_refresh_after_id: str | None = None

        self._build_ui()
        self.refresh()
        self._schedule_auto_refresh()

    def _build_ui(self) -> None:
        self.window.columnconfigure(0, weight=1)
        self.window.rowconfigure(3, weight=1)

        header = ttk.Frame(self.window, padding=14)
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(1, weight=1)
        ttk.Label(header, text="硬盘读写监控", font=("TkDefaultFont", 20, "bold")).grid(row=0, column=0, sticky="w")
        status_line = ttk.Frame(header)
        status_line.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        ttk.Label(status_line, text="状态:").pack(side="left")
        ttk.Label(status_line, textvariable=self.runtime_status).pack(side="left", padx=(4, 16))
        ttk.Label(status_line, text="Started at:").pack(side="left")
        ttk.Label(status_line, textvariable=self.started_at).pack(side="left", padx=(4, 16))
        ttk.Label(status_line, text="Last sample:").pack(side="left")
        ttk.Label(status_line, textvariable=self.last_sample).pack(side="left", padx=(4, 0))

        buttons = ttk.Frame(header)
        buttons.grid(row=0, column=1, sticky="e")
        ttk.Button(buttons, text="启动监控", command=self.start_monitor).pack(side="left", padx=4)
        ttk.Button(buttons, text="停止", command=self.stop_monitor).pack(side="left", padx=4)
        ttk.Button(buttons, text="刷新", command=self.refresh).pack(side="left", padx=4)
        ttk.Button(buttons, text="保存当前摘要", command=self.save_summary).pack(side="left", padx=4)

        cards = ttk.Frame(self.window, padding=(14, 2, 14, 8))
        cards.grid(row=1, column=0, sticky="ew")
        for column in range(4):
            cards.columnconfigure(column, weight=1, uniform="cards")
        card_defs = [
            ("top_write_delta", "最近写入窗口 Top App"),
            ("top_write_rate", "最近写速 Top App"),
            ("top_rolling_total", "Rolling 24h Top App total"),
            ("codex_db", "Codex DB size / churn"),
        ]
        for column, (key, title) in enumerate(card_defs):
            frame = ttk.LabelFrame(cards, text=title, padding=10)
            frame.grid(row=0, column=column, sticky="nsew", padx=4)
            name_var = tk.StringVar(value="-")
            value_var = tk.StringVar(value="-")
            self.card_vars[key] = (name_var, value_var)
            ttk.Label(frame, textvariable=name_var).pack(anchor="w")
            ttk.Label(frame, textvariable=value_var, font=("TkDefaultFont", 15, "bold")).pack(anchor="w", pady=(6, 0))

        controls = ttk.Frame(self.window, padding=(14, 4, 14, 10))
        controls.grid(row=2, column=0, sticky="ew")
        controls.columnconfigure(1, weight=1)
        ttk.Label(controls, text="Filter").grid(row=0, column=0, sticky="w")
        filter_entry = ttk.Entry(controls, textvariable=self.filter_text)
        filter_entry.grid(row=0, column=1, sticky="ew", padx=(6, 14))
        filter_entry.bind("<Return>", lambda _event: self.refresh())
        ttk.Label(controls, text="Sample").grid(row=0, column=2, sticky="w")
        ttk.Combobox(controls, textvariable=self.sample_interval, values=("60", "300"), width=8, state="readonly").grid(
            row=0, column=3, padx=(6, 14)
        )
        ttk.Label(controls, text="Summary").grid(row=0, column=4, sticky="w")
        ttk.Combobox(
            controls,
            textvariable=self.summary_interval,
            values=("300", "1800"),
            width=8,
            state="readonly",
        ).grid(row=0, column=5, padx=(6, 14))
        ttk.Checkbutton(controls, text="Process monitor", variable=self.process_enabled).grid(row=1, column=0, sticky="w")
        ttk.Checkbutton(controls, text="Codex churn", variable=self.codex_enabled).grid(row=1, column=1, sticky="w")
        ttk.Checkbutton(
            controls,
            text="Auto refresh",
            variable=self.auto_refresh,
            command=self._schedule_auto_refresh,
        ).grid(row=1, column=2, sticky="w")
        ttk.Label(controls, text="Refresh").grid(row=1, column=4, sticky="e")
        ttk.Combobox(
            controls,
            textvariable=self.auto_refresh_interval,
            values=("5", "15", "60"),
            width=8,
            state="readonly",
        ).grid(row=1, column=5, padx=(6, 14))

        notebook = ttk.Notebook(self.window)
        notebook.grid(row=3, column=0, sticky="nsew", padx=14, pady=(0, 14))
        self.process_table = self._tree_tab(
            notebook,
            "进程排行",
            ("App / Process", "Window Write", "Write Rate", "Rolling Total", "PIDs", "App Key"),
        )
        self.codex_table = self._tree_tab(
            notebook,
            "Codex Churn",
            ("Path", "Exists", "Size", "Delta", "Net Change", "Same-size mtime count"),
        )
        self.alerts_table = self._tree_tab(
            notebook,
            "Alerts",
            ("Timestamp", "Type", "App", "Observed", "Threshold", "Action"),
        )
        raw_frame = ttk.Frame(notebook)
        raw_frame.rowconfigure(0, weight=1)
        raw_frame.columnconfigure(0, weight=1)
        self.raw_text = tk.Text(raw_frame, wrap="none", height=10)
        self.raw_text.grid(row=0, column=0, sticky="nsew")
        raw_scroll = ttk.Scrollbar(raw_frame, orient="vertical", command=self.raw_text.yview)
        raw_scroll.grid(row=0, column=1, sticky="ns")
        self.raw_text.configure(yscrollcommand=raw_scroll.set)
        notebook.add(raw_frame, text="Raw Summary")

    def _tree_tab(self, notebook: ttk.Notebook, title: str, columns: tuple[str, ...]) -> ttk.Treeview:
        frame = ttk.Frame(notebook)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        tree = ttk.Treeview(frame, columns=columns, show="headings")
        for column in columns:
            tree.heading(column, text=column)
            tree.column(column, width=130, stretch=True)
        tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        tree.configure(yscrollcommand=scroll.set)
        notebook.add(frame, text=title)
        return tree

    def start_monitor(self) -> None:
        try:
            config = GuiMonitorConfig(
                process_enabled=self.process_enabled.get(),
                codex_enabled=self.codex_enabled.get(),
                interval=int(self.sample_interval.get()),
                summary_every=int(self.summary_interval.get()),
            )
            result = self.manager.start(config)
            self.manager.refresh_exited()
            if any(value == "started" for value in result.values()):
                self.runtime_status.set(STATUS_RUNNING)
                first_monitor = next(iter(self.manager.monitors.values()), None)
                if first_monitor is not None:
                    self.started_at.set(format_timestamp(first_monitor.started_at))
            elif any(value == "already_running" for value in result.values()):
                self.runtime_status.set(STATUS_RUNNING)
            self.refresh()
        except Exception as exc:  # pragma: no cover - Tk callback guard
            self.runtime_status.set(STATUS_ERROR)
            messagebox.showerror("启动失败", str(exc))

    def stop_monitor(self) -> None:
        try:
            self.manager.request_stop()
            self.runtime_status.set(STATUS_STOPPING)
            self._poll_stop(20)
        except Exception as exc:  # pragma: no cover - Tk callback guard
            self.runtime_status.set(STATUS_ERROR)
            messagebox.showerror("停止失败", str(exc))

    def _poll_stop(self, remaining_seconds: int) -> None:
        self.manager.refresh_exited()
        if not self.manager.alive_kinds():
            self.runtime_status.set(STATUS_IDLE)
            self.refresh()
            return
        if remaining_seconds <= 0:
            messagebox.showwarning("仍在停止", "监控进程尚未在 20 秒内退出。")
            return
        self.manager.request_stop_if_alive()
        self.window.after(1000, lambda: self._poll_stop(remaining_seconds - 1))

    def refresh(self) -> None:
        self.manager.refresh_exited()
        if self.runtime_status.get() == STATUS_RUNNING and not self.manager.alive_kinds():
            self.runtime_status.set(STATUS_IDLE)
        snapshot = load_gui_view_model(
            self.project_root,
            process_filter=self.filter_text.get(),
            runtime_status=self.runtime_status.get(),
        )
        self.current_snapshot = snapshot
        self.last_sample.set(str(snapshot["latest_sample_display"]))
        for key, (name_var, value_var) in self.card_vars.items():
            card = snapshot["cards"][key]  # type: ignore[index]
            name_var.set(str(card["name"]))  # type: ignore[index]
            value_var.set(str(card["value"]))  # type: ignore[index]

        self._replace_rows(
            self.process_table,
            [
                (
                    row["display_name"],
                    row["window_write_label"],
                    row["write_rate_label"],
                    row["rolling_total_label"],
                    row["pids_label"],
                    row["app_key"],
                )
                for row in snapshot["process_rows"]  # type: ignore[index]
            ],
        )
        self._replace_rows(
            self.codex_table,
            [
                (
                    row.get("path", ""),
                    row.get("exists", ""),
                    row.get("size_mib", ""),
                    row.get("size_delta_mib", ""),
                    row.get("net_change_mib", ""),
                    row.get("same_size_mtime_change_count", ""),
                )
                for row in snapshot["codex_rows"]  # type: ignore[index]
            ],
        )
        self._replace_rows(
            self.alerts_table,
            [
                (
                    row.get("timestamp", ""),
                    row.get("alert_type", ""),
                    row.get("display_name", row.get("app_key", "")),
                    row.get("observed_value", ""),
                    row.get("threshold", ""),
                    row.get("recommended_user_action", ""),
                )
                for row in snapshot["alert_rows"]  # type: ignore[index]
            ],
        )
        self.raw_text.configure(state="normal")
        self.raw_text.delete("1.0", "end")
        self.raw_text.insert("1.0", str(snapshot["raw_summary_text"]))
        self.raw_text.configure(state="disabled")

    def _replace_rows(self, tree: ttk.Treeview, rows: list[tuple[object, ...]]) -> None:
        for item in tree.get_children():
            tree.delete(item)
        for row in rows:
            tree.insert("", "end", values=row)

    def save_summary(self) -> None:
        try:
            path = save_gui_summary(self.project_root, self.current_snapshot)
            messagebox.showinfo("已保存", f"摘要已保存到:\n{path}")
        except Exception as exc:  # pragma: no cover - Tk callback guard
            messagebox.showerror("保存失败", str(exc))

    def _schedule_auto_refresh(self) -> None:
        if self._auto_refresh_after_id is not None:
            self.window.after_cancel(self._auto_refresh_after_id)
            self._auto_refresh_after_id = None
        if not self.auto_refresh.get():
            return
        interval_ms = int(self.auto_refresh_interval.get()) * 1000
        self._auto_refresh_after_id = self.window.after(interval_ms, self._auto_refresh_tick)

    def _auto_refresh_tick(self) -> None:
        self.refresh()
        self._schedule_auto_refresh()

    def run(self) -> None:
        self.window.mainloop()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m process_disk_write_watcher.gui")
    parser.add_argument("--root", help="Project root for runtime state, logs, and exports.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    app = DiskWriteWatcherApp(args.root)
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
