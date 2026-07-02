from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from process_disk_write_watcher.formatting import bytes_per_second_to_mib_per_second, bytes_to_gib, bytes_to_mib
from process_disk_write_watcher.models import AppObservation


CODEX_GROUP_KEY = "codex_chatgpt"
CODEX_GROUP_NAME = "Codex / ChatGPT"
CODEX_MARKERS = ("chatgpt.app", "codex.app", "chatgpt", "codex", "openai", ".codex")


@dataclass(frozen=True, slots=True)
class LogicalGroupMatch:
    key: str
    name: str
    evidence: tuple[str, ...]


def logical_group_for_observation(observation: AppObservation) -> LogicalGroupMatch | None:
    haystacks = {
        "app_key": observation.app_key,
        "display_name": observation.display_name,
    }
    evidence: list[str] = []
    for source, value in haystacks.items():
        lower = value.lower()
        for marker in CODEX_MARKERS:
            if marker in lower:
                evidence.append(f"{source}:{marker}")
    if evidence:
        return LogicalGroupMatch(CODEX_GROUP_KEY, CODEX_GROUP_NAME, tuple(sorted(set(evidence))))
    return None


def logical_group_records(observations: tuple[AppObservation, ...] | list[AppObservation]) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for observation in observations:
        match = logical_group_for_observation(observation)
        if match is None:
            continue
        group = grouped.setdefault(
            match.key,
            {
                "logical_group_key": match.key,
                "logical_group_name": match.name,
                "pids": set(),
                "member_app_keys": set(),
                "member_display_names": set(),
                "grouping_evidence": set(),
                "write_delta_bytes": 0,
                "write_rate_bytes_per_second": 0.0,
                "rolling_total_bytes": 0,
            },
        )
        group["pids"].update(observation.pids)
        group["member_app_keys"].add(observation.app_key)
        group["member_display_names"].add(observation.display_name)
        group["grouping_evidence"].update(match.evidence)
        group["write_delta_bytes"] += observation.write_delta
        group["write_rate_bytes_per_second"] += observation.write_rate_bytes_per_second
        group["rolling_total_bytes"] += observation.rolling_total_bytes

    records = []
    for group in grouped.values():
        write_delta = int(group["write_delta_bytes"])
        write_rate = float(group["write_rate_bytes_per_second"])
        rolling_total = int(group["rolling_total_bytes"])
        records.append(
            {
                "logical_group_key": group["logical_group_key"],
                "logical_group_name": group["logical_group_name"],
                "pids": sorted(group["pids"]),
                "member_app_keys": sorted(group["member_app_keys"]),
                "member_display_names": sorted(group["member_display_names"]),
                "grouping_evidence": sorted(group["grouping_evidence"]),
                "write_delta_bytes": write_delta,
                "write_delta_mib": bytes_to_mib(write_delta),
                "write_rate_bytes_per_second": write_rate,
                "write_rate_mib_per_second": bytes_per_second_to_mib_per_second(write_rate),
                "rolling_total_bytes": rolling_total,
                "rolling_total_gib": bytes_to_gib(rolling_total),
            }
        )
    return records
