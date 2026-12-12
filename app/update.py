"""Verified GitHub Releases updater for the installed Windows application.

The public latest.json manifest contains the version, HTTPS installer URL and
SHA-256 digest. Downloads are streamed to disk, verified before execution, and
an out-of-process PowerShell helper relaunches the app after Inno Setup exits.
"""
from __future__ import annotations
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

APP_DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "MT5AutoTrader"
CONFIG_PATH = APP_DATA_DIR / "update_config.json"
BUNDLED_CONFIG_PATH = Path(__file__).resolve().parents[1] / "updates" / "update_config.json"
USER_AGENT = "MT5-Auto-Trader-Updater/1.4.2"
MAX_INSTALLER_BYTES = 250 * 1024 * 1024


def _read_manifest(url: str) -> dict:
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urlopen(req, timeout=15) as response:
        payload = response.read(256_000)
    manifest = json.loads(payload.decode("utf-8-sig"))
    if not isinstance(manifest, dict):
        raise ValueError("The update manifest is not a JSON object.")
    return manifest


def _version_tuple(value: str) -> tuple[int, ...]:
    parts = []
    for part in str(value).lstrip("v").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        parts.append(int(digits or 0))
    return tuple((parts + [0, 0, 0])[:3])


def check_for_update(current_version: str) -> dict:
    source = CONFIG_PATH if CONFIG_PATH.exists() else BUNDLED_CONFIG_PATH
    cfg = json.loads(source.read_text(encoding="utf-8-sig")) if source.exists() else {}
    repo = str(cfg.get("github_repo", "")).strip().strip("/")
    manifest_url = str(cfg.get("manifest_url", "")).strip()
    if not manifest_url and repo and repo != "OWNER/REPO" and "/" in repo:
        owner, name = repo.split("/", 1)
        manifest_url = f"https://github.com/{owner}/{name}/releases/latest/download/latest.json"
    if not manifest_url:
        return {"configured": False, "message": "Update delivery is not connected yet. Configure the GitHub release repository in updates/update_config.json."}
    manifest = _read_manifest(manifest_url)
    latest = str(manifest.get("version", "")).strip().lstrip("v")
    installer_url = str(manifest.get("installer_url", manifest.get("download_url", ""))).strip()
    digest = str(manifest.get("sha256", "")).strip().lower()
    if not latest or not installer_url or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("Update manifest must contain version, installer_url and a valid SHA-256 digest.")
    return {"configured": True, "current": current_version, "latest": latest,
            "installer_url": installer_url, "sha256": digest,
            "available": _version_tuple(latest) > _version_tuple(current_version),
            "message": "A newer version is available." if _version_tuple(latest) > _version_tuple(current_version) else "You are using the latest published version."}


def _restart_helper_script() -> str:
    """Wait for Inno Setup to finish, then reopen the installed application."""
    return r'''param([int]$InstallerPid, [string]$AppPath)
try { Wait-Process -Id $InstallerPid -ErrorAction SilentlyContinue } catch { }
Start-Sleep -Seconds 2
if (Test-Path -LiteralPath $AppPath) {
    Start-Process -FilePath $AppPath
}
try { Remove-Item -LiteralPath $PSCommandPath -Force -ErrorAction SilentlyContinue } catch { }
'''


def download_and_launch_update(result: dict) -> Path:
    """Stream, hash-verify, launch installer and arrange an app restart.

    No downloaded file is executed until its SHA-256 matches the trusted
    manifest. The installed app and user data live in separate directories.
    """
    url = str(result.get("installer_url", ""))
    expected = str(result.get("sha256", "")).lower()
    if not url.startswith("https://") or len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
        raise ValueError("The update URL or SHA-256 digest is invalid.")
    target_dir = Path(tempfile.gettempdir()) / "MT5AutoTraderUpdates"
    target_dir.mkdir(parents=True, exist_ok=True)
    installer = target_dir / "MT5AutoTrader-Setup.exe"
    temp_file = installer.with_suffix(".download")
    digest = hashlib.sha256()
    total = 0
    req = Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(req, timeout=60) as response, temp_file.open("wb") as output:
            while True:
                block = response.read(1024 * 1024)
                if not block:
                    break
                total += len(block)
                if total > MAX_INSTALLER_BYTES:
                    raise ValueError("The installer exceeds the 250 MB safety limit.")
                digest.update(block)
                output.write(block)
        if digest.hexdigest().lower() != expected:
            raise ValueError("Installer integrity check failed. The downloaded file was not run.")
        if os.name != "nt":
            raise OSError("The in-app installer update is supported on Windows only.")
        os.replace(temp_file, installer)
    except Exception:
        temp_file.unlink(missing_ok=True)
        raise

    app_path = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "Programs" / "MT5AutoTrader" / "MT5AutoTrader.exe"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    process = subprocess.Popen(
        [str(installer), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"],
        close_fds=True, creationflags=flags,
    )
    helper = target_dir / "restart_after_update.ps1"
    helper.write_text(_restart_helper_script(), encoding="utf-8")
    subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
         "-File", str(helper), str(process.pid), str(app_path)],
        close_fds=True, creationflags=flags,
    )
    return installer
