"""Read local ZCode and Claude Code activity without changing either application's settings."""

from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import sqlite3

UUID = r"[\da-fA-F]{8}-(?:[\da-fA-F]{4}-){3}[\da-fA-F]{12}"
ACTIVE = {"work", "ask", "input", "stale"}
OUTCOME = {"done": "completed", "stop": "interrupted", "error": "failed"}
READ_ERRORS = (
    OSError,
    sqlite3.Error,
    ValueError,
    TypeError,
    OverflowError,
    AttributeError,
)


@dataclass
class Turn:
    source: str
    sid: str
    tid: str
    cwd: str
    state: str
    start: float
    seen: float
    end: float = 0
    title: str = ""
    live: bool = False
    question: str = ""
    answer: str = ""


def alive(pid):
    if not isinstance(pid, int) or not 0 < pid < 2**31:
        return False
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    # os.kill(pid, 0) can terminate processes on Windows. Only query a wait handle.
    import ctypes as c

    api = c.WinDLL("kernel32")
    api.OpenProcess.restype = c.c_void_p
    handle = api.OpenProcess(0x100000, False, pid)
    if not handle:
        return False
    try:
        return api.WaitForSingleObject(c.c_void_p(handle), 0) == 258
    finally:
        api.CloseHandle(c.c_void_p(handle))


def db(path):
    conn = sqlite3.connect(
        path.absolute().as_uri() + "?mode=ro", uri=True, timeout=0.15
    )
    conn.execute("PRAGMA query_only=ON")
    conn.execute("BEGIN")
    return closing(conn)


def zstatus(value):
    return {
        "running": "work",
        "busy": "work",
        "inProgress": "work",
        "in_progress": "work",
        "waiting": "input",
        "waiting_for_input": "input",
        "waiting_for_approval": "ask",
        "completed": "done",
        "error": "error",
        "failed": "error",
        "cancelled": "stop",
        "canceled": "stop",
        "interrupted": "stop",
        "paused": "idle",
    }.get(value, "unknown")


def ztext(c, sid, mid, assistant=False):
    if not mid:
        return ""
    if assistant:
        row = c.execute(
            """select id from message where session_id=?
            and json_extract(data,'$.parentID')=? and json_extract(data,'$.role')='assistant'
            and json_extract(data,'$.finish') in ('stop','completed')
            and coalesce(json_extract(data,'$.synthetic'),0)=0
            order by time_created desc limit 1""",
            (sid, mid),
        ).fetchone()
        if not row:
            return ""
        mid = row[0]
    return " ".join(
        r[0] or ""
        for r in c.execute(
            """select substr(json_extract(data,'$.text'),1,4096)
        from part where session_id=? and message_id=? and json_extract(data,'$.type')='text'
        and coalesce(json_extract(data,'$.synthetic'),0)=0 and coalesce(json_extract(data,'$.ignored'),0)=0
        order by time_created limit 4""",
            (sid, mid),
        )
    )


def zpending(c, sid, after):
    # ZCode 4 can leave both task_status and last_outcome on the previous
    # result until it writes turn_usage at the end of the new turn.
    return c.execute(
        """with latest as (
            select id, data from message
            where session_id=? and time_created>=?
              and json_extract(data,'$.role')='assistant'
            order by time_created desc, id desc limit 1
        )
        select json_extract(a.data,'$.anchor.turnId'), u.id, u.time_created, a.id
        from latest a join message u on u.session_id=?
            and u.id=json_extract(a.data,'$.parentID')
        where u.time_created>=? and json_extract(u.data,'$.role')='user'
            and coalesce(json_extract(u.data,'$.synthetic'),0)=0
            and coalesce(json_extract(a.data,'$.synthetic'),0)=0
            and json_extract(a.data,'$.error') is null
            and json_extract(a.data,'$.time.completed') is null
            and json_extract(a.data,'$.finish') is null""",
        (sid, after, sid, after),
    ).fetchone()


