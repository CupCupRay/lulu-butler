"""Keyboard-accessible action list without grabbing the desktop pointer."""

from dataclasses import dataclass
from gi.repository import Gdk, Gtk, Pango


@dataclass
class Choice:
    label: str
    action: object = None
    icon: str = ""
    value: str = ""
    section: bool = False


STYLE = b"""
window {background: transparent;}
frame {background: #fffcf6; border-radius: 15px; border: 1px solid #dbc8af; padding: 6px;}
frame > border {border: none;}
list, viewport, scrolledwindow {background: transparent; border: none;}
row {color: #412d21; background: transparent; border-radius: 9px; padding: 0 10px;
     min-height: 34px; font-size: 10.5pt; outline: none;}
row:hover, window.keynav row:focus {background: #f7eada;}
row:active {background: #efd7bb;}
row:disabled {color: #82685b; font-weight: bold;}
row image, label.detail {color: #896049;}
label.detail {font-size: 9.5pt;}
row.checked, row.checked image {color: #15705b; font-weight: bold;}
row.exit, row.exit image {color: #a54433;}
separator {background: #eedfce; min-height: 1px; margin: 4px 9px;}
"""


# GTK coordinates are logical pixels, including on HiDPI displays.
MENU_GAP = 10


def menu_axis(point, size, start, span):
    # Flip each axis independently. Slide only if neither side can fit.
    end = start + span
    if point + MENU_GAP + size <= end:
        return point + MENU_GAP
    if point - MENU_GAP - size >= start:
        return point - MENU_GAP - size
    return max(start, end - size)


def clear_pet(left, top, width, height, area, pet):
    # Reserve the entire window, including the status bar and animated poses.
    px, py, pw, ph = pet
    right = px + pw + MENU_GAP
    left_limit = px - MENU_GAP - width
    below = py + ph + MENU_GAP
    above = py - MENU_GAP - height
    if left >= right or left <= left_limit or top >= below or top <= above:
        return left, top
    if right + width <= area.x + area.width:
        return right, top
    if left_limit >= area.x:
        return left_limit, top
    if below + height <= area.y + area.height:
        return left, below
    return left, max(area.y, above)


