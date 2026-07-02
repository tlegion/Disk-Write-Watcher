from __future__ import annotations

from process_disk_write_watcher.logical_groups import logical_group_for_observation, logical_group_records
from process_disk_write_watcher.models import AppObservation, GapStatus


def _obs(app_key: str, display_name: str, write_delta: int = 10, pid: int = 1) -> AppObservation:
    return AppObservation(
        timestamp=1.0,
        app_key=app_key,
        display_name=display_name,
        pids=(pid,),
        read_delta=0,
        write_delta=write_delta,
        sample_gap_seconds=10.0,
        gap_status=GapStatus.NORMAL,
        write_rate_bytes_per_second=write_delta / 10.0,
        rolling_total_bytes=write_delta * 2,
    )


def test_macos_chatgpt_app_helper_groups_into_codex_chatgpt() -> None:
    observation = _obs("/Applications/ChatGPT.app", "ChatGPT")

    match = logical_group_for_observation(observation)

    assert match is not None
    assert match.key == "codex_chatgpt"


def test_windows_codex_path_groups_into_codex_chatgpt() -> None:
    observation = _obs(r"C:\Users\tony\AppData\Local\Codex\codex.exe", "codex")

    match = logical_group_for_observation(observation)

    assert match is not None
    assert "codex" in ",".join(match.evidence)


def test_generic_node_python_do_not_group_without_evidence() -> None:
    assert logical_group_for_observation(_obs("/usr/bin/node", "node")) is None
    assert logical_group_for_observation(_obs("/usr/bin/python", "python")) is None


def test_group_totals_sum_multiple_member_observations() -> None:
    records = logical_group_records(
        [
            _obs("/Applications/ChatGPT.app", "ChatGPT", write_delta=10, pid=1),
            _obs("/Users/me/.codex/bin/codex", "codex", write_delta=30, pid=2),
            _obs("/usr/bin/node", "node", write_delta=100, pid=3),
        ]
    )

    assert len(records) == 1
    record = records[0]
    assert record["write_delta_bytes"] == 40
    assert record["rolling_total_bytes"] == 80
    assert record["pids"] == [1, 2]
    assert len(record["member_app_keys"]) == 2
