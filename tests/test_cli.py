from __future__ import annotations

import pytest

from process_disk_write_watcher.cli import build_parser


def test_cli_accepts_root_before_command() -> None:
    args = build_parser().parse_args(["--root", ".", "sample-once"])

    assert args.root == "."
    assert args.command == "sample-once"


def test_cli_run_interval_defaults_to_300() -> None:
    args = build_parser().parse_args(["run"])

    assert args.interval == 300.0


@pytest.mark.parametrize("value", ["0", "-1", "59.9"])
def test_cli_run_interval_rejects_invalid_values(value: str) -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["run", "--interval", value])


def test_cli_run_interval_accepts_minimum() -> None:
    args = build_parser().parse_args(["run", "--interval", "60"])

    assert args.interval == 60.0
