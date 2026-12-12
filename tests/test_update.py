import hashlib
import json
from unittest.mock import patch
from app import update


def test_version_comparison():
    assert update._version_tuple("1.10.0") > update._version_tuple("1.9.9")
    assert update._version_tuple("1.1.0") == (1, 1, 0)


def test_download_rejects_bad_hash(tmp_path):
    class FakeResponse:
        def __init__(self): self.sent = False
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, *args):
            if self.sent: return b""
            self.sent = True
            return b"not an installer"
    result = {"installer_url": "https://example.com/setup.exe", "sha256": "0" * 64}
    with patch.object(update, "urlopen", return_value=FakeResponse()):
        try:
            update.download_and_launch_update(result)
        except ValueError as exc:
            assert "integrity check failed" in str(exc)
        else:
            raise AssertionError("Invalid digest was accepted")


def test_manifest_version_and_digest_validation(tmp_path):
    manifest = {"version":"1.2.0", "installer_url":"https://example.com/setup.exe", "sha256":hashlib.sha256(b"x").hexdigest()}
    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, *args): return json.dumps(manifest).encode()
    with patch.object(update, "CONFIG_PATH", tmp_path / "config.json"):
        (tmp_path / "config.json").write_text(json.dumps({"manifest_url":"https://example.com/latest.json"}))
        with patch.object(update, "urlopen", return_value=FakeResponse()):
            result = update.check_for_update("1.1.0")
    assert result["available"] is True
    assert result["latest"] == "1.2.0"
