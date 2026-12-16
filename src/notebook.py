"""Transient daily review and conversation window for Lulu."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
import threading
from gi.repository import Gdk, GLib, Gtk, Pango
import companion

CSS = b"""
window {background: #fffcf6; color:#412d21;}
label {color:#412d21; font-size:10.5pt;}
label.title {font-size:13pt; font-weight:bold;}
label.muted {font-size:9.5pt; color:#805e48;}
button {min-height:30px; padding:0 12px; background:#f6ebdc; color:#61432e;
  border-radius:10px; border:0; box-shadow:none; text-shadow:none;}
button:hover {background:#efdbc3;}
button.primary, button:checked {background:#196957; color:white;}
button.primary:hover,button:checked:hover {background:#125543;}
button.primary label,button:checked label {color:white;}
button:disabled {opacity:.5;}
button.close {background:transparent; padding:0 8px;}
button.close:hover {background:#f6ebdc;}
entry, textview, textview text {background:#fff; color:#412d21; border-color:#ead9c5;}
entry {border-radius:11px; padding:4px 10px;}
textview {padding:10px; font-size:10.5pt;}
textview text selection, entry selection, label selection {background:#196957; color:white;}
scrolledwindow, viewport {background:transparent;}
label.me, label.lulu {border-radius:13px; padding:10px 13px;}
label.me {background:#d9efe6;color:#144c3e;}
label.lulu {background:#f7ead7;}
"""


def label(text, style=""):
    w = Gtk.Label(label=text, xalign=0)
    if style:
        w.get_style_context().add_class(style)
    return w


def button(title, call, style=""):
    b = Gtk.Button(label=title)
    b.connect("clicked", lambda *_: call())
    if style:
        b.get_style_context().add_class(style)
    return b


def box(vertical=False):
    return Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL
        if vertical
        else Gtk.Orientation.HORIZONTAL,
        spacing=9,
    )


def scroll(child):
    w = Gtk.ScrolledWindow()
    w.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    w.add(child)
    return w


class Notebook(Gtk.Window):
    def __init__(self, owner):
        super().__init__(title="噜噜 · 小结与聊天", transient_for=owner.pet)
        self.owner = owner
        self.set_destroy_with_parent(True)
        self.set_decorated(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_resizable(False)
        self.connect("delete-event", self.hide_on_delete)
        self.connect("focus-out-event", self.blur)
        self.connect("key-press-event", self.key)
        self.connect("destroy", self.shutdown)
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.jobs = {}
        self.turns = []
        self.day = None
        self.result = False
        self.draft = ""
        self.scope = None
        self.original = None
        self.css = Gtk.CssProvider()
        self.css.load_from_data(CSS)
        outer = box(True)
        outer.set_border_width(16)
        self.add(outer)
        head = box()
        outer.pack_start(head, False, False, 0)
        avatar = Gdk.pixbuf_get_from_surface(
            owner.avatar, 0, 0, owner.avatar.get_width(), owner.avatar.get_height()
        )
        head.pack_start(
            Gtk.Image.new_from_pixbuf(avatar.scale_simple(34, 37, 2)), False, False, 0
        )
        head.pack_start(label("噜噜总管家", "title"), True, True, 0)
        self.tabs = {}
        for name, title in [("daily", "今日小结"), ("chat", "聊聊天")]:
            tab = Gtk.ToggleButton(label=title)
            tab.connect("clicked", lambda w, n=name: self.switch(n))
            head.pack_start(tab, False, False, 0)
            self.tabs[name] = tab
        close = button("✕", self.hide, "close")
        close.get_accessible().set_name("收起  Esc")
        head.pack_end(close, False, False, 0)
        self.pages = Gtk.Stack()
        outer.pack_start(self.pages, True, True, 0)
        daily = box(True)
        self.pages.add_named(daily, "daily")
        self.title = label("", "muted")
        daily.pack_start(self.title, False, False, 0)
        self.text = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.text.set_pixels_below_lines(3)
        self.buffer = self.text.get_buffer()
        self.review = scroll(self.text)
        daily.pack_start(self.review, True, True, 0)
        self.note = label("", "muted")
        self.note.set_line_wrap(True)
        self.note.set_max_width_chars(32)
        daily.pack_start(self.note, False, False, 0)
        tools = box()
        self.reload = button("刷新", self.load)
        self.copy = button("复制", self.copy_text)
        self.write = button("生成小结", self.summarize, "primary")
        tools.pack_start(self.reload, False, False, 0)
        tools.pack_start(self.copy, False, False, 0)
        tools.pack_end(self.write, False, False, 0)
        daily.pack_end(tools, False, False, 0)
        chat = box(True)
        self.pages.add_named(chat, "chat")
        row = box()
        self.hint = label("Codex 闲聊 · 不附带工作记录", "muted")
        row.pack_start(self.hint, True, True, 0)
        self.clear = button("清空", self.reset)
        row.pack_end(self.clear, False, False, 0)
        chat.pack_start(row, False, False, 0)
        self.messages = box(True)
        self.chatlog = scroll(self.messages)
        self.chatlog.get_vadjustment().connect("changed", self.to_bottom)
        chat.pack_start(self.chatlog, True, True, 0)
        self.entry = Gtk.Entry(placeholder_text="和噜噜说点什么…", max_length=3000)
        self.entry.get_accessible().set_description(
            "回车发送 · 最多附带最近 8 轮闲聊 · 退出后清空"
        )
        self.entry.connect("activate", lambda *_: self.send())
        self.submit = button("发送", self.send, "primary")
        compose = box()
        compose.pack_start(self.entry, True, True, 0)
        compose.pack_end(self.submit, False, False, 0)
        chat.pack_end(compose, False, False, 0)
        self.theme(self)
        self.reset()

    def theme(self, widget):
        widget.get_style_context().add_provider(
            self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        if isinstance(widget, Gtk.Container):
            widget.forall(self.theme)

    def blur(self, *_):
        GLib.timeout_add(90, self.hide_unfocused)
        return False

    def hide_unfocused(self):
        if self.get_visible() and not self.is_active():
            self.hide()
        return False

    def key(self, w, event):
        if event.keyval == Gdk.KEY_Escape:
            self.hide()
            return True
        return False

    def open(self, page):
        a = self.owner.area()
        width, height = min(452, a.width - 20), min(534, a.height - 24)
        self.set_size_request(width, height)
        x, y = self.owner.pet.get_position()
        left = x - width - 8 if x - width - 8 >= a.x else x + self.owner.width + 8
        self.move(
            max(a.x + 6, min(left, a.x + a.width - width - 6)),
            max(
                a.y + 6,
                min(y + self.owner.height - height, a.y + a.height - height - 6),
            ),
        )
        self.get_child().show_all()
        self.switch(page)
        self.show()
        self.present_with_time(Gtk.get_current_event_time())

    def switch(self, page):
        if getattr(self, "switching", False):
            return
        self.switching = True
        for name, tab in self.tabs.items():
            tab.set_active(page == name)
        self.switching = False
        self.pages.set_visible_child_name(page)
        if page == "chat":
            self.entry.grab_focus()
        elif (
            self.day != date.today()
            or self.scope != self.settings()
            or (
                not self.result
                and not {"read", "daily"}.intersection(self.jobs)
                and self.original == self.content()
            )
        ):
            self.load()

    def settings(self):
        return self.owner.cfg["desktop"], self.owner.cfg["private"]

    def run(self, name, fn, done):
        cancel = threading.Event()
        future = self.pool.submit(fn, cancel)
        self.jobs[name] = (future, cancel)

        def finish(f):
            if self.jobs.get(name) != (f, cancel):
                return False
            del self.jobs[name]
            try:
                value = f.result()
                error = ""
            except RuntimeError as exc:
                value, error = None, str(exc)
            except Exception:
                value, error = (
                    None,
                    "暂时无法读取本地记录。"
                    if name == "read"
                    else "暂时无法调用 Codex，请稍后重试。",
                )
            done(value, error)
            return False

        future.add_done_callback(lambda f: GLib.idle_add(finish, f))

    def cancel(self, name):
        job = self.jobs.pop(name, None)
        if job:
            job[1].set()
            job[0].cancel()

    def shutdown(self, *_):
        for key in list(self.jobs):
            self.cancel(key)
        self.pool.shutdown(wait=False, cancel_futures=True)

    def load(self):
        self.cancel("read")
        self.cancel("daily")
        self.day = date.today()
        self.scope = self.settings()
        self.result = False
        self.draft = ""
        self.original = None
        self.buffer.set_text("")
        self.title.set_text("正在读取今天的 Codex 记录…")
        self.note.set_text("只读取本机，尚未发送")
        self.reload.set_label("刷新")
        self.write.set_label("生成小结")
        self.text.set_editable(False)
        self.copy.set_sensitive(False)
        self.write.set_sensitive(False)
        self.reload.set_sensitive(False)
        active = {
            t.sid: t.tid
            for t in self.owner.snap.current
            if t.state in ("work", "stale", "ask", "input")
        }
        scope = self.scope

        def loaded(report, error):
            self.reload.set_sensitive(True)
            if error:
                self.title.set_text(error)
                return
            title, content, ready = report
            self.title.set_text(title)
            self.original = content.strip()
            self.buffer.set_text(content)
            self.review.get_vadjustment().set_value(0)
            self.copy.set_sensitive(ready)
            self.write.set_sensitive(ready)
            self.text.set_editable(ready)
            self.note.set_text(self.notice() if ready else "按本机时间从今天零点统计。")

        self.run("read", lambda _: companion.today(*scope, active), loaded)

    def notice(self):
        return (
            "已隐藏内容，仅有状态。" if self.scope[1] else "可删改上方摘录。"
        ) + "点击生成会把上方文字发给 Codex。"

    def content(self):
        return self.buffer.get_text(*self.buffer.get_bounds(), False).strip()

    def copy_text(self):
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(self.content(), -1)
        self.copy.set_label("已复制")
        GLib.timeout_add(1400, lambda: self.copy.set_label("复制") or False)

    def summarize(self):
        if "daily" in self.jobs:
            self.cancel("daily")
            self.show_draft()
        elif self.result:
            self.show_draft()
        else:
            self.draft = self.content()
            if not self.draft or len(self.draft) > companion.LIMIT:
                self.note.set_text("请保留 1 至 20000 个字的摘录。")
                return
            if self.day != date.today() or self.scope != self.settings():
                self.note.set_text("日期或显示设置已变，请先刷新。")
                return
            self.text.set_editable(False)
            self.reload.set_sensitive(False)
            self.note.set_text("噜噜正在整理，收起窗口也能继续。")
            self.write.set_label("停止")
            prompt = companion.daily_prompt(self.draft)
            self.run(
                "daily",
                lambda cancel: companion.reply(prompt, cancel),
                self.summary_ready,
            )

    def show_draft(self):
        self.result = False
        self.buffer.set_text(self.draft)
        self.text.set_editable(True)
        self.write.set_label("生成小结")
        self.reload.set_sensitive(True)
        self.note.set_text(self.notice())

    def summary_ready(self, value, error):
        if error:
            self.show_draft()
            self.note.set_text(error + " 重试时仍会发送上方摘录。")
            return
        self.result = True
        self.buffer.set_text(value)
        self.review.get_vadjustment().set_value(0)
        self.reload.set_sensitive(True)
        self.write.set_label("返回摘录")
        self.note.set_text("依据所选摘录生成 · 重要结果请回看原会话")

    @staticmethod
    def to_bottom(adj):
        adj.set_value(max(0, adj.get_upper() - adj.get_page_size()))

    def bubble(self, text, mine=False):
        w = label(text, "me" if mine else "lulu")
        w.set_line_wrap(True)
        w.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        w.set_max_width_chars(30)
        w.set_selectable(True)
        w.set_halign(Gtk.Align.END if mine else Gtk.Align.START)
        self.theme(w)
        self.messages.pack_start(w, False, False, 0)
        w.show()
        return w

    def reset(self):
        self.cancel("chat")
        self.turns.clear()
        for child in self.messages.get_children():
            child.destroy()
        self.bubble("我在呢。今天有什么想跟我说的？")
        self.entry.set_text("")
        self.chat_ready()

    def chat_ready(self):
        self.submit.set_label("发送")
        self.entry.set_sensitive(True)
        self.hint.set_text("Codex 闲聊 · 不附带工作记录")
        if self.pages.get_visible_child_name() == "chat":
            self.entry.grab_focus()

    def send(self):
        if "chat" in self.jobs:
            self.cancel("chat")
            self.pending.destroy()
            self.question.destroy()
            self.chat_ready()
            return
        msg = self.entry.get_text().strip()
        if not msg:
            return
        prompt = companion.chat_prompt(self.turns, msg)
        self.question = self.bubble(msg, True)
        self.pending = self.bubble("噜噜正在想…")
        self.entry.set_sensitive(False)
        self.submit.set_label("停止")
        self.hint.set_text("正在回复 · 可以先收起窗口")

        def finished(value, error):
            self.pending.set_text(error or value)
            if not error:
                self.turns.append((msg, value))
                self.entry.set_text("")
            self.chat_ready()

        self.run("chat", lambda cancel: companion.reply(prompt, cancel), finished)
