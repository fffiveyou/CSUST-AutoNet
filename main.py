"""CSUST AutoNet desktop entry point."""

from __future__ import annotations

import argparse
import sys


from app.constants import APP_ID, APP_NAME


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=APP_ID, description=APP_NAME)
    parser.add_argument(
        "--background",
        action="store_true",
        help="后台启动：不显示主窗口，直接进入系统托盘",
    )
    parser.add_argument("--self-test", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--tray-worker", action="store_true", help=argparse.SUPPRESS)
    return parser


def packaged_self_test() -> int:
    """Check packaged dependencies, including TLS setup, without network I/O."""

    try:
        import ssl

        import requests
        from keyring.backends.Windows import WinVaultKeyring

        # Exercise both the runtime's TLS initialization and Requests' CA file.
        ssl.create_default_context(cafile=requests.certs.where())

        from proxy.base import create_proxy_adapter, proxy_catalog

        for key, _label, supported in proxy_catalog():
            if supported:
                create_proxy_adapter(key, dry_run=True)
        return 0 if WinVaultKeyring.priority > 0 else 1
    except Exception:
        return 1


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.self_test:
        return packaged_self_test()
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        from logutil.logger import setup_logging
        from system.recovery import Instance, supervise
        if not args.tray_worker:
            return supervise(args.background, setup_logging(logger_name="tray_launcher"))
        instance = Instance(args.background)
        try:
            return run_ui(args.background, instance) if instance.first else 0
        finally:
            instance.close()
    return run_ui(args.background)


def run_ui(background, instance=None) -> int:
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QFont
    from PySide6.QtWidgets import QApplication
    from app.controller import AppController
    from system.recovery import stopping
    from ui.main_window import MainWindow

    app = QApplication([sys.argv[0]])
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("CSUST AutoNet")
    app.setQuitOnLastWindowClosed(False)
    if sys.platform == "win32":
        app.setFont(QFont("Microsoft YaHei UI", 9))

    controller = AppController()
    window = MainWindow(controller)
    if instance is not None:
        wake = QTimer(window)
        wake.timeout.connect(lambda: window.show_normal() if instance.requested() else None)
        wake.start(500)
    app.commitDataRequest.connect(window.session_ending)
    window.start(background=background)
    exit_code = app.exec()
    reason = "session_end" if stopping() else window.exit_reason
    controller.logger.info("Application exited reason=%s code=%s", reason, exit_code)
    if reason == "unexpected":
        return int(exit_code) or 70
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