class Choices(Gtk.Window):
    def __init__(self, parent, origin, entries, choose, pet_bounds=None):
        super().__init__(title="噜噜 · 操作", transient_for=parent)
        self.set_type_hint(Gdk.WindowTypeHint.POPUP_MENU)
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_keep_above(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_destroy_with_parent(True)
        visual = self.get_screen().get_rgba_visual()
        if visual:
            self.set_visual(visual)
        self.origin = origin
        self.pet_bounds = pet_bounds
        self.area = self.get_display().get_monitor_at_point(*self.origin).get_workarea()
        self.anchor = None
        self.entries = entries
        self.choose = choose
        self.parent_index = None
        self.style = Gtk.CssProvider()
        self.style.load_from_data(STYLE)
        frame = Gtk.Frame()
        self.add(frame)
        self.scroll = Gtk.ScrolledWindow()
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroll.set_size_request(min(244, self.area.width - 24), -1)
        self.scroll.set_max_content_height(max(60, self.area.height - 48))
        self.scroll.set_propagate_natural_height(True)
        frame.add(self.scroll)
        self.rows = Gtk.ListBox()
        self.rows.set_selection_mode(Gtk.SelectionMode.NONE)
        self.rows.set_header_func(self.section)
        self.rows.connect("row-activated", self.activate_row)
        self.scroll.add(self.rows)
        self.connect("key-press-event", self.key)
        self.add_events(Gdk.EventMask.POINTER_MOTION_MASK)
        self.connect(
            "motion-notify-event",
            lambda *_: self.get_style_context().remove_class("keynav"),
        )
        self.page(entries)

    @staticmethod
    def section(row, previous):
        if previous and row.entry.section:
            row.set_header(Gtk.Separator())

    def theme(self, widget):
        widget.get_style_context().add_provider(
            self.style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        if isinstance(widget, Gtk.Container):
            widget.forall(self.theme)

    def page(self, entries, focus=None):
        for child in self.rows.get_children():
            child.destroy()
        for entry in entries:
            row = Gtk.ListBoxRow()
            row.entry = entry
            row.set_sensitive(entry.action is not None)
            line = Gtk.Box(spacing=10)
            row.add(line)
            emblem = Gtk.Image()
            emblem.set_size_request(16, 16)
            if entry.icon:
                emblem.set_from_icon_name(entry.icon + "-symbolic", Gtk.IconSize.MENU)
            line.pack_start(emblem, False, False, 0)
            label = Gtk.Label(label=entry.label, xalign=0)
            label.set_max_width_chars(22)
            label.set_ellipsize(Pango.EllipsizeMode.END)
            line.pack_start(label, True, True, 0)
            if entry.value:
                detail = Gtk.Label(label=entry.value)
                detail.get_style_context().add_class("detail")
                line.pack_start(detail, False, False, 0)
            if isinstance(entry.action, list):
                line.pack_end(
                    Gtk.Image.new_from_icon_name("go-next-symbolic", Gtk.IconSize.MENU),
                    False,
                    False,
                    0,
                )
            if entry.icon == "object-select":
                row.get_style_context().add_class("checked")
            elif entry.icon == "application-exit":
                row.get_style_context().add_class("exit")
            self.rows.add(row)
        self.get_child().show_all()
        self.theme(self)
        self.scroll.get_vadjustment().set_value(0)
        if focus is not None:
            self.rows.get_row_at_index(focus).grab_focus()
        self.position()

    def position(self):
        a = self.area
        x, y = self.origin
        req = self.get_preferred_size()[1]
        w, h = req.width, req.height
        # On narrow displays allow the list to scroll above or below Lulu.
        if self.pet_bounds:
            px, py, pw, ph = self.pet_bounds
            side_space = max(px - a.x, a.x + a.width - px - pw) - MENU_GAP
            vertical_space = max(py - a.y, a.y + a.height - py - ph) - MENU_GAP
            if side_space < w and 74 <= vertical_space < h:
                frame_h = h - self.scroll.get_preferred_size()[1].height
                self.scroll.set_max_content_height(max(60, vertical_space - frame_h))
                h = self.get_preferred_size()[1].height
        if self.anchor is None:
            left = menu_axis(x, w, a.x, a.width)
            top = menu_axis(y, h, a.y, a.height)
        else:
            # Keep the first row stationary when switching to a shorter page.
            left, top = self.anchor
            left = max(a.x, min(left, a.x + a.width - w))
            top = max(a.y, min(top, a.y + a.height - h))
        if self.pet_bounds:
            left, top = clear_pet(left, top, w, h, a, self.pet_bounds)
        if self.anchor is None:
            self.anchor = left, top
        self.move(left, top)

    def back(self):
        idx, self.parent_index = self.parent_index, None
        self.page(self.entries, idx)

    def activate_row(self, rows, row):
        entry = row.entry
        if isinstance(entry.action, list):
            self.parent_index = row.get_index()
            self.page([Choice(entry.label, self.back, "go-previous"), *entry.action], 1)
        elif entry.action == self.back:
            self.back()
        elif entry.action:
            self.choose(entry.action)

    def key(self, window, event):
        self.get_style_context().add_class("keynav")
        if event.keyval == Gdk.KEY_Escape:
            self.choose(None)
            return True
        if (
            event.keyval in (Gdk.KEY_Left, Gdk.KEY_BackSpace)
            and self.parent_index is not None
        ):
            self.back()
            return True
        if event.keyval in (
            Gdk.KEY_Right,
            Gdk.KEY_Return,
            Gdk.KEY_KP_Enter,
            Gdk.KEY_space,
        ):
            row = self.get_focus()
            if isinstance(row, Gtk.ListBoxRow):
                if event.keyval != Gdk.KEY_Right or isinstance(row.entry.action, list):
                    self.activate_row(self.rows, row)
                return True
        return False
