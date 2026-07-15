from __future__ import annotations

from typing import Any


APP_BACKGROUND = "#f3f4f6"
SURFACE = "#ffffff"
SURFACE_MUTED = "#e5e7eb"
TEXT = "#111827"
TEXT_MUTED = "#4b5563"
BORDER = "#d1d5db"
ACCENT = "#2563eb"
ACCENT_PRESSED = "#1d4ed8"
ACCENT_SOFT = "#dbeafe"


def configure_gui_style(*, window: Any, style: Any) -> None:
    """Apply a stable light theme instead of inheriting the OS appearance."""

    if "clam" in style.theme_names():
        style.theme_use("clam")

    window.configure(bg=APP_BACKGROUND)
    style.configure(".", background=APP_BACKGROUND, foreground=TEXT)
    style.configure("TFrame", background=APP_BACKGROUND)
    style.configure("App.TFrame", background=APP_BACKGROUND)
    style.configure("Section.TFrame", background=SURFACE, relief="flat")
    style.configure("TLabel", background=APP_BACKGROUND, foreground=TEXT)
    style.configure("TLabelframe", background=APP_BACKGROUND, foreground=TEXT, bordercolor=BORDER)
    style.configure("TLabelframe.Label", background=APP_BACKGROUND, foreground=TEXT)
    style.configure("TButton", background=SURFACE_MUTED, foreground=TEXT, bordercolor=BORDER, padding=(10, 6))
    style.map(
        "TButton",
        background=[("disabled", SURFACE_MUTED), ("pressed", ACCENT_PRESSED), ("active", ACCENT)],
        foreground=[("disabled", TEXT_MUTED), ("pressed", SURFACE), ("active", SURFACE)],
    )
    style.configure("TMenubutton", background=SURFACE, foreground=TEXT, bordercolor=BORDER, padding=(8, 4))
    style.map(
        "TMenubutton",
        background=[("pressed", ACCENT_PRESSED), ("active", ACCENT)],
        foreground=[("pressed", SURFACE), ("active", SURFACE)],
    )
    style.configure("TCheckbutton", background=APP_BACKGROUND, foreground=TEXT)
    style.map("TCheckbutton", background=[("active", APP_BACKGROUND)], foreground=[("disabled", TEXT_MUTED)])
    style.configure("TEntry", fieldbackground=SURFACE, foreground=TEXT, bordercolor=BORDER)
    style.configure(
        "Treeview",
        background=SURFACE,
        foreground=TEXT,
        fieldbackground=SURFACE,
        bordercolor=BORDER,
        rowheight=24,
    )
    style.map("Treeview", background=[("selected", ACCENT_SOFT)], foreground=[("selected", TEXT)])
    style.configure("Treeview.Heading", background=SURFACE_MUTED, foreground=TEXT, bordercolor=BORDER, font=("TkDefaultFont", 10, "bold"))
    style.map("Treeview.Heading", background=[("active", BORDER)])
    style.configure("TNotebook", background=APP_BACKGROUND, bordercolor=BORDER)
    style.configure("TNotebook.Tab", background=SURFACE_MUTED, foreground=TEXT, padding=(10, 6))
    style.map("TNotebook.Tab", background=[("selected", SURFACE)], foreground=[("selected", TEXT)])
    style.configure("Vertical.TScrollbar", background=SURFACE_MUTED, bordercolor=BORDER, arrowcolor=TEXT)

    style.configure("Header.TLabel", background=SURFACE, foreground=TEXT, font=("TkDefaultFont", 24, "bold"))
    style.configure("Label.TLabel", background=SURFACE, foreground=TEXT_MUTED)
    style.configure("Value.TLabel", background=SURFACE, foreground=TEXT, font=("TkDefaultFont", 11, "bold"))
    style.configure("CardTitle.TLabel", background=SURFACE, foreground=TEXT_MUTED, font=("TkDefaultFont", 10, "bold"))
    style.configure("CardName.TLabel", background=SURFACE, foreground=TEXT, font=("TkDefaultFont", 11))
    style.configure("CardValue.TLabel", background=SURFACE, foreground=TEXT, font=("TkDefaultFont", 18, "bold"))
    style.configure("CardHint.TLabel", background=SURFACE, foreground=TEXT_MUTED, font=("TkDefaultFont", 9))


def text_widget_options() -> dict[str, str | int]:
    """Options for classic Tk text widgets, which ttk styles cannot control."""

    return {
        "background": SURFACE,
        "foreground": TEXT,
        "insertbackground": TEXT,
        "selectbackground": ACCENT_SOFT,
        "selectforeground": TEXT,
        "highlightbackground": BORDER,
        "highlightcolor": ACCENT,
        "highlightthickness": 1,
        "relief": "flat",
    }
