"""Read-only task snapshots for Codex, ZCode and Claude Code. Persist only local user preferences."""

import json
import os
import sqlite3
import stat
import tempfile
import time
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path

import agents
import live

if os.name != "nt":
    import terminal

HOME = (
    Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser().absolute()
)
CONFIG = (
    Path(
        os.getenv("LOCALAPPDATA" if os.name == "nt" else "XDG_CONFIG_HOME")
        or Path.home() / ".config"
    )
    / "lulu-butler"
    / "settings.json"
)
LABEL = {
    "ask": "待审批",
    "input": "待回答",
    "work": "执行中",
    "stale": "无更新",
    "done": "已完成",
    "stop": "已中断",
    "error": "失败",
    "unknown": "未知",
    "idle": "空闲",
    "sleep": "休息中",
}
RANK = list(LABEL)
# Preview only. Taking a sip never changes task state.
LABEL["drink"] = "探头喝水"
PACES = {"lively": "活泼", "calm": "悠闲", "off": "仅跟随任务"}
OUTCOMES = {
    "completed": "done",
    "interrupted": "stop",
    "failed": "error",
    "inProgress": "work",
}
STATES = {
    "active": "work",
    "waitingOnApproval": "ask",
    "waitingOnUserInput": "input",
    "systemError": "error",
    "idle": "idle",
}


def runtime():
    d = Path(os.getenv("XDG_RUNTIME_DIR") or "/tmp") / (
        "lulu-codex-" + str(os.getuid())
    )
    d.mkdir(mode=0o700, exist_ok=True)
    st = d.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise OSError("运行目录异常")
    return d


def preferences():
    defaults = dict(
        notify=False,
        desktop=False,
        width=96,
        pace="lively",
        quiet=10,
        aliases={},
        bindings={},
        x=None,
        y=None,
        private=False,
    )
    try:
        obj = json.loads(CONFIG.read_text(encoding="utf-8"))
        for key, val in defaults.items():
            x = obj.get(key)
            if key in ("x", "y"):
                if type(x) is int and abs(x) < 100000:
                    defaults[key] = x
            elif type(x) is type(val):
                defaults[key] = (
                    {k: v for k, v in x.items() if isinstance(v, str)}
                    if isinstance(val, dict)
                    else x
                )
    except (OSError, ValueError, AttributeError):
        pass
    if defaults["quiet"] not in (0, 5, 10, 30):
        defaults["quiet"] = 10
    if defaults["pace"] not in PACES:
        defaults["pace"] = "lively"
    return defaults


def save(config):
    CONFIG.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=CONFIG.parent, mode="w", encoding="utf-8", delete=False
    ) as f:
        json.dump(config, f, ensure_ascii=False, indent=2)
    os.replace(f.name, CONFIG)


@dataclass(frozen=True)
class Task:
    sid: str
    tid: str
    project: str
    source: str
    state: str
    start: float
    seen: float
    end: float
    title: str = ""
    outcome: str = ""
    tab: object = None
    method: str = ""
    detail: str = ""

    @property
    def provider(self):
        return self.source if self.source in ("ZCode", "Claude Code") else "Codex"

    def duration(self, now):
        return max(0, (self.end or now) - self.start) if self.start else 0

    @property
    def tag(self):
        return self.sid[-6:]

    @property
    def key(self):
        return self.sid, self.tid, self.state


@dataclass
class Snapshot:
    current: list
    recent: list
    tabs: list
    online: bool
    history_ok: bool
    now: float
    sources: tuple = ()
    unavailable: tuple = ()

    def activity(self):
        # Keep a just-finished session long enough to trigger a single transition.
        ids = {t.sid for t in self.current}
        return self.current + [
            replace(t, state="idle") if t.state == "done" else t
            for t in self.recent
            if t.sid not in ids
            and t.end
            and (t.provider != "Codex" or not self.online)
            and 0 <= self.now - t.end < 45
        ]


