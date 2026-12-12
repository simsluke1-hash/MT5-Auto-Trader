from __future__ import annotations

import sys
from pathlib import Path


def _configure_project_path() -> None:
    """Add the source root when running from Python; trust PyInstaller when frozen.

    In PyInstaller onedir builds, Python packages are commonly stored in the
    embedded PYZ archive under ``_internal`` rather than as physical
    ``app/__init__.py`` files. Requiring that file to exist on disk breaks the
    installed executable even though the package is correctly bundled.
    PyInstaller's import machinery already configures the module search path.
    """
    if getattr(sys, "frozen", False):
        return

    candidates = []
    frozen_root = getattr(sys, "_MEIPASS", None)
    if frozen_root:
        candidates.append(Path(frozen_root).resolve())
    script_root = Path(__file__).resolve().parent
    candidates.extend([script_root, Path.cwd().resolve()])
    executable_root = Path(sys.executable).resolve().parent
    candidates.append(executable_root)

    seen = set()
    for root in candidates:
        root = root.resolve()
        if root in seen:
            continue
        seen.add(root)
        if (root / "app" / "__init__.py").is_file():
            root_text = str(root)
            if root_text in sys.path:
                sys.path.remove(root_text)
            sys.path.insert(0, root_text)
            return

    checked = "\n".join(str(root) for root in seen)
    raise RuntimeError(
        "Cannot locate the MT5 Auto Trader application package. "
        "Expected an 'app/__init__.py' folder beside the launcher or inside the installed bundle.\n\n"
        f"Locations checked:\n{checked}\n\n"
        "Reinstall from the official MT5AutoTrader-Setup.exe release; do not run run.py from an incomplete folder."
    )


_configure_project_path()
from app.main import main  # noqa: E402

if __name__ == "__main__":
    main()