def zcode(root, since, now, daily, include_text):
    index = root / "v2/tasks-index.sqlite"
    cli = root / "cli/db/db.sqlite"
    tasks = {}
    if index.is_file():
        try:
            with db(index) as c:
                for sid, cwd, title, state, created, changed, hidden in c.execute("""
                    select task_id,workspace_path,title,task_status,created_at,updated_at,
                    archived or deleted or cli_deleted from tasks"""):
                    tasks[sid] = (
                        cwd,
                        title,
                        state,
                        created / 1000,
                        changed / 1000,
                        hidden,
                    )
        except READ_ERRORS:
            if not cli.is_file():
                raise
    used = set()
    if cli.is_file():
        with db(cli) as c:
            tables = {
                r[0]
                for r in c.execute("select name from sqlite_master where type='table'")
            }
            loaded = set()
            if "session_runtime_presence" in tables:
                loaded = {
                    sid
                    for sid, pid in c.execute(
                        "select session_id,process_id from session_runtime_presence"
                    )
                    if alive(pid)
                }
            sessions = {}
            for (
                sid,
                cwd,
                title,
                created,
                changed,
                last,
                archived,
                deleted,
                parent,
            ) in c.execute("""
                select id,directory,title,time_created,time_updated,last_outcome,time_archived,time_deleted,parent_id from session"""):
                if parent or deleted or archived or (sid in tasks and tasks[sid][-1]):
                    used.add(sid)
                    continue
                sessions[sid] = (cwd, title, created / 1000, changed / 1000, last)
            # A completed turn may belong to an open window. Presence alone never means busy.
            turns = {}
            if "turn_usage" in tables:
                for sid, tid, status, t0, t1, mid in c.execute(
                    """
                    select session_id,turn_id,status,started_at,completed_at,user_message_id
                    from turn_usage where started_at>=? or completed_at>=? or completed_at is null
                    order by started_at desc""",
                    (since * 1000, since * 1000),
                ):
                    if sid in sessions and (daily or sid not in turns):
                        turns.setdefault(sid, []).append(
                            (tid, zstatus(status), t0 / 1000, (t1 or 0) / 1000, mid)
                        )
            for sid, (cwd, title, created, changed, last) in sessions.items():
                used.add(sid)
                desk = tasks.get(sid)
                desk_state = zstatus(desk[2]) if desk else "unknown"
                if desk:
                    title = desk[1] or title
                    changed = max(changed, desk[4])
                live = sid in loaded
                records = turns.get(sid, [])
                assistant_id = None
                if live and "message" in tables and (not records or records[0][3]):
                    after = round(records[0][3] * 1000) if records else 0
                    pending = zpending(c, sid, max(after, int((now - 86400) * 1000)))
                    if pending and (not records or pending[0] != records[0][0]):
                        tid, mid, start_ms, assistant_id = pending
                        active = (tid or mid, "work", start_ms / 1000, 0, mid)
                        records = [active] + (records if daily else [])
                # A desktop turn may reach the index before CLI accounting is updated.
                if (
                    records
                    and records[0][3]
                    and desk_state in ACTIVE
                    and desk[4] > records[0][3] + 0.5
                ):
                    if not daily:
                        records = []
                    else:
                        records.insert(0, ("", desk_state, desk[4], 0, None))
                if not records and (changed >= since or (live and not daily)):
                    state = desk_state if desk_state != "unknown" else zstatus(last)
                    records = [
                        ("", state, created, changed if state in OUTCOME else 0, None)
                    ]
                for i, (tid, state, start, end, mid) in enumerate(records):
                    seen = max(start, end)
                    if i == 0:
                        seen = max(seen, changed)
                        if (
                            not end
                            and desk_state in ACTIVE
                            and state not in ("input", "ask")
                        ):
                            state = desk_state
                        if not end and state not in OUTCOME:
                            if "message" in tables:
                                stamp = c.execute(
                                    "select max(time_updated) from message where session_id=? and time_created>=?",
                                    (sid, start * 1000),
                                ).fetchone()[0]
                                seen = max(seen, (stamp or 0) / 1000)
                            if "part" in tables:
                                if assistant_id:
                                    stamp = c.execute(
                                        "select max(time_updated) from part where session_id=? and message_id=?",
                                        (sid, assistant_id),
                                    ).fetchone()[0]
                                    seen = max(seen, (stamp or 0) / 1000)
                                tool = c.execute(
                                    """select json_extract(data,'$.tool'),json_extract(data,'$.state.status'),time_updated
                                    from part where session_id=? and time_created>=? and json_extract(data,'$.type')='tool'
                                    order by time_created desc limit 1""",
                                    (sid, start * 1000),
                                ).fetchone()
                                if tool:
                                    name, phase, at = tool
                                    seen = max(seen, at / 1000)
                                    if phase in (
                                        "waiting_for_approval",
                                        "permission_required",
                                        "pending_approval",
                                    ):
                                        state = "ask"
                                    elif phase in ("running", "pending") and name in (
                                        "AskUserQuestion",
                                        "question",
                                    ):
                                        state = "input"
                            if "tool_usage" in tables and tid:
                                approval = c.execute(
                                    """select approval_status,tool_name from tool_usage
                                    where session_id=? and turn_id=? and status='running'
                                    and completed_at is null order by started_at desc limit 1""",
                                    (sid, tid),
                                ).fetchone()
                                if approval:
                                    if approval[0] in (
                                        "pending",
                                        "waiting",
                                        "requested",
                                        "pending_approval",
                                    ):
                                        state = "ask"
                                    elif approval[1] == "AskUserQuestion":
                                        state = "input"
                    if not live and (
                        seen < since or (state in ACTIVE and now - seen > 900)
                    ):
                        state = "unknown"
                    if seen < since and not (live and (not daily or state in ACTIVE)):
                        continue
                    rec = Turn(
                        "ZCode",
                        "zcode:" + sid,
                        str(tid),
                        cwd or "",
                        state,
                        start,
                        seen,
                        end,
                        title or "",
                        live and i == 0,
                    )
                    if (
                        include_text
                        and mid
                        and "part" in tables
                        and "message" in tables
                    ):
                        rec.question = ztext(c, sid, mid)
                        rec.answer = ztext(c, sid, mid, True)
                    yield rec
    for sid, (cwd, title, status, created, seen, hidden) in tasks.items():
        if sid not in used and not hidden and seen >= since:
            state = zstatus(status)
            if state in ACTIVE and now - seen > 900:
                state = "unknown"
            yield Turn(
                "ZCode",
                "zcode:" + sid,
                "",
                cwd or "",
                state,
                created,
                seen,
                seen if state in OUTCOME else 0,
                title or "",
            )


