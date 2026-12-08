"""Local Java validation: javac + java on the exercise samples (stdin -> stdout)."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional


@dataclass
class CaseResult:
    passed: bool
    input: str
    expected: str
    actual: str
    error: str = ""
    timed_out: bool = False


def normalize(text: str) -> str:
    """CodeLab compares exactly but ignores trailing whitespace."""
    return "\n".join(line.rstrip() for line in text.strip().splitlines())


def all_passed(results: List[CaseResult]) -> bool:
    return bool(results) and all(r.passed for r in results)


def find_jdk(jdk_bin: str = "") -> Path:
    candidates = [jdk_bin,
                  os.path.join(os.environ.get("JAVA_HOME", ""), "bin"),
                  "/opt/homebrew/opt/openjdk/bin"]
    for c in candidates:
        if c and (Path(c) / "javac").exists():
            return Path(c)
    javac = shutil.which("javac")
    if javac:
        return Path(javac).parent
    raise RuntimeError("No JDK found. Install one (e.g. brew install openjdk) or set jdk_bin in config.json.")


def prepare(source: str):
    """Return (class name, file text). Statement-only answers are wrapped in Main.main."""
    m = re.search(r"\bpublic\s+class\s+(\w+)", source) or re.search(r"\bclass\s+(\w+)", source)
    if m:
        return m.group(1), source
    body = "\n".join("        " + line for line in source.strip("\n").splitlines())
    wrapped = ("import java.util.*;\nimport java.io.*;\n\n"
               "public class Main {\n"
               "    public static void main(String[] args) throws Exception {\n"
               + body + "\n    }\n}\n")
    return "Main", wrapped


def _text(x) -> str:
    if x is None:
        return ""
    return x.decode("utf-8", "replace") if isinstance(x, bytes) else x


def validate(source: str, examples: List[Dict[str, str]], timeout: float, jdk_bin: str = "") -> List[CaseResult]:
    if not examples:
        return []
    jdk = find_jdk(jdk_bin)
    cls, text = prepare(source)
    with tempfile.TemporaryDirectory(prefix="codelab-") as d:
        (Path(d) / f"{cls}.java").write_text(text, encoding="utf-8")
        compiled = subprocess.run(
            [str(jdk / "javac"), "-encoding", "UTF-8", "-d", d, str(Path(d) / f"{cls}.java")],
            capture_output=True, text=True, timeout=60,
        )
        if compiled.returncode != 0:
            err = (compiled.stderr or compiled.stdout).strip()[-800:]
            return [CaseResult(False, ex["input"], ex["output"], "", err) for ex in examples]

        results = []
        for ex in examples:
            stdin = ex["input"] + "\n" if ex["input"] else ""
            try:
                p = subprocess.run([str(jdk / "java"), "-Xmx256m", "-cp", d, cls],
                                   input=stdin, capture_output=True, text=True, timeout=timeout)
                out, err, rc, timed_out = p.stdout, p.stderr, p.returncode, False
            except subprocess.TimeoutExpired as e:
                out, err, rc, timed_out = _text(e.stdout), f"Timed out after {timeout}s", -1, True
            passed = not timed_out and rc == 0 and normalize(out) == normalize(ex["output"])
            results.append(CaseResult(passed, ex["input"], ex["output"], out, err.strip()[-800:], timed_out))
    return results


def compile_only(source: str, jdk_bin: str = "") -> tuple:
    """(ok, error text). Compiles the answer with javac and does not run it."""
    jdk = find_jdk(jdk_bin)
    cls, text = prepare(source)
    with tempfile.TemporaryDirectory(prefix="codelab-") as d:
        path = Path(d) / f"{cls}.java"
        path.write_text(text, encoding="utf-8")
        c = subprocess.run([str(jdk / "javac"), "-encoding", "UTF-8", "-d", d, str(path)],
                           capture_output=True, text=True, timeout=60)
        return c.returncode == 0, (c.stderr or c.stdout).strip()[-800:]
