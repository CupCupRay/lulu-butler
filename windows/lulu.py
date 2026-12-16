"""Lulu for Windows. Local status only, layered native windows, no admin rights."""

import ctypes as c
from ctypes import wintypes as w
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import time, sys, traceback
import cairo
from monitor import Monitor, Snapshot, Watch, LABEL, PACES, save, preferences
from view import W, H, Clip, pet, pet_height, panel
from controls import Gestures, event_at, caption, copy_value

user = c.WinDLL("user32", use_last_error=True)
gdi = c.WinDLL("gdi32", use_last_error=True)
kernel = c.WinDLL("kernel32", use_last_error=True)
ptr = c.c_void_p
long = c.c_ssize_t
u = c.c_uint
integer = c.c_int
ws = c.c_wchar_p
by = c.byref


def fn(lib, name, ret, *args):
    f = getattr(lib, name)
    f.restype = ret
    f.argtypes = args
    return f


proc_type = c.WINFUNCTYPE(long, ptr, u, c.c_size_t, long)


class WC(c.Structure):
    _fields_ = [
        ("style", u),
        ("proc", proc_type),
        ("cls", integer),
        ("extra", integer),
        ("hinst", ptr),
        ("icon", ptr),
        ("cursor", ptr),
        ("brush", ptr),
        ("menu", ws),
        ("name", ws),
    ]


class Bitmap(c.Structure):
    _fields_ = [
        ("size", u),
        ("width", integer),
        ("height", integer),
        ("planes", c.c_ushort),
        ("depth", c.c_ushort),
        ("rest", u * 6),
    ]


class MonitorInfo(c.Structure):
    _fields_ = [("size", u), ("rect", w.RECT), ("work", w.RECT), ("flags", u)]


def check(result):
    if not result:
        raise c.WinError(c.get_last_error())
    return result


module = fn(kernel, "GetModuleHandleW", ptr, ws)(None)
default = fn(user, "DefWindowProcW", long, ptr, u, c.c_size_t, long)
create = fn(
    user,
    "CreateWindowExW",
    ptr,
    u,
    ws,
    ws,
    u,
    integer,
    integer,
    integer,
    integer,
    ptr,
    ptr,
    ptr,
    ptr,
)
show = fn(user, "ShowWindow", integer, ptr, integer)
position = fn(
    user, "SetWindowPos", integer, ptr, ptr, integer, integer, integer, integer, u
)
getdc = fn(user, "GetDC", ptr, ptr)
release = fn(user, "ReleaseDC", integer, ptr, ptr)
compatible = fn(gdi, "CreateCompatibleDC", ptr, ptr)
makedib = fn(gdi, "CreateDIBSection", ptr, ptr, ptr, u, ptr, ptr, u)
select = fn(gdi, "SelectObject", ptr, ptr, ptr)
delete = fn(gdi, "DeleteObject", integer, ptr)
deldc = fn(gdi, "DeleteDC", integer, ptr)
layer = fn(
    user, "UpdateLayeredWindow", integer, ptr, ptr, ptr, ptr, ptr, ptr, u, ptr, u
)
foreground = fn(user, "SetForegroundWindow", integer, ptr)
getmonitor = fn(user, "MonitorFromPoint", ptr, w.POINT, u)
getarea = fn(user, "GetMonitorInfoW", integer, ptr, ptr)
getpos = fn(user, "GetCursorPos", integer, ptr)
message = fn(user, "MessageBoxW", integer, ptr, ws, ws, u)
pidof = fn(user, "GetWindowThreadProcessId", u, ptr, ptr)
getclass = fn(user, "GetClassNameW", integer, ptr, ws, integer)
gettitle = fn(user, "GetWindowTextW", integer, ptr, ws, integer)
isvisible = fn(user, "IsWindowVisible", integer, ptr)


def cursor():
    pt = w.POINT()
    getpos(by(pt))
    return pt.x, pt.y


def area(x, y):
    m = MonitorInfo()
    m.size = c.sizeof(m)
    check(getarea(getmonitor(w.POINT(x, y), 2), by(m)))
    return m.work


