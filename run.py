from __future__ import annotations

import importlib
import os
import sys
import tempfile
import traceback
from pathlib import Path


def _candidate_roots() -> list[Path]:
    roots: list[Path] = []
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            roots.append(Path(meipass).resolve())
        exe_dir = Path(sys.executable).resolve().parent
        roots.extend([exe_dir, exe_dir / "_internal"])
    else:
        script_dir = Path(__file__).resolve().parent
        roots.extend([script_dir, Path.cwd().resolve()])
    return roots


def _configure_project_path() -> None:
    """Add source/onedir roots; frozen imports are collected into the PYZ archive."""
    roots = _candidate_roots()
    valid: list[str] = []
    seen: set[str] = set()
    for root in roots:
        try:
            root = root.resolve()
        except OSError:
            continue
        root_text = str(root)
        if root_text in seen or not root.is_dir():
            continue
        seen.add(root_text)
        if root_text in sys.path:
            sys.path.remove(root_text)
        sys.path.insert(0, root_text)
        valid.append(root_text)

    if not getattr(sys, "frozen", False):
        if not any((Path(root) / "app" / "__init__.py").is_file() for root in valid):
            checked = "\n".join(valid) or "<no valid directories>"
            raise RuntimeError(
                "Cannot locate the MT5 Auto Trader application package. "
                "Extract the complete project folder and run SETUP_AND_RUN.bat.\n\n"
                f"Locations checked:\n{checked}"
            )


def _write_startup_error(exc: BaseException) -> None:
    """Persist startup diagnostics even when the frozen app has no console."""
    base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    log_dir = base / "MT5AutoTrader" / "logs"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
        target = log_dir / "startup_error.log"
    except OSError:
        target = Path(tempfile.gettempdir()) / "MT5AutoTrader_startup_error.log"
    try:
        target.write_text(
            "MT5 Auto Trader startup failed\n"
            f"Executable: {sys.executable}\n"
            f"Frozen: {getattr(sys, 'frozen', False)}\n"
            f"_MEIPASS: {getattr(sys, '_MEIPASS', '<not set>')}\n"
            f"sys.path: {sys.path!r}\n\n"
            + "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)),
            encoding="utf-8",
        )
    except OSError:
        pass


def _verify_packaged_imports() -> int:
    """Smoke-test key packages inside the frozen Windows executable."""
    modules = (
        "app",
        "app.main",
        "app.demo_execution_worker",
        "app.dukascopy_history",
        "app.dukascopy_worker",
        "app.historical_worker",
        "app.ollama_worker",
        "connectors.ctrader",
        "data.store",
        "engine.demo_execution",
        "engine.dynamic_risk",
        "ai.ollama_client",
        "ai.risk_advisor",
    )
    for module_name in modules:
        importlib.import_module(module_name)
    marker = os.environ.get("MT5_PACKAGE_VERIFY_FILE")
    if marker:
        marker_path = Path(marker)
        marker_path.parent.mkdir(parents=True, exist_ok=True)
        marker_path.write_text("\n".join(modules) + "\n", encoding="utf-8")
    return 0


def main() -> int:
    _configure_project_path()
    if "--verify-packages" in sys.argv:
        try:
            return _verify_packaged_imports()
        except Exception as exc:
            _write_startup_error(exc)
            marker = os.environ.get("MT5_PACKAGE_VERIFY_FILE")
            if marker:
                try:
                    Path(marker + ".error").write_text(
                        "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)),
                        encoding="utf-8",
                    )
                except OSError:
                    pass
            return 2

    try:
        # This direct import is intentional: PyInstaller can analyse and bundle
        # app.main. importlib.import_module("app.main") alone is invisible to
        # static analysis and previously produced an executable missing app.
        from app.main import main as application_main
        application_main()
        return 0
    except Exception as exc:
        _write_startup_error(exc)
        raise


if __name__ == "__main__":
    raise SystemExit(main())
