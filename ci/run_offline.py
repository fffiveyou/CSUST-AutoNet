"""Isolated offline pytest child with a process-exit watchdog.

The guard prevents accidental test I/O, not hostile code or native DLL I/O.
"""
from __future__ import annotations

import argparse
import faulthandler
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def run_process(command: list[str], timeout: float, *, env=None) -> int:
    process = subprocess.Popen(command, cwd=ROOT, env=env)
    try:
        code = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        print(f"OFFLINE_TIMEOUT after {timeout}s (pid={process.pid})", flush=True)
        # Only terminate this runner's child tree, including lifecycle children.
        if os.name == 'nt':
            subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                           capture_output=True, timeout=10, check=False)
        if process.poll() is None:
            process.kill()
        process.wait(timeout=10)
        return 124
    print(f"OFFLINE_PROCESS_EXIT={code}", flush=True)
    return code


def worker(base: Path) -> int:
    sys.path.insert(0, str(ROOT))
    violations: list[str] = []

    def blocked(kind: str):
        violations.append(kind)  # Never record destinations, values or secrets.
        raise RuntimeError(f"Offline test prohibited: {kind}")

    def audit(event, args):
        if event in {'socket.connect', 'socket.getaddrinfo', 'socket.sendto'}:
            blocked('network')
        if event in {'winreg.CreateKey', 'winreg.SetValue', 'winreg.DeleteValue', 'winreg.DeleteKey'}:
            blocked('registry write')
        if event == 'subprocess.Popen':
            executable = Path(str(args[0])).name.casefold()
            if executable in {'netsh', 'netsh.exe'}:
                blocked('WLAN command')

    sys.addaudithook(audit)
    import keyring
    for method in ('get_password', 'set_password', 'delete_password', 'get_credential'):
        setattr(keyring, method, lambda *a, **kw: blocked('credential vault'))

    import pytest
    faulthandler.dump_traceback_later(60, repeat=True)
    try:
        code = int(pytest.main([
            '-q', '-p', 'no:cacheprovider', '--basetemp', str(base / 'pytest'),
            '-o', 'faulthandler_timeout=30', 'tests',
        ]))
        if violations:
            print(f"OFFLINE_GUARD_VIOLATIONS={len(violations)}", flush=True)
            return 1
        return code
    finally:
        faulthandler.cancel_dump_traceback_later()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--timeout', type=float, default=300)
    parser.add_argument('--worker', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker is not None:
        return worker(args.worker)
    if args.timeout <= 0:
        parser.error('--timeout must be positive')
    base = Path(tempfile.mkdtemp(prefix='csust-offline-'))
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen',
               PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', PYTHONDONTWRITEBYTECODE='1',
               PYTHONIOENCODING='utf-8', LOCALAPPDATA=str(base / 'local'),
               APPDATA=str(base / 'roaming'), TEMP=str(base), TMP=str(base))
    for directory in ('local', 'roaming'):
        (base / directory).mkdir()
    print(f"OFFLINE_TEMP={base}", flush=True)
    code = run_process([sys.executable, str(Path(__file__).resolve()), '--worker', str(base)],
                       args.timeout, env=env)
    print('OFFLINE_PASS' if code == 0 else 'OFFLINE_FAIL', flush=True)
    return code


if __name__ == '__main__':
    raise SystemExit(main())
