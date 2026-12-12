"""Verified GitHub Releases updater for the installed Windows application.

The repository is configured in updates/update_config.json. Releases publish a
latest.json manifest containing the installer URL and its SHA-256 digest.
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
USER_AGENT = "MT5-Auto-Trader-Updater/1.2"


def _read_manifest(url: str) -> dict:
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urlopen(req, timeout=15) as response:
        payload = response.read(256_000)
    manifest = json.loads(payload.decode("utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("The update manifest is not a JSON object.")
    return manifest


def check_for_update(current_version: str) -> dict:
    source = CONFIG_PATH if CONFIG_PATH.exists() else BUNDLED_CONFIG_PATH
    cfg = json.loads(source.read_text(encoding="utf-8")) if source.exists() else {}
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


def _version_tuple(value: str) -> tuple[int, ...]:
    parts = []
    for part in str(value).lstrip("v").split("."):
        digits = "".join(ch for ch in part if ch.isdigit())
        parts.append(int(digits or 0))
    return tuple((parts + [0, 0, 0])[:3])


def download_and_launch_update(result: dict) -> Path:
    """Download installer, verify SHA-256, then launch the signed-off installer.

    The application exits immediately after this returns. Inno Setup is built
    with close/restart application support and installs into the per-user path.
    """
    url = str(result.get("installer_url", ""))
    expected = str(result.get("sha256", "")).lower()
    if not url.startswith("https://") or len(expected) != 64:
        raise ValueError("The update URL or SHA-256 digest is invalid.")
    req = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(req, timeout=60) as response:
        content = response.read(250 * 1024 * 1024 + 1)
    if len(content) > 250 * 1024 * 1024:
        raise ValueError("The installer exceeds the 250 MB safety limit.")
    actual = hashlib.sha256(content).hexdigest()
    if actual != expected:
        raise ValueError("Installer integrity check failed. The downloaded file was not run.")
    target_dir = Path(tempfile.gettempdir()) / "MT5AutoTraderUpdates"
    target_dir.mkdir(parents=True, exist_ok=True)
    installer = target_dir / "MT5AutoTrader-Setup.exe"
    temp_file = installer.with_suffix(".download")
    temp_file.write_bytes(content)
    os.replace(temp_file, installer)
    subprocess.Popen([str(installer), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"],
                     close_fds=True)
    return installer