def seconds(value):
    if isinstance(value, (int, float)):
        return value / 1000 if value > 1e11 else value
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def claude_sessions(root):
    for p in (root / "sessions").glob("*.json"):
        if not p.stem.isdigit() or p.is_symlink() or not p.is_file():
            continue
        try:
            info = p.stat()
            if info.st_size > 128 * 1024:
                continue
            d = json.loads(p.read_text(encoding="utf-8"))
            sid = d.get("sessionId", "")
            if (
                not re.fullmatch(UUID, sid)
                or d.get("pid") != int(p.stem)
                or not alive(d["pid"])
            ):
                continue
            status = d.get("status")
            state = {
                "busy": "work",
                "running": "work",
                "idle": "idle",
                "waiting": "input",
                "error": "error",
            }.get(status, "unknown")
            wait = str(d.get("waitingFor", "")).lower()
            if state == "input" and ("permission" in wait or "approval" in wait):
                state = "ask"
            started = seconds(d.get("startedAt") or info.st_mtime)
            seen = seconds(d.get("updatedAt") or info.st_mtime)
            yield (
                sid,
                Turn(
                    "Claude Code",
                    "claude:" + sid,
                    "",
                    d.get("cwd") or "",
                    state,
                    started,
                    seen,
                    live=True,
                ),
            )
        except READ_ERRORS:
            continue


def text_blocks(content):
    if isinstance(content, str):
        return content
    return " ".join(
        b.get("text", "")
        for b in content
        if isinstance(b, dict) and b.get("type") == "text"
    )


