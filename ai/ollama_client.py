"""Small dependency-free client for the local Ollama HTTP API.

All model inference stays on the user's machine at 127.0.0.1:11434.
The updater downloads (but does not silently execute) the official Windows
installer; Ollama's own installer performs the actual upgrade.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

BASE_URL = "http://127.0.0.1:11434"
LATEST_RELEASE_API = "https://api.github.com/repos/ollama/ollama/releases/latest"
OFFICIAL_WINDOWS_INSTALLER = "https://ollama.com/download/OllamaSetup.exe"
MAX_INSTALLER_BYTES = 600 * 1024 * 1024


class OllamaError(RuntimeError):
    pass


def _request_json(path: str, method: str = "GET", payload: dict | None = None, timeout: int = 20):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json", "User-Agent": "MT5-Auto-Trader/1.4.2"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = Request(BASE_URL + path, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise OllamaError(f"Ollama API {path} failed: {exc}") from exc


def check_server() -> dict:
    version = _request_json("/api/version")
    tags = _request_json("/api/tags")
    models = tags.get("models") or []
    return {
        "connected": True,
        "version": str(version.get("version", "unknown")),
        "models": [str(m.get("name", "")) for m in models if m.get("name")],
        "model_details": models,
    }


def start_server_if_needed(wait_seconds: float = 12.0) -> dict:
    try:
        return check_server()
    except OllamaError:
        pass
    executable = shutil.which("ollama")
    if not executable and os.name == "nt":
        candidate = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
        if candidate.exists():
            executable = str(candidate)
    if not executable:
        raise OllamaError("Ollama was not found. Install it from the AI & Ollama tab, then retry.")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        subprocess.Popen([executable, "serve"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         close_fds=True, creationflags=flags)
    except OSError as exc:
        raise OllamaError(f"Could not start the local Ollama server: {exc}") from exc
    deadline = time.monotonic() + wait_seconds
    last_error = None
    while time.monotonic() < deadline:
        try:
            return check_server()
        except OllamaError as exc:
            last_error = exc
            time.sleep(0.5)
    raise OllamaError(f"Ollama did not become ready within {wait_seconds:.0f} seconds. {last_error}")


def latest_release() -> dict:
    req = Request(LATEST_RELEASE_API, headers={"Accept": "application/vnd.github+json", "User-Agent": "MT5-Auto-Trader"})
    try:
        with urlopen(req, timeout=20) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise OllamaError(f"Could not check the official Ollama release: {exc}") from exc
    if data.get("draft") or data.get("prerelease"):
        raise OllamaError("GitHub did not return a stable Ollama release.")
    return {"version": str(data.get("tag_name", "")).lstrip("v"),
            "html_url": data.get("html_url", "https://github.com/ollama/ollama/releases")}


def pull_model(model: str, progress_callback=None, timeout: int = 3600) -> dict:
    model = str(model).strip()
    if not model or len(model) > 120 or any(ch.isspace() for ch in model):
        raise OllamaError("Enter a valid Ollama model name, for example qwen3.5:4b.")
    payload = json.dumps({"name": model, "stream": True}).encode("utf-8")
    req = Request(BASE_URL + "/api/pull", data=payload,
                  headers={"Content-Type": "application/json", "Accept": "application/x-ndjson"}, method="POST")
    try:
        with urlopen(req, timeout=timeout) as response:
            for raw in response:
                if not raw.strip():
                    continue
                event = json.loads(raw.decode("utf-8"))
                status = str(event.get("status", "Downloading"))
                completed = event.get("completed")
                total = event.get("total")
                if progress_callback:
                    if isinstance(completed, (int, float)) and isinstance(total, (int, float)) and total > 0:
                        progress_callback(f"{status}: {completed / total:.0%} ({completed:,}/{total:,} bytes)")
                    else:
                        progress_callback(status)
                if event.get("error"):
                    raise OllamaError(str(event["error"]))
    except (HTTPError, URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        if isinstance(exc, OllamaError):
            raise
        raise OllamaError(f"Model download failed: {exc}") from exc
    return {"model": model, "status": "downloaded"}


def chat(model: str, messages: list[dict], timeout: int = 180, format_schema=None) -> str:
    payload = {"model": model, "messages": messages, "stream": False,
               "options": {"temperature": 0, "num_ctx": 8192}}
    if format_schema is not None:
        payload["format"] = format_schema
    response = _request_json("/api/chat", method="POST", payload=payload, timeout=timeout)
    content = (response.get("message") or {}).get("content")
    if not isinstance(content, str) or not content.strip():
        raise OllamaError("Ollama returned an empty response.")
    return content.strip()


def test_model(model: str) -> str:
    return chat(model, [
        {"role": "system", "content": "You are a local software diagnostic. Answer briefly."},
        {"role": "user", "content": "Reply with exactly: MT5 Auto Trader local AI connection successful."},
    ], timeout=120)


def download_official_installer(destination_dir: Path, progress_callback=None) -> Path:
    """Download official installer over HTTPS; never execute it automatically."""
    destination_dir = Path(destination_dir)
    destination_dir.mkdir(parents=True, exist_ok=True)
    final_path = destination_dir / "OllamaSetup.exe"
    temp_path = final_path.with_suffix(".download")
    req = Request(OFFICIAL_WINDOWS_INSTALLER, headers={"User-Agent": "MT5-Auto-Trader/1.4.2"})
    total = 0
    try:
        with urlopen(req, timeout=60) as response, temp_path.open("wb") as output:
            while True:
                block = response.read(1024 * 1024)
                if not block:
                    break
                total += len(block)
                if total > MAX_INSTALLER_BYTES:
                    raise OllamaError("Ollama installer exceeded the 600 MB download safety limit.")
                output.write(block)
                if progress_callback:
                    progress_callback(f"Downloaded {total / (1024 * 1024):.0f} MB")
        with temp_path.open("rb") as check:
            if check.read(2) != b"MZ":
                raise OllamaError("Downloaded file is not a Windows executable. It has not been launched.")
        os.replace(temp_path, final_path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise
    return final_path
