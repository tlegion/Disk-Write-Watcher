from __future__ import annotations

import time

from process_disk_write_watcher.backends.fake import FakeBackend
from process_disk_write_watcher.models import GapStatus
from process_disk_write_watcher.sampler import ProcessSampler, aggregate_by_app, detect_gap


def test_gap_detector_marks_suspend() -> None:
    assert detect_gap(26, 10) == GapStatus.SUSPENDED_GAP_DETECTED
    assert detect_gap(25, 10) == GapStatus.NORMAL


def test_cumulative_counter_delta_calculation() -> None:
    backend = FakeBackend.from_rows(
        [
            [
                {
                    "timestamp": 1,
                    "pid": 10,
                    "create_time": 100.0,
                    "process_name": "writer",
                    "read_bytes_total": 10,
                    "write_bytes_total": 100,
                }
            ],
            [
                {
                    "timestamp": 2,
                    "pid": 10,
                    "create_time": 100.0,
                    "process_name": "writer",
                    "read_bytes_total": 40,
                    "write_bytes_total": 250,
                }
            ],
        ]
    )
    sampler = ProcessSampler(backend, expected_interval_seconds=1)
    first = sampler.sample()
    second = sampler.sample()

    assert first.samples[0].write_delta == 0
    assert second.samples[0].read_delta == 30
    assert second.samples[0].write_delta == 150


def test_pid_reuse_uses_create_time_in_instance_key() -> None:
    backend = FakeBackend.from_rows(
        [
            [
                {
                    "timestamp": 1,
                    "pid": 10,
                    "create_time": 100.0,
                    "process_name": "old",
                    "write_bytes_total": 1000,
                }
            ],
            [
                {
                    "timestamp": 2,
                    "pid": 10,
                    "create_time": 200.0,
                    "process_name": "new",
                    "write_bytes_total": 10,
                }
            ],
        ]
    )
    sampler = ProcessSampler(backend, expected_interval_seconds=1)
    sampler.sample()
    reused_pid = sampler.sample().samples[0]

    assert reused_pid.gap_status == GapStatus.FIRST_SAMPLE
    assert reused_pid.write_delta == 0


def test_fake_backend_sampling() -> None:
    backend = FakeBackend.from_rows(
        [
            [
                {
                    "timestamp": 1,
                    "pid": 42,
                    "create_time": 1.0,
                    "process_name": "fake",
                    "write_bytes_total": 7,
                }
            ]
        ]
    )

    snapshot = backend.sample()

    assert snapshot.platform == "fake"
    assert snapshot.successful_count == 1
    assert snapshot.samples[0].pid == 42


def test_app_aggregation_by_executable_path() -> None:
    backend = FakeBackend.from_rows(
        [
            [
                {
                    "timestamp": 1,
                    "pid": 1,
                    "create_time": 1.0,
                    "process_name": "App",
                    "executable_path": "/Applications/App.app/Contents/MacOS/App",
                    "write_bytes_total": 0,
                },
                {
                    "timestamp": 1,
                    "pid": 2,
                    "create_time": 1.0,
                    "process_name": "App Helper",
                    "executable_path": "/Applications/App.app/Contents/MacOS/App",
                    "write_bytes_total": 0,
                },
            ],
            [
                {
                    "timestamp": 2,
                    "pid": 1,
                    "create_time": 1.0,
                    "process_name": "App",
                    "executable_path": "/Applications/App.app/Contents/MacOS/App",
                    "write_bytes_total": 10,
                },
                {
                    "timestamp": 2,
                    "pid": 2,
                    "create_time": 1.0,
                    "process_name": "App Helper",
                    "executable_path": "/Applications/App.app/Contents/MacOS/App",
                    "write_bytes_total": 30,
                },
            ],
        ]
    )
    sampler = ProcessSampler(backend, expected_interval_seconds=1)
    sampler.sample()
    aggregates = aggregate_by_app(sampler.sample().samples)

    assert list(aggregates.values())[0].write_delta == 40
    assert list(aggregates.values())[0].pids == (1, 2)
