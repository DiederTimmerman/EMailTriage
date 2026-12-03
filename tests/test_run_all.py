import threading
import time

from backend.run_all import DEFAULT_WORKERS, build_parser, run_cases


def test_batch_runner_defaults_to_three_workers():
    args = build_parser().parse_args([])

    assert DEFAULT_WORKERS == 3
    assert args.workers == 3


def test_batch_runner_overlaps_up_to_three_workers():
    items = list(range(6))
    lock = threading.Lock()
    active = 0
    max_active = 0

    def synthetic_io_bound_work(_item):
        nonlocal active, max_active
        with lock:
            active += 1
            max_active = max(max_active, active)
        time.sleep(0.05)
        with lock:
            active -= 1
        return True

    results = run_cases(items, synthetic_io_bound_work, DEFAULT_WORKERS)

    assert results == [True] * len(items)
    assert max_active == 3
