import re
from agents import UUID
from monitor import LABEL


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