def transcript(path, sid, daily, include_text):
    """Skip tool output, thinking, synthetic messages and subagent transcripts."""
    current = None
    cwd = ""
    with path.open("rb") as f:
        if not daily and f.seek(0, 2) > 256 * 1024:
            f.seek(-256 * 1024, 2)
            f.readline(256 * 1024)
        else:
            f.seek(0)
        while line := f.readline(1024 * 1024):
            if not line.endswith(b"\n"):
                while line and not line.endswith(b"\n"):
                    line = f.readline(1024 * 1024)
                continue
            try:
                d = json.loads(line)
                kind = d.get("type")
                if (
                    d.get("isSidechain")
                    or d.get("isMeta")
                    or d.get("sessionId", sid) != sid
                ):
                    continue
                if kind not in ("user", "assistant", "system"):
                    continue
                at = seconds(d.get("timestamp"))
                cwd = d.get("cwd") or cwd
                m = d.get("message") or {}
                content = m.get("content", [])
                if kind == "user" and (
                    isinstance(content, str)
                    or any(
                        isinstance(b, dict) and b.get("type") == "text" for b in content
                    )
                ):
                    if current and daily:
                        yield current
                    current = Turn(
                        "Claude Code",
                        "claude:" + sid,
                        str(d.get("uuid") or at),
                        cwd,
                        "unknown",
                        at,
                        at,
                    )
                    if include_text:
                        current.question = text_blocks(content)[:4096]
                elif kind == "assistant" or (
                    kind == "system" and d.get("subtype") == "turn_duration"
                ):
                    if current is None:
                        current = Turn(
                            "Claude Code", "claude:" + sid, "", cwd, "unknown", 0, at
                        )
                    current.seen = at
                    if d.get("isApiErrorMessage"):
                        current.state, current.end = "error", at
                    elif kind == "system" or m.get("stop_reason") in (
                        "end_turn",
                        "stop_sequence",
                    ):
                        if current.state != "error":
                            current.state, current.end = "done", at
                    if (
                        include_text
                        and kind == "assistant"
                        and m.get("stop_reason") != "tool_use"
                        and not d.get("isApiErrorMessage")
                    ):
                        current.answer = text_blocks(content)[:4096]
            except READ_ERRORS:
                continue
    if current:
        yield current


@lru_cache(maxsize=256)
def tail(path, sid, mtime, size):
    # Only metadata is cached. Copies keep changing liveness out of the cache.
    return next(transcript(path, sid, False, False), None)


def claude(root, since, now, daily, include_text):
    live = dict(claude_sessions(root))
    for directory in (root / "projects").glob("*"):
        if not directory.is_dir() or directory.is_symlink():
            continue
        for path in directory.glob("*.jsonl"):
            sid = path.stem
            if not re.fullmatch(UUID, sid) or path.is_symlink() or not path.is_file():
                continue
            try:
                stat = path.stat()
                if stat.st_mtime < since and sid not in live:
                    continue
                if daily:
                    rows = [
                        r
                        for r in transcript(path, sid, True, include_text)
                        if r.seen >= since
                    ]
                else:
                    last = tail(path, sid, stat.st_mtime_ns, stat.st_size)
                    rows = [replace(last)] if last else []
                if rows and sid in live:
                    info = live.pop(sid)
                    if (
                        info.state in ACTIVE
                        and rows[-1].end
                        and info.seen > rows[-1].end
                    ):
                        if not daily:
                            rows.clear()
                        rows.append(replace(info, start=info.seen))
                    last = rows[-1]
                    last.live = True
                    last.cwd = info.cwd or last.cwd
                    if not last.end and (
                        info.state in ACTIVE
                        or info.state == "error"
                        or last.state == "unknown"
                    ):
                        last.state = info.state
                    if last.state in ACTIVE:
                        last.end = 0
                        last.seen = max(info.seen, last.seen)
                for row in rows:
                    if row.seen >= since or (
                        row.live and (not daily or row.state in ACTIVE)
                    ):
                        yield row
            except READ_ERRORS:
                continue
    for row in live.values():
        if not daily or row.state in ACTIVE:
            yield row


def collect(now, since, *, daily=False, private=False):
    home = Path.home()
    records = []
    available = []
    failed = []
    for label, root, reader in (
        ("ZCode", Path(os.getenv("ZCODE_HOME") or home / ".zcode"), zcode),
        (
            "Claude Code",
            Path(os.getenv("CLAUDE_CONFIG_DIR") or home / ".claude"),
            claude,
        ),
    ):
        if label == "ZCode":
            present = (root / "cli/db/db.sqlite").is_file() or (
                root / "v2/tasks-index.sqlite"
            ).is_file()
        else:
            present = (root / "sessions").is_dir() or (root / "projects").is_dir()
        if not present:
            continue
        try:
            found = list(reader(root, since, now, daily, daily and not private))
            records.extend(found)
            available.append(label)
        except READ_ERRORS:
            failed.append(label)
    return records, tuple(available), tuple(failed)
