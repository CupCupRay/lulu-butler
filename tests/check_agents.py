"""Read synthetic ZCode and Claude Code records with an isolated Codex fixture."""

from pathlib import Path
import json
import os
import sqlite3
import sys
import tempfile
import time

sys.path.insert(0, sys.argv[1])
sys.argv[0] = sys.argv[1]
import companion
import monitor
from controls import copy_value


def run(base):
    z = base / "zcode"
    a = base / "claude"
    os.environ.update(ZCODE_HOME=str(z), CLAUDE_CONFIG_DIR=str(a))
    # Use the same UUID as the first Codex fixture to check provider separation.
    sid = "12345678-1234-1234-1234-123456789ab0"
    zid = "sess_" + sid
    now = int(time.time() * 1000)
    (z / "cli/db").mkdir(parents=True)
    (z / "v2").mkdir()
    (a / "sessions").mkdir(parents=True)
    project = a / "projects" / "Example"
    project.mkdir(parents=True)
    reg = a / "sessions" / f"{os.getpid()}.json"
    tr = project / f"{sid}.jsonl"

    def session(status, wait=None):
        reg.write_text(
            json.dumps(
                dict(
                    sessionId=sid,
                    cwd="C:/ClaudeExample",
                    pid=os.getpid(),
                    status=status,
                    waitingFor=wait,
                    startedAt=now,
                    updatedAt=now,
                )
            ),
            encoding="utf-8",
        )

    def log(role, text, **extra):
        data = dict(
            type=role,
            sessionId=sid,
            cwd="C:/ClaudeExample",
            uuid="e",
            timestamp=now,
            message={"content": text, **extra},
        )
        with tr.open("a", encoding="utf-8") as f:
            f.write(json.dumps(data) + "\n")

    session("waiting", "permission")
    log("user", "计划任务")
    log("user", [{"type": "tool_result", "content": "PRIVATE_TOOL_RESULT"}])
    zdb = sqlite3.connect(z / "cli/db/db.sqlite")
    idx = sqlite3.connect(z / "v2/tasks-index.sqlite")
    idx.execute(
        "create table tasks(task_id,workspace_path,title,task_status,created_at,updated_at,archived,deleted,cli_deleted)"
    )
    idx.execute(
        "insert into tasks values(?,?,?,?,?,?,0,0,0)",
        (zid, "C:/ZExample", "Z title", "running", now, now),
    )
    idx.commit()
    zdb.executescript("""
      create table session(id,directory,title,time_created,time_updated,last_outcome,time_archived,time_deleted,parent_id);
      create table session_runtime_presence(session_id,process_id);
      create table turn_usage(session_id,turn_id,status,started_at,completed_at,user_message_id);
      create table message(id,session_id,time_created,time_updated,data);
      create table part(session_id,message_id,time_created,time_updated,data);
      create table tool_usage(session_id,turn_id,status,approval_status,tool_name,started_at,completed_at);
    """)
    zdb.execute(
        "insert into session values(?,?,?,?,?,null,null,null,null)",
        (zid, "C:/ZExample", "Z title", now, now),
    )
    zdb.execute("insert into session_runtime_presence values(?,?)", (zid, os.getpid()))
    zdb.execute(
        "insert into turn_usage values(?,'t','running',?,null,'msg')", (zid, now)
    )
    zdb.execute(
        "insert into part values(?,'msg',?,?,?)",
        (zid, now, now, json.dumps({"type": "text", "text": "检查表格"})),
    )
    zdb.execute(
        "insert into part values(?,'answer',?,?,?)",
        (
            zid,
            now,
            now,
            json.dumps(
                {
                    "type": "tool",
                    "tool": "AskUserQuestion",
                    "state": {"status": "running"},
                }
            ),
        ),
    )
    zdb.commit()
    m = monitor.Monitor()
    w = monitor.Watch()
    try:
        snap = m.scan()
        assert not snap.unavailable and len(snap.current) == 3
        assert len({t.sid for t in snap.current}) == 3
        cl, zc, cx = snap.current
        assert (cl.provider, cl.state, zc.provider, zc.state, cx.provider) == (
            "Claude Code",
            "ask",
            "ZCode",
            "input",
            "Codex",
        )
        assert (
            copy_value(cl)[1] == "claude --resume " + sid
            and copy_value(zc)[1] == zid
            and copy_value(cx)[1] == "codex resume " + sid
        )
        w.update(snap.activity(), snap.now)
        assert w.focus(snap.current, snap.now) == cl
        from view import panel, W, H, Clip
        import cairo

        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
        panel(
            cairo.Context(surface),
            snap,
            False,
            0,
            snap.now,
            Clip("idle", 80, True).frames[0],
            monitor.preferences(),
        )
        if os.getenv("LULU_SAMPLE"):
            surface.write_to_png(os.environ["LULU_SAMPLE"])
        session("busy")
        zdb.execute(
            "insert into tool_usage values(?,'t','running','pending','Read',?,null)",
            (zid, now),
        )
        zdb.commit()
        snap = m.scan()
        assert snap.current[0].state == "ask" and snap.current[0].provider == "ZCode"
        assert any(
            t.state == "work" and t.provider == "Claude Code" for t in snap.current
        )
        w.update(snap.activity(), snap.now)
        log(
            "assistant",
            [
                dict(type="thinking", thinking="PRIVATE_REASONING"),
                dict(type="text", text="计划完成"),
            ],
            stop_reason="end_turn",
        )
        session("idle")
        zdb.execute("update turn_usage set status='completed',completed_at=?", (now,))
        zdb.execute(
            "insert into message values('a',?,?,?,?)",
            (
                zid,
                now,
                now,
                json.dumps(dict(role="assistant", finish="stop", parentID="msg")),
            ),
        )
        zdb.execute(
            "insert into part values(?,'a',?,?,?)",
            (zid, now, now, json.dumps(dict(type="text", text="表格完成"))),
        )
        idx.execute("update tasks set task_status='completed'")
        idx.commit()
        zdb.commit()
        snap = m.scan()
        assert (
            len(snap.recent) == 8 and sum(t.state == "done" for t in snap.recent) == 7
        )
        assert {
            e.provider for e in w.update(snap.activity(), snap.now) if e.state == "done"
        } == {"ZCode", "Claude Code"}
        _, body, ok = companion.today(False, False, {})
        assert ok and all(
            word in body
            for word in (
                "Codex",
                "ZCode",
                "Claude Code",
                "检查表格",
                "表格完成",
                "计划任务",
                "计划完成",
            )
        )
        assert "PRIVATE_" not in body
        _, private, ok = companion.today(False, True, {})
        assert ok and all(
            word not in private
            for word in ("检查表格", "表格完成", "计划任务", "计划完成", "Example")
        )
        monitor.HOME = base / "missing"
        solo = monitor.Monitor()
        try:
            snap = solo.scan()
            assert len(snap.current) == 2 and not snap.online
            _, text, ok = companion.today(False, False, {})
            assert ok and "计划完成" in text and "表格完成" in text
        finally:
            solo.close()

        # ZCode 4 leaves the previous outcome in both databases during a new
        # request. Only the new messages and live process identify this turn.
        idx.execute("update tasks set task_status='interrupted'")
        idx.commit()
        zdb.execute("update turn_usage set status='cancelled'")
        zdb.execute("update session set last_outcome='interrupted'")
        fresh = now + 1000
        reply = dict(role="assistant", parentID="q2", anchor={"turnId": "t2"})
        for mid, offset, data in [
            ("q2", 0, {"role": "user"}),
            ("discarded", 1, dict(reply, finish="stream_recovery_discarded")),
            ("retry", 2, reply),
        ]:
            zdb.execute(
                "insert into message values(?,?,?,?,?)",
                (mid, zid, fresh + offset, fresh + offset, json.dumps(data)),
            )
        zdb.commit()

        def current_zcode():
            return [t for t in m.scan().current if t.provider == "ZCode"]

        (task,) = current_zcode()
        assert (task.state, task.tid, task.start) == ("work", "t2", fresh / 1000)
        daily = list(monitor.agents.zcode(z, 0, now / 1000, True, False))
        assert [(t.tid, t.state) for t in daily] == [("t2", "work"), ("t", "stop")]
        zdb.execute("update session_runtime_presence set process_id=0")
        zdb.commit()
        assert not current_zcode()
        zdb.execute("update session_runtime_presence set process_id=?", (os.getpid(),))
        zdb.execute(
            "insert into tool_usage values(?,'t2','running','pending','Read',?,null)",
            (zid, fresh + 3),
        )
        zdb.commit()
        assert current_zcode()[0].state == "ask"
        zdb.execute(
            "insert into turn_usage values(?,'t2','cancelled',?,?,'q2')",
            (zid, fresh, fresh + 4),
        )
        zdb.commit()
        assert current_zcode()[0].state == "stop"
        zdb.execute(
            "update message set data=? where id='retry'",
            (json.dumps(dict(reply, finish="stop")),),
        )
        zdb.execute("update turn_usage set status='completed' where turn_id='t2'")
        zdb.commit()
        assert current_zcode()[0].state == "idle"
        zdb.execute("delete from turn_usage where turn_id='t2'")
        zdb.execute("update message set data=? where id='discarded'", (json.dumps(reply),))
        zdb.commit()
        # A finished reply must not revive the preceding unfinished attempt.
        assert current_zcode()[0].state == "stop"
    finally:
        m.close()
        zdb.close()
        idx.close()


with tempfile.TemporaryDirectory() as tmp:
    run(Path(tmp))
print("Multi-tool panel, states, completion, summaries and privacy passed")
