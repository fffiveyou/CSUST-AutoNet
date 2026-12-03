"""Watchdog distinguishes normal exit, failure and a live hung process."""
import sys

from ci.run_offline import run_process


def test_watchdog_success():
    assert run_process([sys.executable, '-c', 'raise SystemExit(0)'], 10) == 0


def test_watchdog_propagates_failure():
    assert run_process([sys.executable, '-c', 'raise SystemExit(7)'], 10) == 7


def test_watchdog_timeout_is_failure():
    assert run_process([sys.executable, '-c', 'import time; time.sleep(60)'], .3) == 124
