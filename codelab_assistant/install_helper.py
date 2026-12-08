"""One-time setup for the CodeLab Draft extension's local helper. Safe to run again (it refreshes the copy).

1. Gives the extension a fixed ID (a key in extension/manifest.json), so Chrome lets it reach the helper.
2. Copies the helper code to ~/Library/Application Support/CodeLab Assistant (outside Desktop, which
   macOS guards, so Chrome can start it without a permission prompt).
3. Registers the helper with Chrome (NativeMessagingHosts), allowing only this extension's ID.
The OpenAI key is not copied anywhere: the helper reads ~/.codelab-api-key when it runs.
"""
from __future__ import annotations

import base64
import hashlib
import json
import shutil
import stat
import subprocess
import sys
from pathlib import Path

HOST_NAME = "com.codelab.assistant"
PROJECT = Path(__file__).resolve().parent.parent
EXTENSION = PROJECT / "extension"
KEY_FILE = PROJECT / ".codelab" / "extension-key.pem"  # private; never inside the extension folder
INSTALL = Path.home() / "Library" / "Application Support" / "CodeLab Assistant"
CHROME_HOSTS = Path.home() / "Library" / "Application Support" / "Google" / "Chrome" / "NativeMessagingHosts"
# The helper uses only these modules (standard library only; no Playwright).
HELPER_MODULES = ["__init__.py", "answer.py", "config.py", "db.py", "extract.py", "feedback.py", "native_host.py", "runner.py",
                  "solver.py", "store.py"]


def extension_id(public_der: bytes) -> str:
    """Chrome's ID for an unpacked extension with this public key: sha256, first 32 hex digits, 0-f -> a-p."""
    return "".join("abcdefghijklmnop"[int(c, 16)] for c in hashlib.sha256(public_der).hexdigest()[:32])


def ensure_key() -> str:
    """Create the extension's key once, write it into the manifest, and return the extension ID."""
    KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not KEY_FILE.exists():
        subprocess.run(["openssl", "genrsa", "-out", str(KEY_FILE), "2048"], check=True, capture_output=True)
        KEY_FILE.chmod(0o600)
    der = subprocess.run(["openssl", "rsa", "-in", str(KEY_FILE), "-pubout", "-outform", "DER"],
                         check=True, capture_output=True).stdout
    manifest_path = EXTENSION / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["key"] = base64.b64encode(der).decode("ascii")
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return extension_id(der)


def install(python: str = "/usr/bin/python3") -> str:
    ext_id = ensure_key()
    pkg = INSTALL / "helper" / "codelab_assistant"
    if pkg.exists():
        shutil.rmtree(pkg)
    pkg.mkdir(parents=True)
    for name in HELPER_MODULES:
        shutil.copy2(PROJECT / "codelab_assistant" / name, pkg / name)
    data = INSTALL / "data"
    data.mkdir(exist_ok=True)
    project_cfg = PROJECT / ".codelab" / "config.json"
    if project_cfg.exists():
        shutil.copy2(project_cfg, data / "config.json")

    wrapper = INSTALL / "codelab-helper"
    wrapper.write_text(
        "#!/bin/sh\n"
        "# Started by Chrome for the CodeLab Draft extension. Reads one request, writes one reply.\n"
        f'DIR="{INSTALL}"\n'
        'cd "$DIR" || exit 1\n'
        f'CODELAB_HOME="$DIR/data" PYTHONPATH="$DIR/helper" exec "{python}" -m codelab_assistant.native_host '
        '2>>"$DIR/data/helper-errors.log"\n', encoding="utf-8")
    wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    CHROME_HOSTS.mkdir(parents=True, exist_ok=True)
    (CHROME_HOSTS / f"{HOST_NAME}.json").write_text(json.dumps({
        "name": HOST_NAME,
        "description": "CodeLab Assistant helper (drafts answers; never submits)",
        "path": str(wrapper),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{ext_id}/"],
    }, indent=2) + "\n", encoding="utf-8")
    return ext_id


def main() -> int:
    ext_id = install()
    has_key = (Path.home() / ".codelab-api-key").exists()
    print("CodeLab helper installed.")
    print(f"Extension folder to load in Chrome: {EXTENSION}")
    print(f"Extension ID: {ext_id}")
    if not has_key:
        print("Note: no OpenAI key file found at ~/.codelab-api-key. Drafts need it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
