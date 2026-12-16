import random
import re
from agents import UUID
from monitor import LABEL


class Gestures:
    """Choose a pose without changing status, badges, or notifications."""

    # Wait whole typing/idle loops. A sleeping pet uses seconds (one still).
    intervals = {
        "work": (7, 11),
        "idle": (1, 2),
        "sleep": (24, 38),
    }
    choices = {
        "work": ("drink", "idle", "input"),
        "idle": ("ask", "input", "drink"),
        "sleep": ("idle", "input", "ask"),
    }

    def __init__(self):
        self.context = None
        self.extra = None
        self.remaining = []

    def choose(self, kind, pace, shown, elapsed, cycle, paused=False):
        if kind not in self.choices or pace == "off":
            self.context = self.extra = None
            return {"unknown": "idle", "stop": "error", "stale": "idle"}.get(kind, kind)
        if self.context != (kind, pace):
            self.context = (kind, pace)
            self.remaining.clear()
            self.extra = None
            self.delay = self.wait(kind, pace)
        if paused:
            return self.extra or kind
        if self.extra:
            # Count only time actually played, excluding asynchronous decoding.
            if shown != self.extra or elapsed < cycle:
                return self.extra
            self.extra = None
            self.delay = self.wait(kind, pace)
        elif shown == kind and elapsed >= self.delay * (1 if kind == "sleep" else cycle):
            if not self.remaining:
                self.remaining = list(self.choices[kind])
                random.shuffle(self.remaining)
            self.extra = self.remaining.pop()
        return self.extra or kind

    def wait(self, kind, pace):
        return random.randint(*self.intervals[kind]) * (3 if pace == "calm" else 1)


def copy_value(t):
    if t.provider == "Claude Code" and re.fullmatch(
        UUID, t.sid.removeprefix("claude:")
    ):
        return "恢复命令", "claude --resume " + t.sid.removeprefix("claude:")
    if t.provider == "Codex" and re.fullmatch(UUID, t.sid):
        return "恢复命令", "codex resume " + t.sid
    return "会话 ID", t.sid.partition(":")[2] or t.sid


def event_at(x, y):
    if 16 < y < 66:
        if 342 < x < 377:
            return "menu"
        if 377 <= x < 415:
            return "close"
    if 144 < y < 181:
        if 18 < x < 125:
            return "current"
        if 125 <= x < 253:
            return "recent"
    if 186 <= y < 414 and 16 < x < 412:
        return int((y - 186) // 57)
    if 421 <= y < 461:
        if 283 < x < 323:
            return "prev"
        if 373 < x < 414:
            return "next"


def caption(tasks, focus):
    if not focus:
        return "噜噜待机", "idle"
    kind = focus.state
    if kind in ("ask", "input", "work"):
        n = sum(t.state == kind for t in tasks)
        return f"{n} 个" + LABEL[kind], kind
    return focus.project[:9] + " · " + LABEL[kind], kind
