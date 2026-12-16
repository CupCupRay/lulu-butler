import concurrent.futures as futures
import fcntl
import math
import os
import re
import signal
import subprocess
import sys
import time
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path

import cairo
import gi
from PIL import Image

import terminal
from monitor import LABEL, PACES, Monitor, Snapshot, Watch, preferences, runtime, save
from view import Clip, H, W, panel, pet, pet_height, titleof

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
if os.environ.get("DISPLAY") and "GDK_BACKEND" not in os.environ:
    os.environ["GDK_BACKEND"] = "x11"
from functools import partial

from gi.repository import Gdk, GdkPixbuf, GLib, Gtk
from choices import Choice, Choices
from controls import Gestures, event_at, caption, copy_value
from notebook import Notebook


def bitmap(surface):
    surface.flush()
    w, h = surface.get_width(), surface.get_height()
    a = Image.frombytes(
        "RGBa", (w, h), bytes(surface.get_data()), "raw", "BGRa"
    ).convert("RGBA")
    return GdkPixbuf.Pixbuf.new_from_bytes(
        GLib.Bytes.new(a.tobytes()), GdkPixbuf.Colorspace.RGB, True, 8, w, h, w * 4
    )


def render(w, h, fn, *args):
    a = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    fn(cairo.Context(a), *args)
    return bitmap(a)


def surface_at(w, h, scale, fn, *args):
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, w * scale, h * scale)
    cr = cairo.Context(surface)
    cr.scale(scale, scale)
    fn(cr, *args)
    return surface


@lru_cache(maxsize=1)
def has_bridge():
    try:
        gi.require_foreign("cairo")
    except ImportError:
        return False
    return True


def present(widget, w, h, fn, *args):
    scale = min(3, widget.get_scale_factor()) if has_bridge() else 1
    surface = surface_at(w, h, scale, fn, *args)
    if has_bridge():
        surface.set_device_scale(scale, scale)
        if isinstance(widget, Gtk.DrawingArea):
            widget.frame_surface = surface
            widget.queue_draw()
        else:
            widget.set_from_surface(surface)
    else:
        widget.set_from_pixbuf(bitmap(surface))
    return surface, scale


