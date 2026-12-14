"""Source and frozen entry point."""

from argparse import ArgumentParser
from ipaddress import IPv4Address
import os
from pathlib import Path
import sys

from pc_manager import __version__


DEFAULT_RELAY_PORT = 8766


def main():
    parser = ArgumentParser(description="守衡 · EquiGuard")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--cloud", action="store_true", help="select external Cloud in the startup login")
    mode.add_argument("--demo", action="store_true", help="start in the local demonstration mode")
    mode.add_argument("--edge-relay", action="store_true", help="run only the Edge relay in the terminal")
    mode.add_argument("--self-test", action="store_true", help="run the loopback component self-test")
    parser.add_argument("--report", type=Path, help="self-test output JSON path")
    parser.add_argument("--connection-config", type=Path, help="Cloud connection profile JSON")
    parser.add_argument("--relay-host", type=IPv4Address, default="127.0.0.1",
                        help="IPv4 address for Edge reports (use 0.0.0.0 for LAN access)")
    parser.add_argument("--relay-port", type=int, default=DEFAULT_RELAY_PORT,
                        help="Edge relay port (default: %(default)s)")
    parser.add_argument("--relay-data-dir", type=Path, help="directory for relay credentials and records")
    args = parser.parse_args()
    if not 0 <= args.relay_port <= 65535:
        parser.error("--relay-port must be between 0 and 65535")
    args.initial_config = None
    if args.connection_config is not None:
        from pc_manager.client import load_config

        try:
            args.initial_config = load_config(args.connection_config)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        if args.initial_config is None:
            parser.error("Cloud connection profile does not exist")

    relay = None
    relay_error = ""
    try:
        if not args.self_test:
            from pc_manager.edge_relay import start_relay

            try:
                relay = start_relay(str(args.relay_host), args.relay_port, data_dir=args.relay_data_dir)
            except (OSError, RuntimeError, ValueError) as exc:
                relay_error = f"Edge 联通服务启动失败（端口 {args.relay_port}）\n{exc}"
        if args.edge_relay:
            if relay is None:
                print(relay_error, file=sys.stderr)
                return 1
            print(f"Operator API {relay.base_url}\nEdge ingress {relay.host}:{relay.port}", flush=True)
            try:
                while relay.thread.is_alive():
                    relay.thread.join(1)
            except KeyboardInterrupt:
                return 0
            return 1
        return run_desktop(args, relay, relay_error)
    finally:
        if relay is not None:
            relay.close()


def run_desktop(args, relay, relay_error):
    import PySide6
    from PySide6.QtGui import QIcon
    # Chromium's Qt integration must be initialized before creating QApplication.
    from PySide6 import QtWebEngineWidgets
    from PySide6.QtWidgets import QApplication

    # Qt loads its multimedia backend after QApplication starts. Keep the native
    # library directories registered through shutdown, including PyInstaller's root.
    qt_dir = Path(PySide6.__file__).resolve().parent
    dll_directories = [os.add_dll_directory(str(qt_dir))] if sys.platform == "win32" else []
    if sys.platform == "win32" and getattr(sys, "frozen", False):
        dll_directories.append(os.add_dll_directory(sys._MEIPASS))
    app = QApplication(sys.argv[:1])
    app.setApplicationName("守衡 · EquiGuard")
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")
    from pc_manager.ui.theme import apply_theme
    apply_theme(app, "light")
    app.setWindowIcon(QIcon(str(Path(__file__).resolve().parent / "resources" / "equiguard.ico")))
    try:
        if args.self_test:
            from pc_manager.self_test import run_self_test

            return run_self_test(args.report)
        from pc_manager.ui.window import Window

        app.setQuitOnLastWindowClosed(False)
        window = Window(initial_config=args.initial_config, relay=relay, relay_error=relay_error)
        window.enable_equiguard()
        window.shutdown_finished.connect(app.quit)
        window.start(prefer_cloud=args.cloud, prefer_demo=args.demo)
        return app.exec()
    finally:
        for directory in dll_directories:
            directory.close()


if __name__ == "__main__":
    raise SystemExit(main())
