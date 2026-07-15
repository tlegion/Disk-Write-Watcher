from __future__ import annotations

import argparse
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

from process_disk_write_watcher.gui_support import (
    GuiMonitorConfig,
    GuiProcessManager,
    GuiRuntimeState,
    format_alert_popup,
    format_timestamp,
    interval_label,
    labels_for,
    load_gui_view_model,
    load_gui_view_model_for_runtime,
    new_alert_rows_for_popup,
    parse_interval_label,
    refresh_codex_storage_diagnostic,
    save_gui_summary,
    sort_process_rows,
)
from process_disk_write_watcher.paths import project_root
from process_disk_write_watcher.gui_theme import configure_gui_style, text_widget_options


STATUS_IDLE = "未运行"
STATUS_RUNNING = "运行中"
STATUS_STOPPING = "停止中"
STATUS_ERROR = "错误"
LANGUAGE_DISPLAY = {"中文": "zh", "English": "en"}
LANGUAGE_NAME = {value: key for key, value in LANGUAGE_DISPLAY.items()}
PROCESS_SORTABLE_COLUMNS = ("app_process", "window_write", "write_rate", "total_24h")


class DiskWriteWatcherApp:
    def __init__(self, root: Path | str | None) -> None:
        self.project_root = project_root(root)
        self.manager = GuiProcessManager(self.project_root)
        self.window = tk.Tk()
        self.window.geometry("1180x800")
        self.window.minsize(1000, 660)

        self.language = tk.StringVar(value="中文")
        self.runtime_status = tk.StringVar(value=STATUS_IDLE)
        self.started_at = tk.StringVar(value="")
        self.latest_summary = tk.StringVar(value="")
        self.next_summary = tk.StringVar(value="")
        self.process_state = tk.StringVar(value="")
        self.codex_state = tk.StringVar(value="")
        self.filter_text = tk.StringVar(value="")
        self.sample_interval = tk.StringVar(value="")
        self.summary_interval = tk.StringVar(value="")
        self.process_enabled = tk.BooleanVar(value=True)
        self.codex_enabled = tk.BooleanVar(value=True)
        self.auto_refresh = tk.BooleanVar(value=True)
        self.auto_refresh_interval = tk.StringVar(value="")
        self.card_vars: dict[str, tuple[tk.StringVar, tk.StringVar, tk.StringVar]] = {}
        self.text_widgets: dict[str, object] = {}
        self.notebook_tabs: dict[str, tk.Widget] = {}
        self.enum_selectors: dict[str, tuple[tk.Menu, tk.StringVar, object | None]] = {}
        self.current_snapshot: dict[str, object] = {}
        self.codex_storage_snapshot: dict[str, object] | None = None
        self._auto_refresh_after_id: str | None = None
        self._shown_alert_keys: set[str] = set()
        self._alert_popup_initial_load_done = False
        self.last_refresh_error: Exception | None = None
        self._process_sort_column: str | None = None
        self._process_sort_descending = False

        self._configure_style()
        self._set_interval_labels()
        self._build_ui()
        self._apply_language()
        self.refresh()
        self._schedule_auto_refresh()

    @property
    def language_code(self) -> str:
        return LANGUAGE_DISPLAY.get(self.language.get(), "zh")

    @property
    def labels(self) -> dict[str, str]:
        return labels_for(self.language_code)

    def _t(self, key: str) -> str:
        return self.labels[key]

    def _configure_style(self) -> None:
        configure_gui_style(window=self.window, style=ttk.Style())

    def _set_interval_labels(self) -> None:
        language = self.language_code
        sample = parse_interval_label(self.sample_interval.get()) if self.sample_interval.get() else 60
        summary = parse_interval_label(self.summary_interval.get()) if self.summary_interval.get() else 300
        refresh = parse_interval_label(self.auto_refresh_interval.get()) if self.auto_refresh_interval.get() else 15
        self.sample_interval.set(interval_label(sample, language, test=(sample == 60)))
        self.summary_interval.set(interval_label(summary, language))
        self.auto_refresh_interval.set(interval_label(refresh, language))

    def _runtime_state(self) -> GuiRuntimeState:
        alive = set(self.manager.alive_kinds())
        process_monitor = self.manager.monitors.get("process") if "process" in alive else None
        codex_monitor = self.manager.monitors.get("codex") if "codex" in alive else None
        active_monitors = [monitor for monitor in (process_monitor, codex_monitor) if monitor is not None]
        started_at = min((monitor.started_at for monitor in active_monitors), default=None)
        return GuiRuntimeState(
            process_alive=process_monitor is not None,
            codex_alive=codex_monitor is not None,
            started_at=started_at,
            summary_every=min((monitor.summary_every for monitor in active_monitors), default=300),
            process_started_at=process_monitor.started_at if process_monitor is not None else None,
            codex_started_at=codex_monitor.started_at if codex_monitor is not None else None,
            process_summary_every=process_monitor.summary_every if process_monitor is not None else None,
            codex_summary_every=codex_monitor.summary_every if codex_monitor is not None else None,
            process_interval=process_monitor.interval if process_monitor is not None else None,
            codex_interval=codex_monitor.interval if codex_monitor is not None else None,
        )

    def _build_ui(self) -> None:
        self.window.columnconfigure(0, weight=1)
        self.window.rowconfigure(3, weight=1)

        header = ttk.Frame(self.window, padding=18, style="Section.TFrame")
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(1, weight=1)
        header.grid_configure(padx=16, pady=(16, 8))
        title = ttk.Label(header, style="Header.TLabel")
        title.grid(row=0, column=0, sticky="w")
        self.text_widgets["title"] = title

        buttons = ttk.Frame(header, style="Section.TFrame")
        buttons.grid(row=0, column=1, sticky="e")
        for key, command in (
            ("start", self.start_monitor),
            ("stop", self.stop_monitor),
            ("refresh", self.refresh),
            ("save_summary", self.save_summary),
        ):
            button = ttk.Button(buttons, command=command)
            button.pack(side="left", padx=(6, 0))
            self.text_widgets[key] = button

        status_grid = ttk.Frame(header, style="Section.TFrame")
        status_grid.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(14, 0))
        for column in range(5):
            status_grid.columnconfigure(column, weight=1)
        status_defs = [
            ("status", self.runtime_status),
            ("started_at", self.started_at),
            ("latest_summary", self.latest_summary),
            ("next_summary", self.next_summary),
        ]
        for column, (key, variable) in enumerate(status_defs):
            box = ttk.Frame(status_grid, padding=(0, 0, 18, 0), style="Section.TFrame")
            box.grid(row=0, column=column, sticky="ew")
            label = ttk.Label(box, style="Label.TLabel")
            label.pack(anchor="w")
            ttk.Label(box, textvariable=variable, style="Value.TLabel").pack(anchor="w", pady=(3, 0))
            self.text_widgets[f"{key}_label"] = label
        runtime_box = ttk.Frame(status_grid, padding=(0, 0, 18, 0), style="Section.TFrame")
        runtime_box.grid(row=0, column=4, sticky="ew")
        ttk.Label(runtime_box, textvariable=self.process_state, style="Value.TLabel").pack(anchor="w")
        ttk.Label(runtime_box, textvariable=self.codex_state, style="Value.TLabel").pack(anchor="w", pady=(4, 0))

        cards = ttk.Frame(self.window, padding=(16, 8, 16, 8), style="App.TFrame")
        cards.grid(row=1, column=0, sticky="ew")
        for column in range(5):
            cards.columnconfigure(column, weight=1, uniform="cards")
        card_defs = [
            "top_write_delta",
            "top_write_rate",
            "top_rolling_total",
            "codex_db",
            "logical_group",
        ]
        for column, key in enumerate(card_defs):
            frame = ttk.Frame(cards, padding=14, style="Section.TFrame")
            frame.grid(row=0, column=column, sticky="nsew", padx=5)
            title_var = tk.StringVar(value="")
            name_var = tk.StringVar(value="-")
            value_var = tk.StringVar(value="-")
            hint_var = tk.StringVar(value="")
            self.card_vars[key] = (name_var, value_var, hint_var)
            ttk.Label(frame, textvariable=title_var, style="CardTitle.TLabel").pack(anchor="w")
            ttk.Label(frame, textvariable=name_var, style="CardName.TLabel").pack(anchor="w", pady=(10, 0))
            ttk.Label(frame, textvariable=value_var, style="CardValue.TLabel").pack(anchor="w", pady=(4, 0))
            ttk.Label(frame, textvariable=hint_var, style="CardHint.TLabel").pack(anchor="w", pady=(8, 0))
            self.text_widgets[f"card_{key}_title_var"] = title_var

        controls = ttk.Frame(self.window, padding=(16, 4, 16, 10), style="App.TFrame")
        controls.grid(row=2, column=0, sticky="ew")
        for column in range(3):
            controls.columnconfigure(column, weight=1, uniform="control_groups")

        monitor_group = ttk.LabelFrame(controls, padding=10)
        monitor_group.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.text_widgets["monitor_options_group"] = monitor_group
        process_check = ttk.Checkbutton(monitor_group, variable=self.process_enabled)
        process_check.grid(row=0, column=0, sticky="w", pady=3)
        codex_check = ttk.Checkbutton(monitor_group, variable=self.codex_enabled)
        codex_check.grid(row=1, column=0, sticky="w", pady=3)
        self.text_widgets["process_monitor"] = process_check
        self.text_widgets["codex_diagnostics"] = codex_check

        timing_group = ttk.LabelFrame(controls, padding=10)
        timing_group.grid(row=0, column=1, sticky="nsew", padx=8)
        self.text_widgets["timing_group"] = timing_group
        sample_label = ttk.Label(timing_group)
        sample_label.grid(row=0, column=0, sticky="w", pady=3)
        sample_selector = self._enum_selector(timing_group, "sample_interval", self.sample_interval)
        sample_selector.grid(row=0, column=1, sticky="w", padx=(10, 0), pady=3)
        summary_label = ttk.Label(timing_group)
        summary_label.grid(row=1, column=0, sticky="w", pady=3)
        summary_selector = self._enum_selector(timing_group, "summary_interval", self.summary_interval)
        summary_selector.grid(row=1, column=1, sticky="w", padx=(10, 0), pady=3)
        refresh_label = ttk.Label(timing_group)
        refresh_label.grid(row=2, column=0, sticky="w", pady=3)
        refresh_selector = self._enum_selector(timing_group, "refresh_interval", self.auto_refresh_interval)
        refresh_selector.grid(row=2, column=1, sticky="w", padx=(10, 0), pady=3)
        self.text_widgets["sample_interval_label"] = sample_label
        self.text_widgets["summary_interval_label"] = summary_label
        self.text_widgets["refresh_interval_label"] = refresh_label
        self.text_widgets["sample_interval_selector"] = sample_selector
        self.text_widgets["summary_interval_selector"] = summary_selector
        self.text_widgets["refresh_interval_selector"] = refresh_selector

        display_group = ttk.LabelFrame(controls, padding=10)
        display_group.grid(row=0, column=2, sticky="nsew", padx=(8, 0))
        display_group.columnconfigure(1, weight=1)
        self.text_widgets["display_group"] = display_group
        filter_label = ttk.Label(display_group)
        filter_label.grid(row=0, column=0, sticky="w", pady=3)
        filter_entry = ttk.Entry(display_group, textvariable=self.filter_text)
        filter_entry.grid(row=0, column=1, sticky="ew", padx=(10, 0), pady=3)
        filter_entry.bind("<Return>", lambda _event: self.refresh())
        language_label = ttk.Label(display_group)
        language_label.grid(row=1, column=0, sticky="w", pady=3)
        language_selector = self._enum_selector(
            display_group,
            "language",
            self.language,
            on_select=self._change_language,
        )
        self._set_enum_selector_values("language", tuple(LANGUAGE_DISPLAY.keys()))
        language_selector.grid(row=1, column=1, sticky="w", padx=(10, 0), pady=3)
        auto_check = ttk.Checkbutton(display_group, variable=self.auto_refresh, command=self._schedule_auto_refresh)
        auto_check.grid(row=2, column=0, columnspan=2, sticky="w", pady=3)
        self.text_widgets["filter_label"] = filter_label
        self.text_widgets["language_label"] = language_label
        self.text_widgets["auto_refresh"] = auto_check

        notebook = ttk.Notebook(self.window)
        notebook.grid(row=3, column=0, sticky="nsew", padx=16, pady=(0, 16))
        self.notebook = notebook
        self.process_table = self._tree_tab(
            notebook,
            "process_ranking",
            ("app_process", "window_write", "write_rate", "total_24h", "pid"),
        )
        for column in PROCESS_SORTABLE_COLUMNS:
            self.process_table.heading(
                column,
                command=lambda selected_column=column: self._toggle_process_sort(selected_column),
            )
        self.codex_table = self._codex_tab(notebook)
        self.alerts_table = self._tree_tab(
            notebook,
            "alerts",
            ("timestamp", "type", "app", "observed", "threshold", "action"),
        )
        raw_frame = ttk.Frame(notebook, style="Section.TFrame")
        raw_frame.rowconfigure(0, weight=1)
        raw_frame.columnconfigure(0, weight=1)
        self.raw_text = tk.Text(raw_frame, wrap="none", height=10, **text_widget_options())
        self.raw_text.grid(row=0, column=0, sticky="nsew")
        raw_scroll = ttk.Scrollbar(raw_frame, orient="vertical", command=self.raw_text.yview)
        raw_scroll.grid(row=0, column=1, sticky="ns")
        self.raw_text.configure(yscrollcommand=raw_scroll.set)
        notebook.add(raw_frame, text="")
        self.notebook_tabs["raw_summary"] = raw_frame

    def _enum_selector(
        self,
        parent: tk.Misc,
        key: str,
        variable: tk.StringVar,
        *,
        on_select: object | None = None,
    ) -> ttk.Menubutton:
        selector = ttk.Menubutton(parent, textvariable=variable, width=14)
        menu = tk.Menu(selector, tearoff=False)
        selector.configure(menu=menu)
        self.enum_selectors[key] = (menu, variable, on_select)
        return selector

    def _set_enum_selector_values(self, key: str, values: tuple[str, ...]) -> None:
        menu, variable, on_select = self.enum_selectors[key]
        menu.delete(0, "end")
        for value in values:
            menu.add_radiobutton(label=value, value=value, variable=variable, command=on_select)

    def _codex_tab(self, notebook: ttk.Notebook) -> ttk.Treeview:
        frame = ttk.Frame(notebook, style="Section.TFrame")
        frame.rowconfigure(3, weight=1)
        frame.columnconfigure(0, weight=1)
        title = ttk.Label(frame, style="CardTitle.TLabel")
        title.grid(row=0, column=0, sticky="w", padx=8, pady=(8, 2))
        self.text_widgets["codex_file_size_watch_label"] = title
        tree_frame = ttk.Frame(frame, style="Section.TFrame")
        tree_frame.grid(row=1, column=0, sticky="ew", padx=8)
        tree_frame.columnconfigure(0, weight=1)
        columns = ("path", "exists", "size", "delta", "net_change", "same_size_mtime_count")
        tree = ttk.Treeview(tree_frame, columns=columns, show="headings", height=4)
        for column in columns:
            tree.heading(column, text="")
            tree.column(column, width=180 if column == "path" else 120, stretch=True)
        tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(tree_frame, orient="vertical", command=tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        tree.configure(yscrollcommand=scroll.set)

        action_row = ttk.Frame(frame, style="Section.TFrame")
        action_row.grid(row=2, column=0, sticky="ew", padx=8, pady=(8, 2))
        refresh_button = ttk.Button(action_row, command=self.refresh_codex_diagnostics)
        refresh_button.pack(side="left")
        hint = ttk.Label(action_row, style="Label.TLabel")
        hint.pack(side="left", padx=(12, 0))
        self.text_widgets["refresh_codex_diagnostics"] = refresh_button
        self.text_widgets["codex_file_size_watch_hint"] = hint

        self.codex_storage_text = tk.Text(frame, wrap="word", height=8, **text_widget_options())
        self.codex_storage_text.grid(row=3, column=0, sticky="nsew", padx=8, pady=(0, 8))
        notebook.add(frame, text="")
        self.notebook_tabs["codex_diagnostics"] = frame
        return tree

    def _tree_tab(self, notebook: ttk.Notebook, tab_key: str, columns: tuple[str, ...]) -> ttk.Treeview:
        frame = ttk.Frame(notebook, style="Section.TFrame")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        tree = ttk.Treeview(frame, columns=columns, show="headings")
        for column in columns:
            tree.heading(column, text="")
            width = 180 if column in {"app_process", "path", "action"} else 120
            tree.column(column, width=width, stretch=True)
        tree.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        tree.configure(yscrollcommand=scroll.set)
        notebook.add(frame, text="")
        self.notebook_tabs[tab_key] = frame
        return tree

    def _apply_language(self) -> None:
        labels = self.labels
        self.window.title(labels["title"])
        for key in ("title", "start", "stop", "refresh", "save_summary"):
            widget = self.text_widgets.get(key)
            if widget is not None:
                widget.configure(text=labels[key])  # type: ignore[attr-defined]
        for key in ("status", "started_at", "latest_summary", "next_summary"):
            widget = self.text_widgets.get(f"{key}_label")
            if widget is not None:
                widget.configure(text=labels[key])  # type: ignore[attr-defined]

        group_map = {
            "monitor_options_group": "monitor_options",
            "timing_group": "timing",
            "display_group": "display",
        }
        for widget_key, label_key in group_map.items():
            widget = self.text_widgets.get(widget_key)
            if widget is not None:
                widget.configure(text=labels[label_key])  # type: ignore[attr-defined]

        control_map = {
            "process_monitor": "process_monitor",
            "codex_diagnostics": "codex_diagnostics",
            "auto_refresh": "auto_refresh",
            "sample_interval_label": "sample_interval",
            "summary_interval_label": "summary_interval",
            "refresh_interval_label": "refresh_interval",
            "filter_label": "filter",
            "language_label": "language",
            "refresh_codex_diagnostics": "refresh_codex_diagnostics",
            "codex_file_size_watch_label": "codex_file_size_watch",
            "codex_file_size_watch_hint": "codex_file_size_watch_hint",
        }
        for widget_key, label_key in control_map.items():
            widget = self.text_widgets.get(widget_key)
            if widget is not None:
                widget.configure(text=labels[label_key])  # type: ignore[attr-defined]

        self._set_enum_selector_values(
            "sample_interval",
            (interval_label(60, self.language_code, test=True), interval_label(300, self.language_code)),
        )
        self._set_enum_selector_values(
            "summary_interval",
            (
                interval_label(60, self.language_code, test=True),
                interval_label(300, self.language_code),
                interval_label(1800, self.language_code),
            ),
        )
        self._set_enum_selector_values(
            "refresh_interval",
            (
                interval_label(5, self.language_code),
                interval_label(15, self.language_code),
                interval_label(60, self.language_code),
            ),
        )

        for key, frame in self.notebook_tabs.items():
            self.notebook.tab(frame, text=labels[key])
        for tree in (self.process_table, self.codex_table, self.alerts_table):
            for column in tree["columns"]:
                tree.heading(column, text=labels[column])
        self._update_process_sort_headings()

        self._set_interval_labels()
        self.refresh()

    def _change_language(self) -> None:
        self._apply_language()

    def start_monitor(self) -> None:
        try:
            config = GuiMonitorConfig(
                process_enabled=self.process_enabled.get(),
                codex_enabled=self.codex_enabled.get(),
                interval=parse_interval_label(self.sample_interval.get()),
                summary_every=parse_interval_label(self.summary_interval.get()),
            )
            result = self.manager.start(config)
            self.manager.refresh_exited()
            if any(value == "started" for value in result.values()):
                self.runtime_status.set(self._t("running"))
                first_monitor = next(iter(self.manager.monitors.values()), None)
                if first_monitor is not None:
                    self.started_at.set(format_timestamp(first_monitor.started_at))
            elif any(value == "already_running" for value in result.values()):
                self.runtime_status.set(self._t("running"))
            self.refresh()
        except Exception as exc:  # pragma: no cover - Tk callback guard
            self.runtime_status.set(self._t("error"))
            messagebox.showerror(self._t("start_error"), str(exc))

    def stop_monitor(self) -> None:
        try:
            self.manager.request_stop()
            self.runtime_status.set(self._t("stopping"))
            self._poll_stop(20)
        except Exception as exc:  # pragma: no cover - Tk callback guard
            self.runtime_status.set(self._t("error"))
            messagebox.showerror(self._t("stop_error"), str(exc))

    def _poll_stop(self, remaining_seconds: int) -> None:
        self.manager.refresh_exited()
        if not self.manager.alive_kinds():
            self.runtime_status.set(self._t("idle"))
            self.refresh()
            return
        if remaining_seconds <= 0:
            messagebox.showwarning(self._t("stop_warning_title"), self._t("stop_warning"))
            return
        self.manager.request_stop_if_alive()
        self.window.after(1000, lambda: self._poll_stop(remaining_seconds - 1))

    def refresh(self) -> None:
        self.manager.refresh_exited()
        runtime_state = self._runtime_state()
        if not runtime_state.any_alive and self.runtime_status.get() == self._t("running"):
            self.runtime_status.set(self._t("idle"))
        elif runtime_state.any_alive:
            self.runtime_status.set(self._t("running"))
        snapshot = load_gui_view_model_for_runtime(
            self.project_root,
            process_filter=self.filter_text.get(),
            language=self.language_code,
            runtime_state=runtime_state,
            runtime_status=self.runtime_status.get(),
            codex_storage_diagnostic=self.codex_storage_snapshot,
        )
        if snapshot["monitor_stalled"]:
            self.runtime_status.set(self._t("stalled"))
        self.current_snapshot = snapshot
        self.started_at.set(str(snapshot["started_at_display"] or self._t("empty")))
        self.latest_summary.set(str(snapshot["latest_summary_text"]))
        self.next_summary.set(str(snapshot["next_summary_text"]))
        runtime_lines = snapshot["runtime_lines"]  # type: ignore[index]
        self.process_state.set(str(runtime_lines[0]))
        self.codex_state.set(str(runtime_lines[1]))
        for key, (name_var, value_var, hint_var) in self.card_vars.items():
            card = snapshot["cards"][key]  # type: ignore[index]
            title_var = self.text_widgets[f"card_{key}_title_var"]
            title_var.set(str(card["title"]))  # type: ignore[attr-defined]
            name_var.set(str(card["name"]))  # type: ignore[index]
            value_var.set(str(card["value"]))  # type: ignore[index]
            hint_var.set(str(card["hint"]))  # type: ignore[index]

        self._render_process_rows(snapshot)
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
        self.codex_storage_text.configure(state="normal")
        self.codex_storage_text.delete("1.0", "end")
        self.codex_storage_text.insert("1.0", str(snapshot["codex_storage_text"]))
        self.codex_storage_text.configure(state="disabled")
        self._show_new_alert_popups(snapshot)

    def _show_new_alert_popups(self, snapshot: dict[str, object]) -> None:
        alert_rows = [row for row in snapshot.get("alert_rows", []) if isinstance(row, dict)]
        new_alerts = new_alert_rows_for_popup(
            alert_rows,
            self._shown_alert_keys,
            suppress_existing=not self._alert_popup_initial_load_done,
        )
        self._alert_popup_initial_load_done = True
        if not new_alerts:
            return
        title, body = format_alert_popup(new_alerts, self.language_code)
        messagebox.showwarning(title, body)

    def _replace_rows(self, tree: ttk.Treeview, rows: list[tuple[object, ...]]) -> None:
        for item in tree.get_children():
            tree.delete(item)
        for row in rows:
            tree.insert("", "end", values=row)

    def _toggle_process_sort(self, column: str) -> None:
        if column not in PROCESS_SORTABLE_COLUMNS:
            return
        if self._process_sort_column == column:
            self._process_sort_descending = not self._process_sort_descending
        else:
            self._process_sort_column = column
            self._process_sort_descending = column != "app_process"
        self._update_process_sort_headings()
        self._render_process_rows(self.current_snapshot)

    def _update_process_sort_headings(self) -> None:
        if not hasattr(self, "process_table"):
            return
        for column in PROCESS_SORTABLE_COLUMNS:
            label = self._t(column)
            if column == self._process_sort_column:
                label += " ▼" if self._process_sort_descending else " ▲"
            self.process_table.heading(column, text=label)

    def _render_process_rows(self, snapshot: dict[str, object]) -> None:
        raw_rows = snapshot.get("process_rows", [])
        rows = [row for row in raw_rows if isinstance(row, dict)] if isinstance(raw_rows, list) else []
        if self._process_sort_column is not None:
            rows = sort_process_rows(
                rows,
                self._process_sort_column,
                descending=self._process_sort_descending,
            )
        self._replace_rows(
            self.process_table,
            [
                (
                    row["display_name"],
                    row["window_write_label"],
                    row["write_rate_label"],
                    row["rolling_total_label"],
                    row["pids_label"],
                )
                for row in rows
            ],
        )

    def save_summary(self) -> None:
        try:
            path = save_gui_summary(self.project_root, self.current_snapshot)
            messagebox.showinfo(self._t("saved_title"), self._t("saved_message").format(path=path))
        except Exception as exc:  # pragma: no cover - Tk callback guard
            messagebox.showerror(self._t("save_error"), str(exc))

    def refresh_codex_diagnostics(self) -> None:
        self.codex_storage_snapshot = refresh_codex_storage_diagnostic()
        self.refresh()

    def _schedule_auto_refresh(self) -> None:
        if self._auto_refresh_after_id is not None:
            self.window.after_cancel(self._auto_refresh_after_id)
            self._auto_refresh_after_id = None
        if not self.auto_refresh.get():
            return
        interval_ms = parse_interval_label(self.auto_refresh_interval.get()) * 1000
        self._auto_refresh_after_id = self.window.after(interval_ms, self._auto_refresh_tick)

    def _auto_refresh_tick(self) -> None:
        self._auto_refresh_after_id = None
        try:
            self.refresh()
            self.last_refresh_error = None
        except Exception as exc:  # pragma: no cover - exercised with a GUI-free callback harness
            self.last_refresh_error = exc
            self.runtime_status.set(self._t("error"))
        finally:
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
