"""Exercise the shared package against a fresh fixture without contacting Codex."""

import os
from pathlib import Path
import sys

sys.path.insert(0, sys.argv[1])
for key in ("ZCODE_HOME", "CLAUDE_CONFIG_DIR"):
    os.environ[key] = str(Path(os.environ["CODEX_HOME"]) / key)
import companion
from monitor import Monitor, Watch, task

assert Path(os.environ["CODEX_HOME"]).is_dir()
m = Monitor()
try:
    snap = m.scan()
finally:
    m.close()
assert not snap.online and snap.history_ok
assert len(snap.current) == 1 and len(snap.recent) == 6
assert snap.current[0].state == "work"
watch = Watch()
for status, expected in (("waitingOnApproval", "ask"), ("waitingOnUserInput", "input")):
    t = task(dict(id="waiting", state=status), {}, {}, snap.now, 10)
    assert t.state == expected and watch.focus(snap.current + [t], snap.now) == t
_, text, ok = companion.today(False, False, {})
assert ok and "检查图册排版" in text
_, private, ok = companion.today(False, True, {})
assert ok and "检查图册排版" not in private and "Projects" not in private
assert "检查图册排版" not in companion.chat_prompt([], "你好")
print("Status, daily preview and privacy checks passed")
