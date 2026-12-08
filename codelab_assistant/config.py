"""Site configuration. Lab selectors were read from the live page (see README)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, fields
from pathlib import Path


@dataclass
class SiteConfig:
    base_url: str = "https://codelab.turingscraft.com"
    lab_path: str = "/lab"
    login_path: str = "/login"
    chrome_path: str = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    cdp_port: int = 9222  # Chrome runs independently with --remote-debugging-port on this port
    panel_selector: str = "#wbOne-tabpanel"  # the work area
    editor_selector: str = "#brace-editor, .ace_editor"  # ACE editor; its id varies by question type
    submit_selector: str = "#wbOne-tabpanel button.btn-green"
    grading_timeout_s: float = 45.0
    run_timeout_s: float = 5.0
    jdk_bin: str = ""  # empty = auto-detect (JAVA_HOME, /opt/homebrew/opt/openjdk, PATH)
    llm_model: str = "gpt-4.1-mini"
    max_llm_calls: int = 2

    @classmethod
    def load(cls, path: Path) -> "SiteConfig":
        if not path.exists():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        if str(data.get("llm_model", "")).startswith("claude-"):
            data.pop("llm_model")
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known})


def home_dir() -> Path:
    """State directory: $CODELAB_HOME, or .codelab/ in the current folder."""
    return Path(os.environ.get("CODELAB_HOME") or Path.cwd() / ".codelab")
