from __future__ import annotations

from process_disk_write_watcher.models import GapStatus, ProcessIdentity, ProcessSample
from process_disk_write_watcher.observation import display_name_for_app, observations_from_samples


def test_display_name_for_macos_app_bundle() -> None:
    assert display_name_for_app("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome") == "Google Chrome"
    assert display_name_for_app("/Applications/哔哩哔哩.app/Contents/MacOS/哔哩哔哩") == "哔哩哔哩"


def test_display_name_for_windows_exe_path() -> None:
    assert display_name_for_app(r"C:\Program Files\Microsoft VS Code\Code.exe") == "Code"


def test_display_name_for_generic_executable_path() -> None:
    assert display_name_for_app("/usr/local/bin/python3.14") == "python3"


def test_observation_display_name_uses_original_executable_path_case() -> None:
    sample = ProcessSample(
        timestamp=1,
        platform="test",
        identity=ProcessIdentity(
            pid=1,
            create_time=1,
            process_name="Code Helper",
            executable_path="/Applications/Visual Studio Code.app/Contents/MacOS/Code Helper",
        ),
        read_bytes_total=0,
        write_bytes_total=10,
        write_delta=10,
        sample_gap_seconds=1,
        gap_status=GapStatus.NORMAL,
    )

    observation = observations_from_samples([sample])[0]

    assert observation.display_name == "Visual Studio Code"