def connect_db(stem):
    files = [
        p for p in HOME.glob(stem + "_*.sqlite") if p.stem[len(stem) + 1 :].isdigit()
    ]
    if not files:
        raise FileNotFoundError(stem)
    path = max(files, key=lambda p: int(p.stem.split("_")[-1]))
    conn = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.35)
    conn.execute("PRAGMA query_only=ON")
    conn.execute("BEGIN")
    return closing(conn)


def history(desktop, now):
    rows = []
    with connect_db("state") as st, connect_db("thread_history") as hist:
        for sid, cwd, src, origin, updated, created, name in st.execute(
            """
            select id,cwd,source,originator,updated_at,created_at,name from threads
            where archived=0 and coalesce(thread_source,'user')='user'
              and (source in ('cli','exec') or (source='vscode' and (originator='codex-tui' or ?)))
              and updated_at>=? order by updated_at desc""",
            (int(desktop), int(now) - 86400),
        ):
            row = hist.execute(
                "select turn_id,status,started_at,completed_at from thread_turns where thread_id=? order by rollout_ordinal desc limit 1",
                (sid,),
            ).fetchone()
            if not row:
                continue
            tid, status, start, end = row
            if status != "inProgress" and (end or updated) < now - 86400:
                continue
            rows.append(
                dict(
                    id=sid,
                    cwd=cwd,
                    name=name or "",
                    created=created,
                    updated=updated,
                    desktop=src == "vscode" and origin != "codex-tui",
                    exec=src == "exec",
                    turn=dict(id=tid, status=status, startedAt=start, completedAt=end),
                )
            )
    return rows


def progress(rows):
    facts = {}
    with connect_db("thread_history") as db:
        for r in rows:
            tid = r.get("turn", {}).get("id")
            if not tid or r.get("state") != "active":
                continue
            item = db.execute(
                """select item_type,created_at_ms,started_at_ms,completed_at_ms from thread_items
                where thread_id=? and turn_id=? order by rollout_ordinal desc limit 1""",
                (r["id"], tid),
            ).fetchone()
            if item:
                running = (
                    item[0]
                    in (
                        "commandExecution",
                        "mcpToolCall",
                        "dynamicToolCall",
                        "collabAgentToolCall",
                    )
                    and not item[3]
                )
                facts[(r["id"], tid)] = (max(x or 0 for x in item[1:]) / 1000, running)
    return facts


def task(r, links, facts, now, quiet):
    sid = r["id"]
    turn = r.get("turn", {})
    tid = turn.get("id", "")
    outcome = OUTCOMES.get(turn.get("status"), "")
    state = (
        STATES.get(r.get("state"), "unknown") if "state" in r else outcome or "unknown"
    )
    if state == "idle" and outcome in ("error", "stop"):
        state = outcome
    start = turn.get("startedAt") or 0
    end = turn.get("completedAt") or 0
    if state in ("ask", "input", "work") and end:
        start = end = 0
    last, running = facts.get((sid, tid), (0, False))
    seen = max(start, end, last or r.get("updated", 0))
    detail = ""
    if state == "work" and running:
        detail = "命令运行中"
    elif state == "work" and last and quiet and now - seen >= quiet * 60:
        state = "stale"
    tab, method = links.get(sid, (None, ""))
    project = Path(r.get("cwd") or "").name or "本机"
    source = "桌面" if r.get("desktop") else ("执行" if r.get("exec") else "TUI")
    return Task(
        sid,
        tid,
        project,
        source,
        state,
        start,
        seen,
        end,
        r.get("name", "").strip(),
        outcome,
        tab,
        method,
        detail,
    )


