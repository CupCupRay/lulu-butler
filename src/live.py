"""Read local Codex TUI status from the existing app server."""

import json
import os
import socket
import time
from contextlib import contextmanager
from pathlib import Path

try:
    import websocket
except ImportError:
    websocket = None


@contextmanager
def connect():
    if websocket is None:
        raise RuntimeError("websocket-client unavailable")
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    path = home / "app-server-control" / "app-server-control.sock"
    with local_socket(path) as sock:
        conn = websocket.create_connection(
            "ws://localhost/", socket=sock, timeout=2, suppress_origin=True
        )
        try:
            yield initialize(conn)
        finally:
            conn.close()


@contextmanager
def local_socket(path):
    if os.name != "nt":
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(2)
            sock.connect(str(path))
            yield sock
        return
    # WinSock supports AF_UNIX on modern Windows. CPython for Windows
    # may not expose sockaddr_un, so pass the local path to WinSock directly.
    import ctypes as c, struct

    address = os.fsencode(str(path))
    if not path.parent.is_dir() or len(address) >= 108:
        raise OSError("local endpoint unavailable")
    addr = struct.pack("<H108s", 1, address)
    with socket.socket(1, socket.SOCK_STREAM, 0) as sock:
        ws = c.WinDLL("ws2_32.dll")
        ws.connect.argtypes = [c.c_size_t, c.c_char_p, c.c_int]
        if ws.connect(sock.fileno(), addr, len(addr)) != 0:
            raise OSError(ws.WSAGetLastError(), "Codex connection unavailable")
        sock.settimeout(2)
        yield sock


def initialize(conn):
    sequence = 0

    def request(method, **params):
        nonlocal sequence
        sequence += 1
        conn.send(json.dumps({"id": sequence, "method": method, "params": params}))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            message = json.loads(conn.recv())
            if "method" in message or message.get("id") != sequence:
                continue
            if "error" in message:
                raise RuntimeError(f"{method}: {message['error']['message']}")
            return message["result"]
        raise TimeoutError(method)

    request("initialize", clientInfo={"name": "local_pet_status", "version": "0.1"})
    conn.send(json.dumps({"method": "initialized"}))
    return request


def query_threads(request, desktop=False):
    cursor = None
    ids = {}
    cursors = set()
    while True:
        page = request("thread/loaded/list", limit=100, cursor=cursor)
        ids.update(dict.fromkeys(page["data"]))
        cursor = page.get("nextCursor")
        if not cursor:
            break
        if cursor in cursors:
            raise RuntimeError("repeated cursor")
        cursors.add(cursor)

    rows = []
    for thread_id in ids:
        try:
            thread = request("thread/read", threadId=thread_id, includeTurns=False)[
                "thread"
            ]
        except RuntimeError:
            # A thread may unload between list and read.
            continue
        is_tui = (
            thread.get("originator") == "codex-tui" or thread.get("source") == "cli"
        )
        if thread.get("threadSource") != "user" or not (
            is_tui or (desktop and thread.get("source") == "vscode")
        ):
            continue
        status = thread["status"]
        flags = status.get("activeFlags", [])
        state = status["type"]
        if state == "active":
            if "waitingOnApproval" in flags:
                state = "waitingOnApproval"
            elif "waitingOnUserInput" in flags:
                state = "waitingOnUserInput"
        row = {
            "id": thread_id,
            "cwd": thread["cwd"],
            "state": state,
            "flags": flags,
            "name": thread.get("name") or "",
            "desktop": not is_tui,
            "created": thread.get("createdAt", 0),
            "updated": thread.get("updatedAt", 0),
        }
        try:
            turns = request(
                "thread/turns/list",
                threadId=thread_id,
                limit=1,
                sortDirection="desc",
                itemsView="notLoaded",
            )["data"]
            if turns:
                row["turn"] = {
                    key: turns[0].get(key)
                    for key in (
                        "id",
                        "status",
                        "startedAt",
                        "completedAt",
                        "durationMs",
                    )
                }
        except RuntimeError:
            row["turnUnavailable"] = True
        rows.append(row)
    return rows
