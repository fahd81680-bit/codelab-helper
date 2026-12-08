"""The real native helper with a scripted AI in place of OpenAI, for the extension tests.
Started by the test browser through native messaging, exactly like the real helper.
Replies come from the JSON file in $CODELAB_FAKE_REPLIES: {"replies": [...], "delay": seconds}."""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from codelab_assistant import native_host  # noqa: E402
from codelab_assistant.answer import check_answer  # noqa: E402
from codelab_assistant.runner import validate  # noqa: E402
from codelab_assistant.solver import Solver  # noqa: E402
from codelab_assistant.store import Store  # noqa: E402

SCRIPT = Path(os.environ["CODELAB_FAKE_REPLIES"])


class ScriptedLLM:
    def complete(self, messages):
        data = json.loads(SCRIPT.read_text())
        time.sleep(data.get("delay", 0))
        reply = data["replies"].pop(0)
        SCRIPT.write_text(json.dumps(data))
        with open(SCRIPT.with_suffix(".prompts"), "a") as f:
            f.write(json.dumps(messages) + "\n")
        return reply


def main():
    store = Store(Path(os.environ["CODELAB_HOME"]))
    msg = native_host.read_message(sys.stdin.buffer)
    factory = lambda: Solver(store, lambda c, e: validate(c, e), ScriptedLLM(), 2,  # noqa: E731
                             check=lambda ex, code: check_answer(ex, code))
    native_host.write_message(sys.stdout.buffer, native_host.handle(msg, factory, store))


if __name__ == "__main__":
    main()
