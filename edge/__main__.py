from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
from contextlib import ExitStack
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import VERSION
from .config import Settings, data_root, exclusive_profile, instance_root, write_json


def open_instance(settings: Settings, base: Path, name: str) -> None:
    root = instance_root(base, name)
    if root == settings.root:
        raise ValueError("当前窗口已打开这个 Edge 实例")
    settings.create_instance(root)
    env = dict(os.environ)
    if getattr(sys, "frozen", False):
        command = [sys.executable]
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        cwd = None
    else:
        command = [sys.executable, "-m", "edge"]
        env["PYTHONPATH"] = os.pathsep.join(path for path in sys.path if path)
        cwd = Path(__file__).resolve().parent.parent
    subprocess.Popen([*command, "--data-dir", str(base), "--instance", name], cwd=cwd, env=env)


def run_session(args, settings: Settings, base: Path, report: dict) -> int:
    if args.self_test:
        from .self_test import run

        report.update(run(settings.model_dir, scratch_dir=settings.root))
        return 0
    if args.identity:
        import json

        report.update(settings.identity)
        if sys.stdout and not args.report:
            print(json.dumps(settings.identity, ensure_ascii=False))
        return 0

    from .app import EdgeService

    service = EdgeService(settings)
    try:
        if args.headless:
            service.start()
            if not settings.source.value and settings.source.type != "webcam":
                raise ValueError("无界面模式需要在配置中设置 source")
            service.change_source(settings.source)
            while not service.idle.wait(.25):
                pass
            state = service.get_state()
            report.update(settings.identity, source=state["source"], model_version=state["model"],
                          error=state["error"], inference=state["inference"])
            code = int(state["source"] in {"source_error", "invalid_source"} or state["inference"] == "error")
        else:
            from PySide6.QtWidgets import QApplication
            from .ui import EdgeWindow

            gui = QApplication(["Fall-JEPA-Edge"])
            window = EdgeWindow(service, open_instance=lambda name: open_instance(settings, base, name),
                                autostart=args.autostart)
            window.show()
            code = gui.exec()
    finally:
        service.close(flush_relay=args.headless)
    if args.headless:
        report.update(events=service.store.recent(), pending_messages=service.store.pending_count())
    return code


def main(argv=None):
    parser = argparse.ArgumentParser(prog="Fall-JEPA-Edge")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--data-dir", type=Path, default=data_root())
    parser.add_argument("--instance", help="Use a named, isolated Edge profile")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--headless", action="store_true")
    mode.add_argument("--self-test", action="store_true")
    mode.add_argument("--identity", action="store_true", help="Print instance and device registration IDs")
    parser.add_argument("--autostart", action="store_true")
    parser.add_argument("--report", type=Path, help="Write an optional JSON result")
    parser.add_argument("--version", action="version", version=VERSION)
    args = parser.parse_args(argv)
    report_path = args.report
    report = {"edge_version": VERSION, "protocol_version": "1.0"}
    code = 0
    try:
        base = args.data_dir.resolve()
        root = instance_root(base, args.instance)
        root.mkdir(parents=True, exist_ok=True)
        if args.self_test and report_path is None:
            report_path = root / "self-test-report.json"
        if args.identity and report_path is None and not sys.stdout:
            report_path = root / "identity.json"
        with ExitStack() as locks:
            config_file = (args.config or root / "config.json").resolve()
            if not args.self_test and not (args.identity and config_file.is_file()):
                locks.enter_context(exclusive_profile(root / ".edge.lock"))
                locks.enter_context(exclusive_profile(config_file.with_name(f".{config_file.name}.edge.lock")))
            if not args.identity:
                logfile = "self-test.log" if args.self_test else "edge.log"
                handler = RotatingFileHandler(root / logfile, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
                logging.basicConfig(handlers=[handler], level=logging.INFO,
                                    format="%(asctime)s %(levelname)s %(name)s %(message)s")
            settings = Settings(root, args.config, load=not args.self_test or args.config is not None,
                                instance_name=args.instance)
            code = run_session(args, settings, base, report)
    except KeyboardInterrupt:
        pass
    except Exception as error:
        logging.exception("Edge failed")
        report["error"] = str(error)
        code = 1
        if sys.stderr:
            print(f"Fall-JEPA Edge: {error}", file=sys.stderr)
        elif not (args.self_test or args.headless or args.identity):
            from ctypes import windll
            windll.user32.MessageBoxW(None, str(error), "Fall-JEPA Edge", 0x10)
    if report_path:
        write_json(report_path, {**report, "success": code == 0})
    return code


if __name__ == "__main__":
    from multiprocessing import freeze_support

    freeze_support()
    raise SystemExit(main())