class Dashboard:
    def __init__(self):
        self.cfg = preferences()
        if "--desktop" in sys.argv:
            self.cfg["desktop"] = True
        self.monitor = Monitor()
        self.watch = Watch()
        self.snap = Snapshot([], [], [], False, False, 0)
        self.page = 0
        self.history_page = False
        self.error = "连接中"
        self.paused = False
        self.gestures = Gestures()
        self.mask_tag = None
        self.zoom_anchor = None
        self.pending_move = None
        self.size_hint_until = 0
        self.last_sync = time.monotonic()
        self.errors = set()
        self.old = None
        self.hover = None
        self.message = ""
        self.expiry = 0
        self.pressed = None
        self.moved = False
        self.popup = False
        self.menu = None
        self.notebook = None
        self.editing = False
        self.dismiss_timer = None
        self.scroll_state = None
        self.reload_at = 0
        self.kind = "idle"
        self.elapsed = 0.0
        self.change = 1.0
        self.last_tick = None
        self.scanpool = futures.ThreadPoolExecutor(max_workers=1)
        self.loadpool = futures.ThreadPoolExecutor(max_workers=1)
        self.pending = None
        self.loads = {}
        self.frames = OrderedDict()
        self.manual = None
        self.preview_end = None
        self.last_frame = None
        self.pet, self.image = self.window("噜噜总管家", False)
        self.board, self.sheet = self.window("噜噜 · 终端会话", True)
        self.pet.connect("destroy", lambda *_: Gtk.main_quit())
        self.board.connect("delete-event", self.hide_panel)
        self.board.connect("leave-notify-event", self.leave)
        self.board.connect("focus-out-event", self.focus_out)
        self.pet.connect("scroll-event", self.scroll)
        self.pet.connect("size-allocate", self.on_pet_allocate)
        self.board.connect("scroll-event", self.scroll)
        self.pet.connect("button-press-event", self.press)
        self.pet.connect("button-release-event", self.release)
        self.pet.connect("motion-notify-event", self.motion)
        self.board.connect("button-press-event", self.select)
        self.board.connect("motion-notify-event", self.over)
        self.avatar = Clip("idle", 96, first_only=True).frames[0]
        self.display = self.pet.get_display()
        self.pointer = Gdk.Cursor.new_from_name(self.display, "pointer")
        self.grabbing = Gdk.Cursor.new_from_name(self.display, "grabbing")
        a = (
            self.display.get_primary_monitor() or self.display.get_monitor(0)
        ).get_workarea()

        self.width = min(
            480, max(72, min(self.cfg["width"], int((a.height - 46) * 0.92)))
        )
        self.size()
        if self.cfg["x"] is not None and self.cfg["y"] is not None:
            self.move(self.cfg["x"], self.cfg["y"])
        else:
            self.pet.move(
                a.x + a.width - self.width - 36, a.y + a.height - self.height - 24
            )
        self.pet.realize()
        self.pet.get_window().set_cursor(self.pointer)
        self.pet.connect("notify::scale-factor", lambda *_: self.refresh_scale())
        initial = self.loadpool.submit(Clip, "idle", self.resolution())
        # Prime GTK's actual styled icon and font caches during initial decoding.
        Choices(
            self.pet, self.pet.get_position(), self.option_entries(), self.choose
        ).destroy()
        self.clip = initial.result()
        self.frames["idle", self.resolution()] = self.clip
        self.anim()
        self.pet.show_all()
        self.poll()
        GLib.timeout_add(1400, self.poll)
        self.pet.add_tick_callback(self.on_frame)
        GLib.timeout_add(100, self.check_jobs)
        self.pet.get_accessible().set_description(
            "单击查看会话 · 拖动移动 · 滚轮缩放 · 右键设置"
        )
        self.pet.connect("delete-event", lambda *_: False)

    def window(self, title, panelwin):
        w = Gtk.Window(title=title)
        w.set_decorated(False)
        w.set_resizable(False)
        w.set_keep_above(True)
        w.set_skip_taskbar_hint(True)
        w.set_skip_pager_hint(True)
        w.set_accept_focus(panelwin)
        w.set_focus_on_map(panelwin)
        w.set_app_paintable(False)
        v = w.get_screen().get_rgba_visual()
        if v:
            w.set_visual(v)
        css = Gtk.CssProvider()
        css.load_from_data(
            b"window { background-color: transparent; border: none; box-shadow: none; }"
        )
        w.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        w.add_events(
            Gdk.EventMask.BUTTON_PRESS_MASK
            | Gdk.EventMask.BUTTON_RELEASE_MASK
            | Gdk.EventMask.POINTER_MOTION_MASK
            | Gdk.EventMask.SCROLL_MASK
            | Gdk.EventMask.SMOOTH_SCROLL_MASK
            | Gdk.EventMask.LEAVE_NOTIFY_MASK
        )
        w.connect("key-press-event", self.key)
        if not panelwin and has_bridge():
            # Draw straight to the current frame without re-requesting GTK layout.
            im = Gtk.DrawingArea()
            im.set_has_window(False)
            im.frame_surface = None
            im.connect("draw", self.paint_image)
        else:
            im = Gtk.Image()
        w.add(im)
        return w, im

    @staticmethod
    def paint_image(widget, cr):
        if widget.frame_surface is not None:
            cr.set_source_surface(widget.frame_surface, 0, 0)
            cr.paint()
        return True

    def on_frame(self, widget, clock):
        # GDK supplies a display-synchronized timestamp in microseconds. A
        # delayed callback should not cause a large leap in the animation.
        stamp = clock.get_frame_time()
        dt = (
            0
            if self.last_tick is None
            else max(0, min((stamp - self.last_tick) / 1e6, 1 / 30))
        )
        self.last_tick = stamp
        self.anim(dt)
        return True

    def refresh_scale(self):
        self.last_frame = self.mask_tag = None
        self.draw_panel()

    def resolution(self):
        pixels = self.width * (
            max(1, self.pet.get_scale_factor()) if has_bridge() else 1
        )
        return min(576, max(144, pixels))

    def size(self):
        self.height = pet_height(self.width)
        # The window and its image must agree even when two sizes share a decoded clip.
        self.image.set_size_request(self.width, self.height)
        self.pet.resize(self.width, self.height)
        self.mask_tag = self.last_frame = None

    def panel_size(self):
        area = self.area()
        # Keep controls readable at small pet sizes, but let the panel shrink too.
        ratio = min(
            1.16, max(0.75, (248 + self.width) / W), area.width / W, area.height / H
        )
        self.pw, self.ph = round(W * ratio), round(H * ratio)
        self.sheet.set_size_request(self.pw, self.ph)
        self.board.resize(self.pw, self.ph)

    def panel_hit(self, event):
        return event_at(event.x * W / self.pw, event.y * H / self.ph)

    def render_panel(self, cr, *args):
        cr.scale(self.pw / W, self.ph / H)
        panel(cr, *args)

    def area(self):
        return self.display.get_monitor_at_window(self.pet.get_window()).get_workarea()

    def move(self, x, y):
        a = self.display.get_monitor_at_point(
            int(x + self.width / 2), int(y + self.height / 2)
        ).get_workarea()
        self.cfg["x"] = int(max(a.x, min(x, a.x + a.width - self.width)))
        self.cfg["y"] = int(max(a.y, min(y, a.y + a.height - self.height)))
        self.pet.move(self.cfg["x"], self.cfg["y"])

    def on_pet_allocate(self, widget, rect):
        # Mutter constrains a move using the old window bounds until GTK has
        # received the new allocation. Reapply the anchor after that allocation.
        if self.pending_move and (rect.width, rect.height) == (self.width, self.height):
            GLib.idle_add(self.finish_resize, self.pending_move)

    def finish_resize(self, target):
        if target is self.pending_move and not self.pressed:
            self.pending_move = None
            self.move(*target)
            if self.popup:
                self.place(self.cfg["x"], self.cfg["y"])
        return False

    def zoom(self, width):
        if self.zoom_anchor is None:
            x, y = self.pet.get_position()
            self.zoom_anchor = (x + self.width // 2, y + self.height)
        cx, bottom = self.zoom_anchor
        self.width = min(
            480, max(72, min(width, int((self.area().height - 44) * 0.92)))
        )
        self.pending_move = (cx - self.width // 2, bottom - pet_height(self.width))
        self.size()
        self.size_hint_until = time.monotonic() + 1.4
        # Scale the current surface immediately; decode only the settled size.
        self.reload_at = time.monotonic() + 0.15
        self.anim()
        self.move(*self.pending_move)
        self.remember()
        if self.popup:
            self.hover = None
            self.panel_size()
            self.draw_panel()
            self.place(self.cfg["x"], self.cfg["y"])

    def place(self, x=None, y=None):
        if x is None:
            x, y = self.pet.get_position()
        a = self.display.get_monitor_at_point(
            x + self.width // 2, y + self.height // 2
        ).get_workarea()
        pw, ph = self.pw, self.ph
        px = x - pw - 8 if x - pw - 8 >= a.x else x + self.width + 8
        py = y + self.height - ph
        if px + pw > a.x + a.width:
            px = x + (self.width - pw) // 2
            py = y - ph - 6 if y - ph >= a.y else y + self.height + 6
        self.board.move(
            max(a.x, min(px, a.x + a.width - pw)),
            max(a.y, min(py, a.y + a.height - ph)),
        )

    def show_panel(self):
        self.panel_size()
        self.popup = True
        self.draw_panel()
        self.place()
        self.board.show_all()
        self.board.present_with_time(Gtk.get_current_event_time())

    def focus_out(self, *_):
        # The board, its menus and the editor hand focus to one another.
        # Wait for the destination window before treating this as a switch.
        if self.dismiss_timer:
            GLib.source_remove(self.dismiss_timer)
        self.dismiss_timer = GLib.timeout_add(75, self.dismiss_inactive)
        return False

    def dismiss_inactive(self):
        self.dismiss_timer = None
        if self.editing or (self.menu and self.menu.is_active()):
            return False
        if self.menu:
            self.close_menu()
        if self.popup and not self.board.is_active():
            self.hide_panel()
        return False

    def close_menu(self, *_):
        menu, self.menu = self.menu, None
        if menu:
            menu.destroy()
        return True

    def open_menu(self, event, entries):
        self.close_menu()
        self.menu = Choices(
            self.board if self.popup else self.pet,
            (int(event.x_root), int(event.y_root)),
            entries,
            self.choose,
            (*self.pet.get_position(), *self.pet.get_size()),
        )
        self.menu.connect("focus-out-event", self.focus_out)
        self.menu.connect("delete-event", self.close_menu)
        self.menu.show_all()
        self.menu.present_with_time(event.time)
        return True

    def choose(self, action):
        self.close_menu()
        if self.popup:
            self.board.present_with_time(Gtk.get_current_event_time())
        if action:
            action()

    def hide_panel(self, *_):
        self.close_menu()
        self.popup = False
        self.hover = None
        if self.board.get_window():
            self.board.get_window().set_cursor(None)
        self.board.hide()
        return True

    def remember(self):
        self.cfg["width"] = self.width
        try:
            save(self.cfg)
        except OSError:
            self.message_for("无法保存偏好")

    @property
    def tasks(self):
        return self.snap.recent if self.history_page else self.snap.current

    def draw_panel(self):
        if not self.popup:
            return
        self.page = max(0, min(self.page, max(0, (len(self.tasks) - 1) // 4)))
        present(
            self.sheet,
            self.pw,
            self.ph,
            self.render_panel,
            self.snap,
            self.history_page,
            self.page,
            time.time(),
            self.avatar,
            self.cfg,
            self.hover,
            self.message,
            self.error,
        )

    def message_for(self, string):
        self.message = string
        self.expiry = time.monotonic() + 3
        self.draw_panel()

    def over(self, w, e):
        k = self.panel_hit(e)
        if (
            (isinstance(k, int) and self.page * 4 + k >= len(self.tasks))
            or (k == "prev" and not self.page)
            or (k == "next" and (self.page + 1) * 4 >= len(self.tasks))
        ):
            k = None
        if k != self.hover:
            self.hover = k
            w.get_window().set_cursor(self.pointer if k is not None else None)
            self.draw_panel()

    def leave(self, *_):
        self.board.get_window().set_cursor(None)
        self.hover = None
        self.draw_panel()

    def copy(self, t):
        kind, cmd = copy_value(t)
        if cmd:
            clip = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            clip.set_text(cmd, -1)
            self.message_for("已复制" + kind + " · " + t.tag)

    def rename(self, t):
        d = Gtk.Dialog(title="会话备注", transient_for=self.board, modal=True)
        d.set_keep_above(True)
        d.set_border_width(12)
        d.add_button("取消", Gtk.ResponseType.CANCEL)
        d.add_button("保存", Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.OK)
        entry = Gtk.Entry()
        entry.set_width_chars(30)
        entry.set_max_length(48)
        entry.set_placeholder_text("留空恢复原名 · 仅在本机显示")
        entry.set_text(self.cfg["aliases"].get(t.sid, ""))
        entry.set_activates_default(True)
        d.get_content_area().add(entry)
        self.editing = True
        d.show_all()
        entry.grab_focus()
        entry.select_region(0, -1)
        if d.run() == Gtk.ResponseType.OK:
            value = entry.get_text().strip()
            if value:
                self.cfg["aliases"][t.sid] = value
            else:
                self.cfg["aliases"].pop(t.sid, None)
            self.remember()
            self.draw_panel()
        d.destroy()
        self.editing = False
        if self.popup:
            self.board.present_with_time(Gtk.get_current_event_time())

    def bind(self, t, tab):
        store = self.cfg["bindings"]
        if tab:
            for sid, v in list(store.items()):
                if v == tab.key:
                    del store[sid]
            store[t.sid] = tab.key
        else:
            store.pop(t.sid, None)
        self.remember()
        self.poll()
        self.message_for("已更新绑定，正在刷新")

    def locate(self, t, stamp):
        if self.error or not self.snap.online:
            return self.message_for("离线时无法定位终端")
        if terminal.jump(t.tab, stamp):
            self.hide_panel()
        else:
            self.message_for("终端已变化，请右键重新绑定")

    def task_menu(self, t, event):
        title = titleof(t, self.cfg)
        items = [Choice(title[:22] + " · " + t.tag, icon="utilities-terminal")]
        if t.tab and t.tab.foreground and self.snap.online:
            items.append(
                Choice(
                    f"定位终端 {t.tab.tty}",
                    lambda: self.locate(t, Gtk.get_current_event_time()),
                    "go-jump",
                    t.method or "",
                )
            )
        elif t.tab:
            items.append(Choice("进程暂停或不在前台"))
        items += [
            Choice("编辑本机备注…", lambda: self.rename(t), "document-edit"),
            Choice("复制" + copy_value(t)[0], lambda: self.copy(t), "edit-copy"),
        ]
        if not self.history_page and t.source == "TUI":
            bound = self.cfg["bindings"].get(t.sid)
            tabs = [
                Choice(
                    "自动匹配",
                    partial(self.bind, t, None),
                    "object-select" if not bound else "",
                )
            ]
            for tab in self.snap.tabs:
                if tab.foreground:
                    name = "" if self.cfg["private"] else " · " + Path(tab.cwd).name
                    tabs.append(
                        Choice(
                            f"pts/{tab.tty}" + name,
                            partial(self.bind, t, tab),
                            "object-select" if bound == tab.key else "",
                            f"PID {tab.pid}",
                        )
                    )
            items.append(Choice("绑定 GNOME 终端", tabs, "utilities-terminal"))
        return self.open_menu(event, items)

    def select(self, w, e):
        if e.type != Gdk.EventType.BUTTON_PRESS or e.button not in (1, 3):
            return False
        self.close_menu()
        k = self.panel_hit(e)
        if isinstance(k, int) and self.page * 4 + k < len(self.tasks):
            t = self.tasks[self.page * 4 + k]
            if (
                e.button == 1
                and not self.history_page
                and t.tab
                and t.tab.foreground
                and self.snap.online
            ):
                self.locate(t, e.time)
                return True
            return self.task_menu(t, e)
        if e.button == 3 or k == "menu":
            return self.options(e)
        if k == "close":
            return self.hide_panel()
        if k in ("current", "recent"):
            self.history_page = k == "recent"
            self.page = 0
            self.message = ""
            self.draw_panel()
        if k in ("prev", "next"):
            self.page += 1 if k == "next" else -1
            self.draw_panel()
        return True

    def press(self, w, e):
        if e.type != Gdk.EventType.BUTTON_PRESS:
            return True
        if e.button == 3:
            if self.menu:
                self.choose(None)
                return True
            if self.pressed:
                return True
            return self.options(e)
        self.close_menu()
        if e.button == 1:
            self.pressed = (e.x_root, e.y_root, *w.get_position())
            self.moved = False
        return True

    def motion(self, w, e):
        if not self.pressed:
            return
        sx, sy, x, y = self.pressed
        dx = e.x_root - sx
        dy = e.y_root - sy
        if not self.moved:
            if not w.drag_check_threshold(
                int(sx), int(sy), int(e.x_root), int(e.y_root)
            ):
                return
            self.moved = True
            w.get_window().set_cursor(self.grabbing)
        self.zoom_anchor = None
        self.pending_move = None
        self.move(x + dx, y + dy)
        if self.popup:
            self.place(self.cfg["x"], self.cfg["y"])

    def release(self, w, e):
        if e.button != 1 or not self.pressed:
            return True
        w.get_window().set_cursor(self.pointer)
        if not self.moved:
            if self.popup:
                self.hide_panel()
            else:
                self.show_panel()
        else:
            self.remember()
        self.pressed = None
        return True

    def key(self, w, e):
        if e.keyval == Gdk.KEY_Escape:
            if self.menu:
                return self.close_menu()
            return self.hide_panel()
        if w == self.board:
            if e.keyval in (Gdk.KEY_Page_Up, Gdk.KEY_Page_Down):
                self.page += 1 if e.keyval == Gdk.KEY_Page_Down else -1
                self.draw_panel()
                return True
            if e.keyval in (Gdk.KEY_Left, Gdk.KEY_Right):
                self.history_page = e.keyval == Gdk.KEY_Right
                self.page = 0
                self.draw_panel()
                return True

    def scroll(self, w, e):
        if self.pressed:
            return True
        if e.direction == Gdk.ScrollDirection.SMOOTH:
            _, dx, dy = e.get_scroll_deltas()
            if not dy or abs(dx) > abs(dy):
                return True
            now = time.monotonic()
            if self.scroll_state:
                last, stamp, total = self.scroll_state
                if last == w and now - stamp < 0.24 and total * dy > 0:
                    dy += total
            # Accumulate small touchpad deltas without racing through pages.
            self.scroll_state = (w, now, dy if abs(dy) < 1 else 0)
            if abs(dy) < 1:
                return True
        elif e.direction in (Gdk.ScrollDirection.UP, Gdk.ScrollDirection.DOWN):
            self.scroll_state = None
            dy = -1 if e.direction == Gdk.ScrollDirection.UP else 1
        else:
            return False
        step = 1 if dy > 0 else -1
        if w == self.board:
            self.page += step
            self.draw_panel()
        else:
            # 144 is the shared endpoint of the fine and coarse size steps.
            fine = self.width < 144 or (step > 0 and self.width == 144)
            self.zoom(self.width - step * (8 if fine else 24))
        return True

    def toggle(self, k):
        if k == "paused":
            self.paused = not self.paused
            return
        self.cfg[k] = not self.cfg[k]
        if k == "desktop":
            self.watch = Watch()
            self.page = 0
            self.poll()
        self.remember()
        self.draw_panel()

    def try_clip(self, k):
        self.manual = k
        self.preview_end = None
        self.paused = False

    def set_quiet(self, n):
        self.cfg["quiet"] = n
        self.remember()
        self.poll()

    def set_pace(self, pace):
        self.cfg["pace"] = pace
        self.remember()

    def conversation(self, page):
        self.hide_panel()
        if not self.notebook:
            self.notebook = Notebook(self)
        self.notebook.open(page)

    def options(self, event):
        return self.open_menu(event, self.option_entries())

    def option_entries(self):
        def quiet(n):
            return f"{n} 分钟" if n else "关闭"

        actions = [
            ("待机", "idle"),
            ("开心敲键盘", "work"),
            ("审批挥手", "ask"),
            ("等你回答", "input"),
            ("庆祝", "done"),
            ("托腮思考", "stale"),
            ("拍桌泄气", "error"),
            ("午睡", "sleep"),
        ]
        sizes = [
            (72, "迷你"),
            (96, "小号（默认）"),
            (120, "中号"),
            (168, "大号"),
            (240, "原版"),
        ]

        def marked(active):
            return "object-select" if active else ""

        items = [
            Choice(
                "收起会话" if self.popup else "查看终端会话",
                self.hide_panel if self.popup else self.show_panel,
                "utilities-terminal",
            ),
            Choice(
                "桌宠大小",
                [
                    Choice(
                        desc,
                        partial(self.zoom, n),
                        marked(self.width == n),
                        f"{n}×{pet_height(n)}",
                    )
                    for n, desc in sizes
                ],
                "zoom-fit-best",
                f"{self.width}×{self.height}",
                True,
            ),
            Choice(
                "预览动作",
                [
                    Choice(label, partial(self.try_clip, k), marked(k == self.kind))
                    for label, k in actions
                ],
                "face-smile",
            ),
            Choice(
                "动作频率",
                [
                    Choice(name, partial(self.set_pace, key), marked(self.cfg["pace"] == key))
                    for key, name in PACES.items()
                ],
                "preferences-desktop",
                PACES[self.cfg["pace"]],
            ),
            Choice(
                "继续动画" if self.paused else "暂停动画",
                partial(self.toggle, "paused"),
                "media-playback-start" if self.paused else "media-playback-pause",
            ),
            Choice(
                "今日小结",
                partial(self.conversation, "daily"),
                "document-edit",
                section=True,
            ),
            Choice(
                "和噜噜聊聊", partial(self.conversation, "chat"), "chat-message-new"
            ),
            Choice(
                "同时显示 Codex 桌面会话",
                partial(self.toggle, "desktop"),
                "view-grid",
                "开启" if self.cfg["desktop"] else "关闭",
                True,
            ),
            Choice(
                "隐藏会话名称",
                partial(self.toggle, "private"),
                "view-conceal",
                "开启" if self.cfg["private"] else "关闭",
            ),
            Choice(
                "系统通知",
                partial(self.toggle, "notify"),
                "preferences-system-notifications",
                "开启" if self.cfg["notify"] else "关闭",
            ),
            Choice(
                "无更新提醒",
                [
                    Choice(
                        quiet(n),
                        partial(self.set_quiet, n),
                        marked(n == self.cfg["quiet"]),
                    )
                    for n in (5, 10, 30, 0)
                ],
                "appointment-soon",
                quiet(self.cfg["quiet"]),
            ),
            Choice("退出噜噜", self.pet.destroy, "application-exit", section=True),
        ]
        return items

    def poll(self):
        if self.pending is None:
            args = (self.cfg["desktop"], self.cfg["quiet"], self.cfg["bindings"].copy())
            self.pending = (args, self.scanpool.submit(self.monitor.scan, *args))
        return True

    def check_jobs(self):
        if self.pending and self.pending[1].done():
            args, f = self.pending
            self.pending = None
            if args != (self.cfg["desktop"], self.cfg["quiet"], self.cfg["bindings"]):
                return self.poll()
            try:
                snap = f.result()
            except Exception:
                self.error = "连接中断"
            else:
                if self.snap.online != snap.online:
                    self.watch = Watch()
                self.error = ""
                self.snap = snap
                self.last_sync = time.monotonic()
                events = self.watch.update(snap.activity(), snap.now)
                if self.cfg["notify"] and events:
                    msg = "\n".join(
                        t.provider
                        + " · "
                        + ("" if self.cfg["private"] else t.project[:26] + " · ")
                        + t.tag
                        + " · "
                        + LABEL[t.state]
                        for t in events[:4]
                    )
                    try:
                        p = subprocess.Popen(
                            [
                                "/usr/bin/notify-send",
                                "--app-name=噜噜总管家",
                                "--expire-time=5500",
                                "--",
                                "噜噜总管家",
                                GLib.markup_escape_text(msg),
                            ],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                        GLib.child_watch_add(
                            GLib.PRIORITY_DEFAULT,
                            p.pid,
                            lambda pid, status, p=p: setattr(
                                p, "returncode", os.waitstatus_to_exitcode(status)
                            ),
                        )
                    except OSError:
                        pass
            self.draw_panel()
        if time.monotonic() - self.last_sync > 12 and not self.error:
            self.error = "连接超时"
            self.draw_panel()
        if self.message and time.monotonic() >= self.expiry:
            self.message = ""
            self.draw_panel()
        for k, f in list(self.loads.items()):
            if f.done():
                del self.loads[k]
                try:
                    self.frames[k] = f.result()
                except Exception:
                    self.errors.add(k)
                    self.message_for("动作读取失败")
                    continue
                while (
                    len(self.frames) > 1
                    and sum(
                        len(c.frames)
                        * c.frames[0].get_stride()
                        * c.frames[0].get_height()
                        for c in self.frames.values()
                    )
                    > 82 * 1024 * 1024
                ):
                    self.frames.popitem(last=False)
        return True

    def input_area(self, surface, scale, tag):
        if self.mask_tag == tag or not has_bridge() or self.pressed:
            return
        self.mask_tag = tag
        cache = self.clip.hit_regions
        if tag in cache:
            self.pet.input_shape_combine_region(cache[tag])
            return
        # Convert alpha to a compact, logical-coordinate hit region. No grab on transparent corners.
        surface.flush()
        raw = surface.get_data()
        alpha = bytes(raw)[3::4]
        stride = surface.get_stride() // 4
        region = cairo.Region()
        for y in range(0, self.height, 2):
            at = y * scale * stride
            line = alpha[at : at + stride : scale]
            for m in re.finditer(b"[\x18-\xff]+", line):
                region.union(cairo.RectangleInt(m.start(), y, m.end() - m.start(), 2))
        if tag[2] == 1:
            if len(cache) > 145:
                cache.clear()
            cache[tag] = region
        self.pet.input_shape_combine_region(region)

    def anim(self, dt=0):
        now = time.monotonic()
        if not self.paused:
            self.elapsed += dt
        self.change = min(1.0, self.change + dt / 0.24)
        focus = self.watch.focus(self.snap.current, time.time())
        label, k = caption(self.snap.current, focus)
        if self.error:
            label, k = ("正在连接" if self.error == "连接中" else "连接中断"), "unknown"
        elif not self.snap.online and not self.snap.sources and not focus:
            label, k = "仅本地记录", "unknown"
        elif not focus and self.watch.rest and time.time() - self.watch.rest >= 180:
            label, k = "休息中", "sleep"
        if (
            self.manual
            and (self.preview_end is None or self.elapsed < self.preview_end)
            and (not focus or focus.state not in ("ask", "input"))
        ):
            k = self.manual
            label = "预览 · " + LABEL[k]
        elif self.manual:
            self.manual = None
        state = self.gestures.choose(
            k, "off" if self.manual else self.cfg["pace"], self.kind,
            self.elapsed, self.clip.ms / 1000, self.paused,
        )
        req = (state, self.resolution())
        if req in self.errors:
            self.manual = None
            state = "idle"
            req = (state, self.resolution())
        if (
            req not in self.frames
            and not self.loads
            and req not in self.errors
            and (now >= self.reload_at or state != self.kind)
        ):
            self.loads[req] = self.loadpool.submit(Clip, *req)
        if req in self.frames:
            self.frames.move_to_end(req)
            # Start the preview clock only after decoding. Re-selecting the
            # same action restarts it, including its one-shot introduction.
            start_preview = self.manual and self.preview_end is None
            if start_preview:
                clip = self.frames[req]
                self.preview_end = max(4.0, (clip.loop_start + clip.period) / 60)
            if self.kind != state or start_preview:
                self.old = (self.clip, self.kind, self.elapsed)
                self.kind = state
                self.change = 0.0
                self.elapsed = 0.0
            self.clip = self.frames[req]
        step = self.change
        outgoing = None
        if step >= 1:
            self.old = None
        elif self.old:
            previous, kind, elapsed = self.old
            outgoing = (previous.frame(elapsed + self.elapsed), kind)
        if self.paused:
            label = "动画暂停"
        if now < self.size_hint_until and k not in ("ask", "input"):
            label = f"{self.width}×{self.height}"
        fr = self.clip.frame(self.elapsed)
        phase = self.elapsed * 2 if self.kind == "sleep" else 0
        tag = (fr, label, k, step, self.width, phase)
        if tag != self.last_frame:
            surface, scale = present(
                self.image,
                self.width,
                self.height,
                pet,
                self.width,
                fr,
                label,
                k,
                self.kind,
                outgoing,
                step * step * (3 - 2 * step),
                phase,
            )
            self.last_frame = tag
            self.input_area(surface, scale, (fr, self.width, step, k))
        return True


def owner():
    lock = open(runtime() / "gui.lock", "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        return None
    return lock


def main():
    if "--status" in sys.argv or "--check" in sys.argv:
        cfg = preferences()
        m = Monitor()
        try:
            s = m.scan(
                "--desktop" in sys.argv or cfg["desktop"], cfg["quiet"], cfg["bindings"]
            )
        finally:
            m.close()
        print(
            "Codex 实时" if s.online else "本地记录",
            *s.sources,
            len(s.current),
            "个当前会话，最近 24 小时",
            len(s.recent),
            "个",
        )
        for t in s.current:
            print(
                t.provider,
                t.tag,
                t.project,
                LABEL[t.state],
                f"pts/{t.tab.tty} · {t.method}"
                + (" · 暂停" if not t.tab.foreground else "")
                if t.tab
                else "未绑定",
            )
        if "--check" in sys.argv:
            total = 0
            for k in (
                "idle",
                "work",
                "ask",
                "done",
                "error",
                "stale",
                "input",
                "sleep",
            ):
                clip = Clip(k, 240)
                for f in clip.frames:
                    assert render(240, 276, pet, 240, f, LABEL[k], k, k).get_has_alpha()
                total += len(clip.frames)
            for recent in (True, False):
                for i in range(
                    max(1, math.ceil(len(s.recent if recent else s.current) / 4))
                ):
                    assert (
                        render(
                            W,
                            H,
                            panel,
                            s,
                            recent,
                            i,
                            time.time(),
                            Clip("idle", 60).frames[0],
                            cfg,
                        ).get_width()
                        == W
                    )
            print("离屏渲染通过", total, "帧，透明点击区域支持", has_bridge())
        return
    if "--start" in sys.argv:
        # Confirm actual window startup before returning control to the terminal.
        import select

        r, w = os.pipe()
        try:
            args = [sys.executable, os.path.realpath(sys.argv[0]), "--ready-fd", str(w)]
            if "--desktop" in sys.argv:
                args.append("--desktop")
            proc = subprocess.Popen(
                args,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                pass_fds=(w,),
            )
        finally:
            os.close(w)
        data = os.read(r, 64) if select.select([r], [], [], 12)[0] else b""
        os.close(r)
        if data == b"ready":
            print("噜噜总管家已启动，可关闭此终端。")
            return
        if data == b"locked":
            print("噜噜总管家已经在运行。")
            return
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        sys.exit("无法打开桌宠。请在本机图形桌面运行，去掉 --start 可查看具体原因。")

    def ready(event):
        if "--ready-fd" in sys.argv:
            fd = int(sys.argv[sys.argv.index("--ready-fd") + 1])
            os.write(fd, event)
            os.close(fd)
        return False

    if not Gtk.init_check()[0]:
        if (
            os.environ.get("WAYLAND_DISPLAY")
            and os.environ.get("GDK_BACKEND") == "x11"
            and not os.environ.get("LULU_NATIVE_RETRY")
        ):
            os.environ["GDK_BACKEND"] = "wayland"
            os.environ["LULU_NATIVE_RETRY"] = "1"
            os.execv(sys.executable, [sys.executable, *sys.argv])
        sys.exit("未连接图形桌面。请在本机桌面终端运行，或加 --status 查看会话。")
    lock = owner()
    if lock is None:
        ready(b"locked")
        sys.exit("噜噜总管家已经在运行。")
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    ui = Dashboard()
    GLib.idle_add(ready, b"ready")
    if "--smoke" in sys.argv:

        def check():
            ui.show_panel()
            ui.try_clip("work")
            GLib.timeout_add(2500, lambda: ui.pet.destroy() or False)
            return False

        GLib.timeout_add(500, check)
    Gtk.main()
    for pool in (ui.scanpool, ui.loadpool):
        pool.shutdown(wait=True, cancel_futures=True)
    ui.monitor.close()


if __name__ == "__main__":
    main()
