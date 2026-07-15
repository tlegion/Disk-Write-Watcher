from __future__ import annotations

import json

from process_disk_write_watcher.read_logs import read_last_jsonl_records


def test_tail_only_read_stops_after_collecting_requested_valid_records(tmp_path) -> None:
    path = tmp_path / "large.jsonl"
    with path.open("w", encoding="utf-8") as handle:
        handle.write("{corrupt old line\n")
        for index in range(2000):
            handle.write(json.dumps({"timestamp": index}))
            handle.write("\n")

    result = read_last_jsonl_records(path, 2, scan_all=False)

    assert [record["timestamp"] for record in result.records] == [1998, 1999]
    assert result.corrupt_line_count == 0


def test_tail_only_read_crosses_chunks_and_skips_corrupt_newest_lines(tmp_path) -> None:
    path = tmp_path / "long.jsonl"
    long_record = {"timestamp": 1, "payload": "x" * (70 * 1024)}
    with path.open("w", encoding="utf-8") as handle:
        handle.write(json.dumps(long_record))
        handle.write("\n{broken newest line\n")

    result = read_last_jsonl_records(path, 1, scan_all=False)

    assert result.records == [long_record]
    assert result.corrupt_line_count == 1
