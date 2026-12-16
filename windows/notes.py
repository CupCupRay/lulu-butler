"""Native, on-demand Windows companion window. No browser or local web server."""

import ctypes as c
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import threading

from __main__ import (
    fn,
    ptr,
    ws,
    integer,
    long,
    u,
    user,
    gdi,
    module,
    default,
    area,
    create,
    show,
    foreground,
    check,
    gettitle,
)
import companion


class Notes:
    def __init__(self, owner):
        self.owner = owner
        self.hwnd = None
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.job = None
        self.history = []
        self.chat = ""
        self.draft = ""
        self.daily = None
        self.scope = None
        self.ready = False
        self.font = None
        self.send = fn(user, "SendMessageW", long, ptr, u, c.c_size_t, long)
        self.set = fn(user, "SetWindowTextW", integer, ptr, ws)
        self.enable = fn(user, "EnableWindow", integer, ptr, integer)

    def build(self):
        a = area(self.owner.x, self.owner.y)
        ratio = min(
            self.owner.scale, (a.right - a.left) / 556, (a.bottom - a.top) / 524
        )

        def px(v):
            return round(v * ratio)

        self.hwnd = check(
            create(
                0x80,
                "LuluNotesWindow",
                "噜噜 · 小结与聊天",
                0x00CA0000,
                max(a.left, self.owner.x - px(544)),
                max(a.top, min(self.owner.y, a.bottom - px(504))),
                px(536),
                px(504),
                self.owner.pet,
                None,
                module,
                None,
            )
        )
        self.font = check(
            fn(gdi, "CreateFontW", ptr, *([integer] * 13), ws)(
                -px(16), 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, "Microsoft YaHei UI"
            )
        )

        def child(kind, title, x, y, width, height, num, style=0):
            h = check(
                create(
                    0,
                    kind,
                    title,
                    0x50010000 | style,
                    px(x),
                    px(y),
                    px(width),
                    px(height),
                    self.hwnd,
                    num,
                    module,
                    None,
                )
            )
            self.send(h, 0x30, self.font, 1)
            return h

        child("BUTTON", "今日小结", 12, 12, 110, 32, 1)
        child("BUTTON", "和噜噜聊天", 130, 12, 120, 32, 2)
        self.refresh = child("BUTTON", "刷新摘录", 390, 12, 112, 32, 3)
        self.output = child("EDIT", "", 12, 56, 490, 274, 4, 0x00A010C4)
        self.entry = child("EDIT", "", 12, 338, 490, 53, 5, 0x00801044)
        self.send(self.entry, 0xC5, 2000, 0)
        self.send(self.output, 0xC5, companion.LIMIT, 0)
        self.note = child("STATIC", "", 12, 398, 360, 52, 6)
        self.action = child("BUTTON", "发送", 380, 398, 122, 38, 7)

    def settings(self):
        return date.today(), self.owner.cfg["desktop"], self.owner.cfg["private"]

    def text(self, hwnd):
        buf = c.create_unicode_buffer(2 * companion.LIMIT + 1024)
        gettitle(hwnd, buf, len(buf))
        return buf.value.replace("\r\n", "\n").strip()

    def display(self, text):
        self.set(self.output, text.replace("\n", "\r\n"))

    def open(self, daily):
        if self.hwnd is None:
            self.build()
        if not daily:
            self.set(self.hwnd, "噜噜 · 和噜噜聊天")
        if self.daily != daily:
            self.cancel()
            self.daily = daily
            show(self.refresh, int(daily))
            show(self.entry, int(not daily))
            if daily:
                self.load()
            else:
                self.display(self.chat)
                self.send(self.output, 0xCF, 1, 0)
                self.set(self.action, "发送")
                self.set(self.note, "仅向 Codex 发送聊天内容。关闭程序后清空。")
        elif daily and self.scope != self.settings():
            self.load()
        show(self.hwnd, 5)
        foreground(self.hwnd)
        fn(user, "SetFocus", ptr, ptr)(self.output if daily else self.entry)

    def cancel(self):
        if self.job:
            self.job[1].set()
            self.job[0].cancel()
            self.job = None
        self.enable(self.entry, True)
        self.enable(self.refresh, True)
        self.enable(self.action, True)

    def load(self):
        self.cancel()
        self.scope = self.settings()
        self.ready = False
        self.draft = ""
        self.set(self.action, "生成小结")
        self.display("")
        self.set(self.note, "正在读取本机摘录，尚未发送。")
        self.enable(self.action, False)
        active = {
            t.sid: t.tid
            for t in self.owner.snap.current
            if t.state in ("work", "stale", "input", "ask")
        }
        self.job = (
            self.pool.submit(companion.today, *self.scope[1:], active),
            threading.Event(),
            "read",
            "",
        )

    def restore(self):
        if self.daily:
            self.display(self.draft)
            self.draft = ""
            self.send(self.output, 0xCF, 0, 0)
            self.set(self.note, "可编辑摘录。生成时将上方各工具的摘录发给 Codex。")
            self.set(self.action, "生成小结")
        else:
            self.set(self.action, "发送")
            self.set(self.note, "仅向 Codex 发送聊天内容。")

    def submit(self):
        if self.job:
            self.cancel()
            self.restore()
            return
        if self.daily:
            if self.scope != self.settings():
                self.load()
                return
            if self.draft:
                self.restore()
                return
            msg = self.text(self.output)
            if not self.ready or not 0 < len(msg) <= companion.LIMIT:
                self.set(self.note, "请保留 1 至 20000 个字的摘录。")
                return
            self.draft = msg
            prompt = companion.daily_prompt(msg)
            self.send(self.output, 0xCF, 1, 0)
        else:
            msg = self.text(self.entry)
            if not msg:
                return
            prompt = companion.chat_prompt(self.history, msg)
        cancel = threading.Event()
        self.job = (
            self.pool.submit(companion.reply, prompt, cancel),
            cancel,
            "reply",
            msg,
        )
        self.enable(self.entry, False)
        self.enable(self.refresh, False)
        self.set(self.action, "停止")
        self.set(self.note, "噜噜正在思考…")

    def poll(self):
        if not self.job or not self.job[0].done():
            return
        future, _, kind, msg = self.job
        self.job = None
        self.cancel()
        try:
            result = future.result()
        except Exception as exc:
            if kind == "read":
                self.enable(self.action, False)
                self.set(self.note, "暂时无法读取本机记录，请检查 Codex 后刷新。")
            else:
                self.restore()
                self.set(
                    self.note,
                    str(exc)
                    if isinstance(exc, RuntimeError)
                    else "调用 Codex 失败，请检查安装和登录。",
                )
            return
        if kind == "read":
            title, body, self.ready = result
            self.draft = body
            self.restore()
            self.enable(self.action, self.ready)
            self.set(self.hwnd, "噜噜 · " + title)
        elif self.daily:
            self.display(result)
            self.set(self.action, "返回摘录")
            self.set(self.note, "小结已生成，可选择文字复制。")
        else:
            self.history = (self.history + [(msg, result)])[-8:]
            self.chat = (self.chat + "我  " + msg + "\n噜噜  " + result + "\n\n")[
                -20000:
            ]
            self.display(self.chat)
            self.send(self.output, 0xB1, 0, -1)
            self.send(self.output, 0xB1, 0xFFFFFFFFFFFFFFFF, -1)
            self.send(self.output, 0x115, 7, 0)
            self.set(self.entry, "")
            self.restore()

    def event(self, msg, wp, lp):
        if msg == 0x111 and wp >> 16 == 0 and lp:
            n = wp & 0xFFFF
            if n in (1, 2):
                self.open(n == 1)
            elif n == 3:
                self.load()
            elif n == 7:
                self.submit()
            return 0
        if msg == 0x10 or (msg == 0x111 and wp == 2 and not lp):
            show(self.hwnd, 0)
            return 0
        return default(self.hwnd, msg, wp, lp)

    def shutdown(self):
        self.cancel()
        self.pool.shutdown(wait=True, cancel_futures=True)
        if self.font:
            fn(gdi, "DeleteObject", integer, ptr)(self.font)