def paintwin(hwnd, x, y, width, height, scale, fn, *args):
    width, height = round(width * scale), round(height * scale)
    screen = check(getdc(None))
    dc = check(compatible(screen))
    bits = ptr()
    bmp = check(
        makedib(dc, by(Bitmap(40, width, -height, 1, 32)), 0, by(bits), None, 0)
    )
    old = select(dc, bmp)
    try:
        raw = (c.c_ubyte * (width * height * 4)).from_address(bits.value)
        c.memset(bits, 0, len(raw))
        s = cairo.ImageSurface.create_for_data(raw, cairo.FORMAT_ARGB32, width, height)
        cr = cairo.Context(s)
        cr.scale(scale, scale)
        fn(cr, *args)
        s.flush()
        check(
            layer(
                hwnd,
                screen,
                by(w.POINT(x, y)),
                by(w.SIZE(width, height)),
                dc,
                by(w.POINT(0, 0)),
                0,
                by(u(0x01FF0000)),
                2,
            )
        )
        s.finish()
    finally:
        select(dc, old)
        delete(bmp)
        deldc(dc)
        release(None, screen)


def menu(hwnd, items):
    hm = check(fn(user, "CreatePopupMenu", ptr)())
    add = fn(user, "AppendMenuW", integer, ptr, u, c.c_size_t, ws)
    try:
        for i, item in enumerate(items):
            add(hm, 0 if item else 0x800, i + 1, item)
        foreground(hwnd)
        x, y = cursor()
        # Request a native popup outside the pet, including a pointer margin.
        bounds = w.RECT()
        check(fn(user, "GetWindowRect", integer, ptr, ptr)(app.pet, by(bounds)))
        gap = round(12 * app.scale)
        bounds.left = min(bounds.left, x) - gap
        bounds.right = max(bounds.right, x) + gap
        bounds.top = min(bounds.top, y) - gap
        bounds.bottom = max(bounds.bottom, y) + gap

        class Params(c.Structure):
            _fields_ = [("size", u), ("exclude", w.RECT)]

        params = Params(c.sizeof(Params), bounds)
        return fn(user, "TrackPopupMenuEx", u, ptr, u, integer, integer, ptr, ptr)(
            hm, 0x102, x, y, hwnd, by(params)
        )
    finally:
        fn(user, "DestroyMenu", integer, ptr)(hm)


def copytext(hwnd, text):
    data = (text + "\0").encode("utf-16-le")
    check(fn(user, "OpenClipboard", integer, ptr)(hwnd))
    block = None
    try:
        block = check(fn(kernel, "GlobalAlloc", ptr, u, c.c_size_t)(2, len(data)))
        mem = check(fn(kernel, "GlobalLock", ptr, ptr)(block))
        c.memmove(mem, data, len(data))
        fn(kernel, "GlobalUnlock", integer, ptr)(block)
        check(user.EmptyClipboard())
        check(fn(user, "SetClipboardData", ptr, u, ptr)(13, block))
        block = None
    finally:
        if block:
            fn(kernel, "GlobalFree", ptr, ptr)(block)
        user.CloseClipboard()


def windows():
    found = {}
    cb = c.WINFUNCTYPE(integer, ptr, long)

    @cb
    def visit(hwnd, _):
        name = c.create_unicode_buffer(256)
        getclass(hwnd, name, 256)
        if isvisible(hwnd) and name.value in (
            "CASCADIA_HOSTING_WINDOW_CLASS",
            "ConsoleWindowClass",
            "VirtualConsoleClass",
            "mintty",
            "org.wezfurlong.wezterm",
        ):
            title = c.create_unicode_buffer(150)
            gettitle(hwnd, title, 150)
            pid = u()
            pidof(hwnd, by(pid))
            found[(hwnd, pid.value)] = title.value.replace("&", "&&")[:60] or name.value
        return 1

    fn(user, "EnumWindows", integer, cb, long)(visit, 0)
    return found


