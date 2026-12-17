"""Exercise the shared package against a fresh fixture without contacting Codex."""

import os
from dataclasses import replace
from pathlib import Path
import sys

sys.path.insert(0, sys.argv[1])
for key in ("ZCODE_HOME", "CLAUDE_CONFIG_DIR"):
    os.environ[key] = str(Path(os.environ["CODEX_HOME"]) / key)
import companion
from controls import Gestures, caption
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

# A real completion must be visible even with another CLI still running.
working = snap.current[0]
other = replace(working, sid="other")
watch.update([working, other], snap.now)
finished = replace(other, state="idle", outcome="done", end=snap.now + 1)
watch.update([working, finished], snap.now + 1)
assert watch.focus([working, finished], snap.now + 2).state == "done"
assert watch.focus([working, finished, t], snap.now + 2) == t
assert watch.focus([working, finished], snap.now + 5) == working

for base, cycle, earliest, latest, poses in [
    ("work", 1.5, 10.5, 16.5, {"idle", "input", "drink"}),
    ("idle", 5.533, 5.533, 11.066, {"ask", "input", "drink"}),
]:
    gestures = Gestures()
    played = set()
    for _ in range(3):
        assert gestures.choose(base, "lively", base, earliest - .01, cycle) == base
        pose = gestures.choose(base, "lively", base, latest, cycle)
        played.add(pose)
        # While loading, continue requesting the same clip. Once loaded,
        # play the entire loop, even if the previous pose was on screen for longer.
        assert gestures.choose(base, "lively", base, latest + 2, cycle) == pose
        assert gestures.choose(base, "lively", pose, 4.9, 5) == pose
        assert gestures.choose(base, "lively", pose, 5, 5, paused=True) == pose
        assert gestures.choose(base, "lively", pose, 5, 5) == base
    assert played == poses
    assert gestures.choose(base, "calm", base, latest, cycle) == base
    assert gestures.choose(base, "off", base, 3600, cycle) == base
    assert gestures.choose(base, "lively", base, latest, cycle) in poses
    assert gestures.choose("stale", "lively", pose, 1, 5) == "idle"
    for state in ("ask", "input", "done", "error"):
        assert gestures.choose(state, "lively", pose, 1, 5) == state
for pace in ("lively", "calm", "off"):
    gestures = Gestures()
    for elapsed in (0, 40, 120, 3600):
        assert gestures.choose("sleep", pace, "sleep", elapsed, 3.767) == "sleep"
    for state in ("work", "ask", "input"):
        assert gestures.choose(state, pace, "sleep", 40, 3.767) == state
assert caption([working], working) == ("1 个执行中", "work")
print("Gesture timing, attention priority and parallel completion passed")
