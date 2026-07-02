from __future__ import annotations

from process_disk_write_watcher.models import GapStatus, ProcessIdentity, ProcessSample
from process_disk_write_watcher.observation import app_identity_for_process, display_name_for_app, observations_from_samples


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


def test_macos_app_main_and_helper_paths_aggregate_under_bundle_key() -> None:
    samples = [
        ProcessSample(
            timestamp=1,
            platform="test",
            identity=ProcessIdentity(
                pid=1,
                create_time=1,
                process_name="Google Chrome",
                executable_path="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            ),
            read_bytes_total=0,
            write_bytes_total=10,
            write_delta=10,
            sample_gap_seconds=60,
            gap_status=GapStatus.NORMAL,
        ),
        ProcessSample(
            timestamp=1,
            platform="test",
            identity=ProcessIdentity(
                pid=2,
                create_time=1,
                process_name="Google Chrome Helper",
                executable_path="/Applications/Google Chrome.app/Contents/Frameworks/Google Chrome Helper.app/Contents/MacOS/Google Chrome Helper",
            ),
            read_bytes_total=0,
            write_bytes_total=30,
            write_delta=30,
            sample_gap_seconds=60,
            gap_status=GapStatus.NORMAL,
        ),
    ]

    observations = observations_from_samples(samples)

    assert len(observations) == 1
    assert observations[0].app_key == "/applications/google chrome.app"
    assert observations[0].display_name == "Google Chrome"
    assert observations[0].pids == (1, 2)
    assert observations[0].write_delta == 40


def test_windows_exe_identity_keeps_executable_path_key() -> None:
    identity = app_identity_for_process(
        ProcessIdentity(
            pid=1,
            create_time=1,
            process_name="Code",
            executable_path=r"C:\Program Files\Microsoft VS Code\Code.exe",
        )
    )

    assert identity.app_key == r"c:\program files\microsoft vs code\code.exe"
    assert identity.display_name == "Code"


def test_generic_executable_identity_keeps_path_key() -> None:
    identity = app_identity_for_process(
        ProcessIdentity(pid=1, create_time=1, process_name="python", executable_path="/usr/local/bin/python3.14")
    )

    assert identity.app_key == "/usr/local/bin/python3.14"
    assert identity.display_name == "python3"