class App:
    def __init__(self):
        self.cfg = preferences()
        self.monitor = Monitor()
        self.watch = Watch()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.pending = None
        self.next_poll = 0
        self.snap = Snapshot([], [], [], False, False, 0)
        self.error = "连接中"
        self.page = 0
        self.recent = False
        self.open = False
        self.flash = ""
        self.expires = 0
        self.press = None
        self.clips = OrderedDict()
        self.last = None
        self.start = time.monotonic()
        self.manual = None
        self.paused = False
        self.elapsed = 0
        self.hover = None
        self.bindings = {}
        self.did_test = False
        self.old_key = None
        self.gestures = Gestures()
        self.clip = self.outgoing = None
        self.avatar = Clip("idle", 96, True).frames[0]
        self.width = max(72, min(320, self.cfg["width"]))
        self.x, self.y = self.cfg["x"], self.cfg["y"]
        work = area(self.x or 0, self.y or 0)
        if self.x is None or self.y is None:
            self.x = work.right - 160
            self.y = work.bottom - 170
        self.pet = create_window("噜噜总管家", self.x, self.y)
        self.board = create_window("噜噜 · 终端会话", self.x, self.y)
        from notes import Notes

        self.notes = Notes(self)
        self.scale = self.dpi()
        self.clamp()
        self.tick()
        show(self.pet, 4)
        check(
            fn(user, "SetTimer", c.c_size_t, ptr, c.c_size_t, u, ptr)(
                self.pet, 1, 16, None
            )
        )

    def dpi(self):
        try:
            return max(1, min(3, fn(user, "GetDpiForWindow", u, ptr)(self.pet) / 96))
        except AttributeError:
            return 1

    def clamp(self):
        a = area(self.x, self.y)
        self.x = max(a.left, min(self.x, a.right - round(self.width * self.scale)))
        self.y = max(
            a.top, min(self.y, a.bottom - round(pet_height(self.width) * self.scale))
        )

    def persist(self):
        self.cfg.update(width=self.width, x=self.x, y=self.y)
        if "--smoke" in sys.argv:
            return
        try:
            save(self.cfg)
        except OSError:
            self.note("设置未能保存")

    def zoom(self, width):
        width = max(72, min(320, width))
        self.x += round((self.width - width) * self.scale / 2)
        self.y += round((pet_height(self.width) - pet_height(width)) * self.scale)
        self.width = width
        self.clamp()
        self.last = None
        self.persist()
        self.refresh()

    def note(self, text):
        self.flash = text
        self.expires = time.monotonic() + 3
        self.refresh()

    def tasks(self):
        return self.snap.recent if self.recent else self.snap.current

    def refresh(self):
        if not self.open:
            return
        self.page = max(0, min(self.page, max(0, (len(self.tasks()) - 1) // 4)))
        a = area(self.x, self.y)
        self.panel_scale = min(
            self.scale, (a.right - a.left) / W, (a.bottom - a.top) / H
        )
        w = round(W * self.panel_scale)
        h = round(H * self.panel_scale)
        x = self.x - w - 10
        if x < a.left:
            x = self.x + round(self.width * self.scale) + 10
        x = max(a.left, min(x, a.right - w))
        y = max(
            a.top,
            min(self.y + round(pet_height(self.width) * self.scale) - h, a.bottom - h),
        )
        paintwin(
            self.board,
            x,
            y,
            W,
            H,
            self.panel_scale,
            panel,
            self.snap,
            self.recent,
            self.page,
            time.time(),
            self.avatar,
            self.cfg,
            self.hover,
            self.flash,
            self.error,
        )

    def toggle(self):
        self.open = not self.open
        self.refresh()
        show(self.board, 4 if self.open else 0)

    def tick(self):
        now = time.monotonic()
        if self.pending and self.pending.done():
            f = self.pending
            self.pending = None
            try:
                snap = f.result()
            except Exception:
                self.error = "未连接 Codex"
            else:
                self.error = ""
                self.snap = snap
                rows = snap.activity()
                self.watch.update(rows, snap.now)
                if (
                    not snap.online
                    and not snap.current
                    and snap.recent
                    and not self.open
                ):
                    self.recent = True
                elif not self.open and snap.current:
                    self.recent = False
            self.refresh()
        if not self.pending and now >= self.next_poll:
            self.pending = self.pool.submit(
                self.monitor.scan, self.cfg["desktop"], self.cfg["quiet"]
            )
            self.next_poll = now + 1.6
        if self.flash and now > self.expires:
            self.flash = ""
            self.refresh()
        tasks = self.snap.current
        focus = self.watch.focus(tasks, time.time())
        label, k = caption(tasks, focus)
        if self.error:
            label, k = ("正在连接" if self.error == "连接中" else "未连接"), "idle"
        elif not focus and self.watch.rest and time.time() - self.watch.rest >= 180:
            label, k = "休息中", "sleep"
        if self.manual and (now >= self.manual[1] or k in ("input", "ask")):
            self.manual = None
        if self.manual:
            k = self.manual[0]
            label = LABEL[k]
        key = self.gestures.choose(
            k, "off" if self.manual or self.error else self.cfg["pace"], self.old_key,
            self.elapsed, self.clip.ms / 1000 if self.clip else 0, self.paused,
        )
        res = min(576, max(192, round(self.width * self.scale)))
        req = (key, res)
        if req not in self.clips:
            self.clips[req] = Clip(*req)
            while (
                len(self.clips) > 1
                and sum(
                    len(x.frames) * x.frames[0].get_stride() * x.frames[0].get_height()
                    for x in self.clips.values()
                )
                > 82 * 1024**2
            ):
                self.clips.popitem(last=False)
        self.clips.move_to_end(req)
        if self.old_key != key:
            self.outgoing = (
                (self.clip.frame(self.elapsed), self.old_key) if self.old_key else None
            )
            self.start = now = time.monotonic()
            self.old_key = key
        self.clip = self.clips[req]
        if not self.paused:
            self.elapsed = now - self.start
        frame = self.clip.frame(self.elapsed)
        mix = min(1, self.elapsed / 0.24) if self.outgoing and not self.paused else 1
        if mix == 1:
            self.outgoing = None
        phase = int(now * 8) / 4 if key == "sleep" and not self.paused else 0
        tag = (self.width, self.scale, frame, k, label, phase, mix)
        if tag != self.last:
            paintwin(
                self.pet,
                self.x,
                self.y,
                self.width,
                pet_height(self.width),
                self.scale,
                pet,
                self.width,
                frame,
                label,
                k,
                key,
                self.outgoing,
                mix * mix * (3 - 2 * mix),
                phase,
            )
            self.last = tag

    def options(self):
        widths = [72, 96, 120, 168, 240]
        actions = ["work", "ask", "input", "done", "error", "stale", "sleep"]
        labels = [
            "收起会话" if self.open else "查看会话",
            "恢复动画" if self.paused else "暂停动画",
            None,
        ]
        labels += [
            ("✓  " if n == self.width else "") + f"{n}  " + desc
            for n, desc in zip(widths, ["迷你", "默认", "小号", "中号", "大号"])
        ]
        labels += [
            None,
            "显示名称" if self.cfg["private"] else "隐藏会话名称",
            "隐藏 Codex 桌面会话" if self.cfg["desktop"] else "也显示 Codex 桌面会话",
            "无更新提醒  ·  "
            + (str(self.cfg["quiet"]) + " 分钟" if self.cfg["quiet"] else "关闭"),
            None,
        ]
        labels += [
            "预览  ·  " + ("开心敲键盘" if k == "work" else LABEL[k]) for k in actions
        ]
        labels += [
            None, "今日小结", "和噜噜聊天", "动作频率  ·  " + PACES[self.cfg["pace"]],
            None, "退出噜噜",
        ]
        i = menu(self.pet, labels)
        if i == 1:
            self.toggle()
        elif i == 2:
            self.paused = not self.paused
            if not self.paused:
                self.start = time.monotonic() - self.elapsed
        elif 4 <= i <= 8:
            self.zoom(widths[i - 4])
        elif i in (10, 11):
            k = "private" if i == 10 else "desktop"
            self.cfg[k] = not self.cfg[k]
            self.persist()
            self.refresh()
        elif i == 12:
            q = menu(self.pet, ["5 分钟", "10 分钟", "30 分钟", "关闭"])
            if q:
                self.cfg["quiet"] = (5, 10, 30, 0)[q - 1]
                self.persist()
        elif 14 <= i <= 20:
            self.old_key = None
            self.manual = (actions[i - 14], time.monotonic() + 6)
            self.paused = False
        elif i in (22, 23):
            self.notes.open(i == 22)
        elif i == 24:
            pace = menu(self.pet, [
                ("✓  " if k == self.cfg["pace"] else "") + name
                for k, name in PACES.items()
            ])
            if pace:
                self.cfg["pace"] = list(PACES)[pace - 1]
                self.persist()
        elif i == len(labels):
            user.PostQuitMessage(0)

    def choose(self, t, right):
        if right:
            choices = windows()
            idx = menu(
                self.board,
                ["复制" + copy_value(t)[0], "取消窗口绑定", None]
                + ["绑定窗口  ·  " + v for v in choices.values()],
            )
            if idx >= 4:
                self.bindings[t.sid] = list(choices)[idx - 4]
                self.note("已绑定窗口 · 单击会话切换")
                return
            if idx == 2:
                self.bindings.pop(t.sid, None)
                self.note("已取消绑定")
                return
            if idx != 1:
                return
        elif t.sid in self.bindings:
            target = self.bindings[t.sid]
            if target not in windows():
                self.bindings.pop(t.sid)
                self.note("窗口已关闭，请重新绑定")
                return
            hwnd = target[0]
            if fn(user, "IsIconic", integer, ptr)(hwnd):
                show(hwnd, 9)
            if foreground(hwnd):
                self.toggle()
            else:
                self.note("当前无法切换到目标窗口")
            return
        kind, value = copy_value(t)
        try:
            copytext(self.board, value)
            self.note("已复制" + kind + " · " + t.tag)
        except OSError:
            self.note("剪贴板正在使用，请重试")

    def event(self, hwnd, msg, wp, lp):
        if getattr(self, "notes", None) and hwnd == self.notes.hwnd:
            return self.notes.event(msg, wp, lp)
        if msg == 0x113:
            self.notes.poll()
            self.tick()
            if "--smoke" in sys.argv:
                if not self.did_test:
                    self.toggle()
                    self.zoom(120)
                    self.zoom(96)
                    self.manual = ("ask", time.monotonic() + 2)
                    self.notes.open(True)
                    self.did_test = True
                    self.test_until = time.monotonic() + 3
                elif time.monotonic() > self.test_until:
                    if "--fixture" in sys.argv:
                        assert self.notes.ready and "检查图册排版" in self.notes.text(
                            self.notes.output
                        )
                        assert (
                            len(self.snap.current) == 1 and len(self.snap.recent) == 6
                        )
                        assert self.old_key == "work"
                    self.notes.open(False)
                    self.notes.set(self.notes.entry, "窗口测试")
                    assert self.notes.text(self.notes.entry) == "窗口测试"
                    self.recent = True
                    self.refresh()
                    print(
                        "Windows smoke OK",
                        self.snap.online,
                        len(self.snap.current),
                        len(self.snap.recent),
                        ascii(self.error),
                        flush=True,
                    )
                    user.PostQuitMessage(0)
            return 0
        if msg == 0x10 or (msg == 0x100 and wp == 27):
            if self.open:
                self.toggle()
            elif msg == 0x10:
                user.PostQuitMessage(0)
            return 0
        if msg == 0x2E0 and hwnd == self.pet:
            self.scale = max(1, min(3, (wp & 65535) / 96))
            self.last = None
            self.refresh()
            return 0
        if msg == 0x20A:
            step = 1 if c.c_short(wp >> 16).value > 0 else -1
            if hwnd == self.pet:
                self.zoom(self.width + step * (8 if self.width <= 144 else 24))
            else:
                self.page -= step
                self.refresh()
            return 0
        if hwnd == self.board and msg in (0x200, 0x202, 0x205):
            x = c.c_short(lp & 65535).value / self.panel_scale
            y = c.c_short(lp >> 16).value / self.panel_scale
            k = event_at(x, y)
            if msg == 0x200:
                if self.hover != k:
                    self.hover = k
                    self.refresh()
            elif isinstance(k, int) and self.page * 4 + k < len(self.tasks()):
                self.choose(self.tasks()[self.page * 4 + k], msg == 0x205)
            elif msg == 0x205 or k == "menu":
                self.options()
            elif k == "close":
                self.toggle()
            elif k in ("current", "recent"):
                self.recent = k == "recent"
                self.page = 0
                self.refresh()
            elif k in ("next", "prev"):
                self.page += 1 if k == "next" else -1
                self.refresh()
            return 0
        if hwnd == self.pet:
            if msg == 0x205:
                self.options()
                return 0
            if msg == 0x201:
                self.press = (*cursor(), self.x, self.y)
                self.moved = False
                fn(user, "SetCapture", ptr, ptr)(hwnd)
                return 0
            if msg == 0x200 and self.press:
                sx, sy, x, y = self.press
                cx, cy = cursor()
                if self.moved or abs(cx - sx) + abs(cy - sy) > 4:
                    self.moved = True
                    self.x = x + cx - sx
                    self.y = y + cy - sy
                    position(hwnd, -1, self.x, self.y, 0, 0, 0x11)
                    self.refresh()
                return 0
            if msg == 0x202 and self.press:
                self.press = None
                user.ReleaseCapture()
                if self.moved:
                    self.clamp()
                    self.last = None
                    self.persist()
                    self.refresh()
                else:
                    self.toggle()
                return 0
            if msg == 0x215:
                self.press = None
        return default(hwnd, msg, wp, lp)


app = None
failed = False


@proc_type
def handler(hwnd, msg, wp, lp):
    global failed
    try:
        if app:
            return app.event(hwnd, msg, wp, lp)
        return default(hwnd, msg, wp, lp)
    except Exception:
        if not failed:
            failed = True
            report()
            user.PostQuitMessage(1)
        return 0


def report():
    detail = traceback.format_exc()
    if sys.stderr:
        print(detail, file=sys.stderr, flush=True)
    if "--smoke" not in sys.argv:
        message(None, detail[-750:], "噜噜总管家", 16)


def create_window(title, x, y):
    return check(
        create(
            0x80000 | 0x80 | 0x8,
            "LuluButlerWindow",
            title,
            0x80000000,
            x,
            y,
            1,
            1,
            None,
            None,
            module,
            None,
        )
    )


def main():
    global app
    mutex = fn(kernel, "CreateMutexW", ptr, ptr, integer, ws)(
        None, 0, "Local\\LuluButlerWindows2"
    )
    if mutex and c.get_last_error() == 183:
        return 0
    try:
        fn(user, "SetProcessDpiAwarenessContext", integer, ptr)(-4)
    except AttributeError:
        user.SetProcessDPIAware()
    wc = WC(
        0,
        handler,
        0,
        0,
        module,
        None,
        fn(user, "LoadCursorW", ptr, ptr, ptr)(None, 32512),
        None,
        None,
        "LuluButlerWindow",
    )
    check(fn(user, "RegisterClassW", u, ptr)(by(wc)))
    wc.name = "LuluNotesWindow"
    wc.brush = 16  # COLOR_BTNFACE + 1
    check(fn(user, "RegisterClassW", u, ptr)(by(wc)))
    app = App()
    msg = w.MSG()
    try:
        while user.GetMessageW(by(msg), None, 0, 0) > 0:
            if (
                app.notes.hwnd
                and isvisible(app.notes.hwnd)
                and fn(user, "IsDialogMessageW", integer, ptr, ptr)(
                    app.notes.hwnd, by(msg)
                )
            ):
                continue
            user.TranslateMessage(by(msg))
            user.DispatchMessageW(by(msg))
    finally:
        app.notes.shutdown()
        app.pool.shutdown(wait=True)
        app.monitor.close()
    return int(msg.wParam)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        report()
        sys.exit(1)
