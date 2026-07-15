from process_disk_write_watcher.gui_theme import configure_gui_style


class FakeWindow:
    def __init__(self) -> None:
        self.options: dict[str, object] = {}

    def configure(self, **kwargs: object) -> None:
        self.options.update(kwargs)


class FakeStyle:
    def __init__(self) -> None:
        self.active_theme: str | None = None
        self.configurations: dict[str, dict[str, object]] = {}
        self.mappings: dict[str, dict[str, list[tuple[str, str]]]] = {}

    def theme_names(self) -> tuple[str, ...]:
        return ("aqua", "clam")

    def theme_use(self, theme: str) -> None:
        self.active_theme = theme

    def configure(self, name: str, **kwargs: object) -> None:
        self.configurations[name] = kwargs

    def map(self, name: str, **kwargs: list[tuple[str, str]]) -> None:
        self.mappings[name] = kwargs


def test_configure_gui_style_fixes_theme_and_explicitly_styles_theme_sensitive_widgets() -> None:
    window = FakeWindow()
    style = FakeStyle()

    configure_gui_style(window=window, style=style)

    assert style.active_theme == "clam"
    assert window.options["bg"] == "#f3f4f6"
    assert style.configurations["TMenubutton"]["background"] == "#ffffff"
    assert style.configurations["TEntry"]["fieldbackground"] == "#ffffff"
    assert style.configurations["TLabelframe"]["background"] == "#f3f4f6"
    assert style.configurations["Treeview"]["background"] == "#ffffff"
    assert style.configurations["TNotebook.Tab"]["background"] == "#e5e7eb"
    assert style.mappings["TMenubutton"]["background"][-1] == ("active", "#2563eb")
