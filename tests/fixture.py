"""Create six example threads for an isolated smoke test. Requires a new directory."""

import sqlite3
import time
from pathlib import Path
import sys

folder = Path(sys.argv[1])
folder.mkdir(parents=True)
now = int(time.time())
with (
    sqlite3.connect(folder / "state_5.sqlite") as s,
    sqlite3.connect(folder / "thread_history_1.sqlite") as h,
):
    s.execute(
        "create table threads(id,cwd,source,originator,updated_at,created_at,name,archived,thread_source)"
    )
    h.execute(
        "create table thread_turns(thread_id,turn_id,status,started_at,completed_at,rollout_ordinal,first_user_item_id,final_agent_item_id)"
    )
    h.execute(
        "create table thread_items(thread_id,turn_id,item_type,created_at_ms,started_at_ms,completed_at_ms,rollout_ordinal,item_id,item_json)"
    )
    for n in range(6):
        sid = f"12345678-1234-1234-1234-123456789ab{n}"
        s.execute(
            "insert into threads values(?,?,?,?,?,?,?,?,?)",
            (
                sid,
                "C:/Projects/图册",
                "cli",
                "codex-tui",
                now,
                now - 300,
                "测试会话 " + str(n),
                0,
                "user",
            ),
        )
        h.execute(
            "insert into thread_turns values(?,?,?,?,?,?,?,?)",
            (
                sid,
                n,
                "completed" if n else "inProgress",
                now - 120,
                now - 10 if n else None,
                1,
                "q",
                None,
            ),
        )
        h.execute(
            "insert into thread_items values(?,?,?,?,?,?,?,?,?)",
            (
                sid,
                n,
                "userMessage",
                now * 1000,
                now * 1000,
                None,
                1,
                "q",
                '{"type":"userMessage","content":[{"type":"text","text":"检查图册排版"}]}',
            ),
        )