class Monitor:
    def __init__(self):
        self.connection = None
        self.request = None
        self.available = []
        self.next_scan = 0
        self.recent = []
        self.next_db = 0
        self.desktop = None
        self.history_ok = False

    def close(self):
        if self.connection:
            try:
                self.connection.__exit__(None, None, None)
            except OSError:
                pass
            finally:
                self.connection = self.request = None

    def scan(self, desktop=False, quiet=10, bindings=None):
        now = time.time()
        try:
            if not self.request:
                self.connection = live.connect()
                self.request = self.connection.__enter__()
            rows = live.query_threads(self.request, desktop)
            online = True
        except Exception:
            self.close()
            rows = []
            online = False
        if now >= self.next_db or desktop != self.desktop or not online:
            try:
                self.recent = history(desktop, now)
                self.history_ok = True
            except (OSError, sqlite3.Error, ValueError):
                self.history_ok = False
                if desktop != self.desktop:
                    self.recent = []
            self.desktop = desktop
            self.next_db = now + 6
        if os.name != "nt" and now >= self.next_scan:
            try:
                self.available = terminal.tabs()
            except (OSError, ValueError):
                self.available = []
            self.next_scan = now + 6
        extra, sources, unavailable = agents.collect(now, now - 86400)
        if not online and not self.history_ok and not sources:
            raise OSError("状态暂不可用")
        if not online:
            # A historical inProgress alone does not prove that a terminal is still alive.
            rows = [
                dict(r, state="active")
                for r in self.recent
                if r["turn"]["status"] == "inProgress"
            ]
        try:
            facts = progress(rows)
        except (OSError, sqlite3.Error):
            facts = {}
        links = (
            {}
            if os.name == "nt"
            else terminal.match(rows, self.available, bindings or {})
        )
        current = [task(r, links, facts, now, quiet) for r in rows]
        recent = [task(r, links, {}, now, 0) for r in self.recent]
        for row in extra:
            state = row.state
            if quiet and state == "work" and now - row.seen >= 60 * quiet:
                state = "stale"
            item = Task(
                row.sid,
                row.tid,
                Path(str(row.cwd)).name or "本机",
                row.source,
                state,
                row.start,
                row.seen,
                row.end,
                row.title,
                row.state,
            )
            if row.seen >= now - 86400:
                recent.append(item)
            if row.live or state in agents.ACTIVE:
                current.append(replace(item, state="idle") if state == "done" else item)
        recent.sort(key=lambda t: -t.seen)
        current.sort(key=lambda t: (RANK.index(t.state), -t.start, t.sid))
        return Snapshot(
            current,
            recent,
            self.available,
            online,
            self.history_ok or bool(sources),
            now,
            sources,
            unavailable,
        )


# AgentPet Linux mood priority: requests for attention outrank activity.
# https://github.com/tranhuuhuy297/agentpet-linux/blob/c4354ac906/crates/agentpet-core/src/mood.rs
class Watch:
    def __init__(self):
        self.previous = None
        self.flash = None
        self.until = 0
        self.rest = None

    def update(self, tasks, now):
        events = []
        index = {t.sid: t for t in tasks}
        for t in tasks:
            prev = self.previous and self.previous.get(t.sid)
            if t.state in ("ask", "input", "stale", "error", "stop") and (
                not prev or t.key != prev.key
            ):
                if prev or t.state in ("ask", "input"):
                    events.append(t)
            elif (
                prev
                and t.state == "idle"
                and t.outcome == "done"
                and (prev.tid != t.tid or prev.outcome != "done")
                and t.end
                and now - t.end < 45
            ):
                events.append(replace(t, state="done"))
        self.previous = index
        if events:
            self.flash = min(events, key=lambda t: RANK.index(t.state))
            self.until = now + (4 if self.flash.state == "done" else 7)
        if self.flash:
            cur = index.get(self.flash.sid)
            if (
                now >= self.until
                or not cur
                or cur.tid != self.flash.tid
                or cur.state
                != ("idle" if self.flash.state == "done" else self.flash.state)
            ):
                self.flash = None
        if any(t.state in ("work", "ask", "input", "stale") for t in tasks):
            self.rest = None
        elif self.rest is None:
            self.rest = now
        return events

    def focus(self, tasks, now):
        for k in ("ask", "input"):
            for t in tasks:
                if t.state == k:
                    return t
        # Celebrate a finished turn even if another session is still busy.
        if self.flash and now < self.until:
            return self.flash
        for k in ("work", "stale"):
            for t in tasks:
                if t.state == k:
                    return t
