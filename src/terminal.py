"""Local GNOME Terminal tab lookup. Never read the PTY or send keystrokes."""

import os
import re
from dataclasses import dataclass
from pathlib import Path

from gi.repository import Gio, GLib

UUID = r"[a-fA-F0-9]{8}-(?:[a-fA-F0-9]{4}-){3}[a-fA-F0-9]{12}"
SERVICE = "org.gnome.Terminal"


@dataclass(frozen=True)
class Tab:
    pid: int
    stamp: int
    tty: str
    screen: str
    cwd: str
    resume: str
    started: float
    foreground: bool

    @property
    def key(self):
        return f"{self.pid}:{self.stamp}:{self.screen}"


def inspect_process(pid, boot=0):
    p = Path("/proc") / str(pid)
    if p.stat().st_uid != os.getuid() or (p / "comm").read_text().strip() != "codex":
        return
    tty = os.readlink(p / "fd/0")
    if not re.fullmatch("/dev/pts/[0-9]+", tty):
        return
    screen = next(
        (
            x.split(b"=")[-1].split(b"/")[-1].decode("ascii").replace("_", "-")
            for x in (p / "environ").read_bytes().split(b"\0")
            if x.startswith(b"GNOME_TERMINAL_SCREEN=/org/gnome/Terminal/screen/")
        ),
        "",
    )
    if not re.fullmatch(UUID, screen):
        return
    stat = (p / "stat").read_text().rsplit(")", 1)[1].split()
    stamp = int(stat[19])
    args = (p / "cmdline").read_bytes().split(b"\0")
    resume = (
        next((s.decode() for s in args if re.fullmatch(UUID.encode(), s)), "")
        if b"resume" in args
        else ""
    )
    return Tab(
        int(pid),
        stamp,
        tty[9:],
        screen,
        os.readlink(p / "cwd"),
        resume,
        boot + stamp / os.sysconf("SC_CLK_TCK"),
        stat[0] not in ("T", "t", "Z") and stat[2] == stat[5],
    )


def tabs():
    boot = int(
        next(
            s.split()[1]
            for s in Path("/proc/stat").read_text().splitlines()
            if s.startswith("btime ")
        )
    )
    found = []
    for entry in os.scandir("/proc"):
        if not entry.name.isdecimal():
            continue
        try:
            if entry.stat().st_uid != os.getuid():
                continue
            t = inspect_process(entry.name, boot)
            if t:
                found.append(t)
        except (OSError, ValueError, IndexError):
            continue
    return sorted(found, key=lambda t: int(t.tty))


def match(rows, available, bindings):
    # Explicit per-process bindings, exact resume IDs, then unique launch time + cwd.
    mapping = {}
    used = set()
    for method in ("手动", "恢复", "启动时间"):
        options = {}
        for r in rows:
            sid = r["id"]
            if sid in mapping or r.get("desktop"):
                continue

            def candidate(t):
                if method == "手动":
                    return bindings.get(sid) == t.key
                if method == "恢复":
                    return t.resume == sid
                return (
                    not t.resume
                    and t.cwd == r.get("cwd")
                    and -1.5 <= r.get("created", 0) - t.started <= 6
                )

            options[sid] = [t for t in available if t.key not in used and candidate(t)]
        for sid, items in options.items():
            if len(items) != 1:
                continue
            t = items[0]
            if sum(t in x for x in options.values()) != 1:
                continue
            mapping[sid] = (t, method)
            used.add(t.key)
    return mapping


def provider():
    return Gio.DBusProxy.new_for_bus_sync(
        Gio.BusType.SESSION,
        Gio.DBusProxyFlags.DO_NOT_AUTO_START
        | Gio.DBusProxyFlags.DO_NOT_LOAD_PROPERTIES,
        None,
        SERVICE,
        "/org/gnome/Terminal/SearchProvider",
        "org.gnome.Shell.SearchProvider2",
        None,
    )


def jump(tab, timestamp):
    if not tab:
        return False
    try:
        current = inspect_process(tab.pid)
        if not current or current.key != tab.key or not current.foreground:
            return False
        proxy = provider()
        proxy.set_default_timeout(900)
        if tab.screen not in proxy.GetInitialResultSet("(as)", [""]):
            return False
        proxy.ActivateResult("(sasu)", tab.screen, [], int(timestamp))
        return True
    except (GLib.Error, OSError, ValueError, IndexError):
        return False
