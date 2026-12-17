import io
import os
import math
import sys
import zipfile
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import cairo
from PIL import Image, ImageDraw, ImageFont

from monitor import LABEL

W, H = 428, 470
TEXT = "#382923"
MUTE = "#816e60"
TINT = "#eee5da"
PALETTE = {
    "sleep": ("#635b85", "#ece9fe"),
    "drink": ("#226589", "#e0f3fc"),
    "input": ("#6c4994", "#eee4fa"),
    "work": ("#13705b", "#daf3e8"),
    "ask": ("#a34812", "#ffe3bf"),
    "stale": ("#966011", "#fff0c7"),
    "error": ("#b73d36", "#ffe3e1"),
    "stop": ("#885434", "#f6e7d8"),
    "done": ("#506390", "#e8eefb"),
    "unknown": ("#956352", "#f4e6db"),
    "idle": ("#796255", "#ffefe0"),
}


def duration(n):
    n = max(int(n), 0)
    if n < 60:
        return f"{n} 秒"
    if n < 3600:
        return f"{n // 60} 分 {n % 60:02} 秒"
    return f"{n // 3600} 时 {n // 60 % 60:02} 分"


def color(cr, h, a=1):
    cr.set_source_rgba(*(int(h[i : i + 2], 16) / 255 for i in (1, 3, 5)), a)


def box(cr, x, y, w, h, r, c, a=1):
    cr.new_sub_path()
    for i, (cx, cy) in enumerate(
        ((x + w - r, y + r), (x + w - r, y + h - r), (x + r, y + h - r), (x + r, y + r))
    ):
        cr.arc(cx, cy, r, (i - 1) * math.pi / 2, i * math.pi / 2)
    cr.close_path()
    color(cr, c, a)
    cr.fill()


def dot(cr, x, y, r, c):
    cr.arc(x, y, r, 0, math.tau)
    color(cr, c)
    cr.fill()


@lru_cache(maxsize=32)
def fontfile(size, bold):
    if os.name == "nt":
        fonts = Path(os.getenv("WINDIR", "C:/Windows")) / "Fonts"
        for face in (
            "msyhbd.ttc" if bold else "msyh.ttc",
            "msyh.ttc",
            "simhei.ttf",
            "simsun.ttc",
        ):
            try:
                return ImageFont.truetype(str(fonts / face), size)
            except OSError:
                pass
        return ImageFont.truetype(str(Path(__file__).with_name("NotoSansSC.otf")), size)

    return ImageFont.truetype(
        "/usr/share/fonts/opentype/noto/NotoSansCJK-"
        + ("Bold" if bold else "Regular")
        + ".ttc",
        size,
        index=2,
    )


@lru_cache(maxsize=192)
def glyphs(s, size, col, bold, width):
    f = fontfile(size, bold)
    if width and f.getlength(s) > width:
        while s and f.getlength(s + "…") > width:
            s = s[:-1]
        s += "…"
    w = math.ceil(f.getlength(s)) + 4
    a = Image.new("RGBA", (w, size * 2))
    ImageDraw.Draw(a).text((2, size), s, font=f, anchor="lm", fill=col)
    buf = bytearray(a.convert("RGBa").tobytes("raw", "BGRa"))
    return cairo.ImageSurface.create_for_data(buf, cairo.FORMAT_ARGB32, w, size * 2)


def text(cr, s, x, y, size, col=TEXT, bold=False, align=0, width=0):
    scale = max(1, round(cr.get_matrix().xx))
    src = glyphs(str(s)[:96].replace("\n", " "), size * scale, col, bold, width * scale)
    w = src.get_width() / scale
    cr.save()
    cr.translate(round(x - align * w), round(y - size))
    cr.scale(1 / scale, 1 / scale)
    cr.set_source_surface(src, 0, 0)
    cr.paint()
    cr.restore()
    return w


def icon(cr, x, y, kind, enabled=True):
    cr.save()
    cr.translate(x, y)
    color(cr, MUTE, 1 if enabled else 0.32)
    cr.set_line_width(1.8)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    if kind == "close":
        cr.move_to(-5, -5)
        cr.line_to(5, 5)
        cr.move_to(5, -5)
        cr.line_to(-5, 5)
    elif kind in ("next", "prev"):
        if kind == "prev":
            cr.scale(-1, 1)
        cr.move_to(-2, -4)
        cr.line_to(2, 0)
        cr.line_to(-2, 4)
    elif kind == "menu":
        for k in [-5, 0, 5]:
            dot(cr, k, 0, 1.4, MUTE)
    cr.stroke()
    cr.restore()


def media(name):
    exe = Path(sys.argv[0])
    filename = name + ".webp"
    if exe.suffix == ".pyz" or exe.is_file() and zipfile.is_zipfile(exe):
        with zipfile.ZipFile(exe) as z:
            return z.read("media/" + filename)
    return (Path(__file__).parent / "media" / filename).read_bytes()


class Clip:
    def __init__(self, key, width, first_only=False):
        self.frames = []
        self.hit_regions = {}
        asset = f"{key}-{288 if width <= 288 else 576}"
        with Image.open(io.BytesIO(media(asset))) as im:
            for i in range(1 if first_only else im.n_frames):
                im.seek(i)
                im.load()
                # Resample once, at physical desktop resolution; avoid duplicate full-size frames.
                # Pillow 10 needs an explicit alpha channel before premultiplication.
                rgba = im if im.mode == "RGBA" else im.convert("RGBA")
                buf = bytearray(rgba.convert("RGBa").tobytes("raw", "BGRa"))
                src = cairo.ImageSurface.create_for_data(
                    buf, cairo.FORMAT_ARGB32, im.width, im.height
                )
                if width == im.width:
                    self.frames.append(src)
                else:
                    dst = cairo.ImageSurface(
                        cairo.FORMAT_ARGB32, width, round(width * im.height / im.width)
                    )
                    cr = cairo.Context(dst)
                    cr.scale(width / im.width, width / im.width)
                    cr.set_source_surface(src, 0, 0)
                    cr.get_source().set_filter(cairo.FILTER_GOOD)
                    cr.paint()
                    self.frames.append(dst)
        # Never play the sip backwards. Hold the final frame until the next pose.
        last = len(self.frames) - 1
        tail = {"done": 30, "error": 33, "drink": 0}.get(key, last)
        self.loop_start = max(0, last - tail)
        # The typing shot includes its own last-to-first transition.
        self.forward = key == "work"
        self.period = (
            len(self.frames) if self.forward else max(1, 2 * (last - self.loop_start))
        )
        self.ms = round(1000 * (self.loop_start + self.period) / 60)

    def frame(self, elapsed):
        tick = max(0, round(elapsed * 60))
        if tick < self.loop_start:
            return self.frames[tick]
        n = (tick - self.loop_start) % self.period
        if self.forward:
            return self.frames[n]
        return self.frames[self.loop_start + min(n, self.period - n)]


def paint(cr, surface, x, y, w, alpha=1):
    cr.save()
    cr.translate(x, y)
    f = w / surface.get_width()
    cr.scale(f, f)
    cr.set_source_surface(surface, 0, 0)
    cr.get_source().set_filter(cairo.FILTER_BILINEAR)
    cr.paint_with_alpha(alpha)
    cr.restore()


def roundclip(cr, x, y, w, h, r):
    cr.new_sub_path()
    for i, (cx, cy) in enumerate(
        ((x + w - r, y + r), (x + w - r, y + h - r), (x + r, y + h - r), (x + r, y + r))
    ):
        cr.arc(cx, cy, r, (i - 1) * math.pi / 2, i * math.pi / 2)
    cr.close_path()
    cr.clip()


def figure(cr, w, frame, key, dy=0):
    cr.save()
    cr.rectangle(0, 0, w, w * 0.989)
    cr.clip()
    cr.translate(0, dy)
    if key == "sleep":
        paint(cr, frame, 0, 0.334 * w, w)
    elif key == "done":
        paint(cr, frame, 0.042 * w, 0.020 * w, 0.916 * w)
    elif key == "ask":
        cr.translate(0.51 * w, 0.616 * w)
        cr.rotate(0.207)
        paint(cr, frame, -0.5 * w, -0.54 * w, w)
    elif key == "input":
        paint(cr, frame, 0, -0.050 * w, w)
    else:
        paint(cr, frame, 0, (-0.055 if key == "work" else -0.025) * w, w)
    cr.restore()


def pet_height(width):
    return round(width * 13 / 12) if width <= 144 else round(width * 0.967) + 44


def pet(cr, width, frame, caption, kind, key, old=None, mix=1, phase=0):
    if width <= 144:
        h = pet_height(width)
        y = h - 20
        inner = (y + 1) / 0.967
        cr.save()
        cr.translate((width - inner) / 2, 0)
        pose(cr, inner, frame, kind, key, old, mix, phase)
        cr.restore()
        box(cr, 2, y + 1, width - 4, 19, 9, "#b57540")
        box(cr, 2, y, width - 4, 18, 9, "#ffdfac")
        box(cr, 5, y + 1, width - 10, 16, 8, "#fff9eb")
        fg = PALETTE[kind][0]
        if width < 96:
            caption = caption.replace(" 个", " ").replace("预览 · ", "")
        if len(caption) > 7 or (width < 96 and " · " in caption):
            caption = LABEL[kind]
        dot(cr, 12, y + 9, 2.6, fg)
        size = 9 if width < 88 and len(caption) >= 6 else 10
        text(cr, caption, width / 2 + 4, y + 8.5, size, fg, True, 0.5, width - 26)
        return
    pose(cr, width, frame, kind, key, old, mix, phase)
    desk(cr, width, caption, kind)


def pose(cr, width, frame, kind, key, old=None, mix=1, phase=0):
    w = width
    if old and mix < 1:
        cr.push_group()
        figure(cr, w, *old, dy=w * 0.018 * mix)
        src = cr.pop_group()
        cr.push_group()
        figure(cr, w, frame, key, w * 0.018 * (1 - mix))
        dst = cr.pop_group()
        cr.push_group()
        cr.set_source(src)
        cr.paint_with_alpha(1 - mix)
        cr.set_operator(cairo.OPERATOR_ADD)
        cr.set_source(dst)
        cr.paint_with_alpha(mix)
        blend = cr.pop_group()
        cr.set_source(blend)
        cr.paint()
    else:
        figure(cr, w, frame, key)
    if key == "sleep":
        for i in range(3):
            cr.save()
            cr.translate(
                (0.65 + 0.103 * i) * w,
                (0.29 - 0.087 * i + 0.018 * math.sin(phase + i)) * w,
            )
            size = max(4, w * (0.054 + 0.013 * i))
            cr.scale(size, size)
            cr.set_line_join(cairo.LINE_JOIN_ROUND)
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.move_to(-0.37, -0.42)
            cr.line_to(0.37, -0.42)
            cr.line_to(-0.37, 0.42)
            cr.line_to(0.37, 0.42)
            cr.set_line_width(0.41)
            color(cr, "#635b85", mix)
            cr.stroke_preserve()
            cr.set_line_width(0.22)
            color(cr, "#fff5df", mix)
            cr.stroke()
            cr.restore()
    if kind in ("input", "stale"):
        dot(cr, 0.81 * w, 0.219 * w, 0.068 * w, "#fffcf2")
        text(
            cr,
            "?" if kind == "input" else "…",
            0.81 * w,
            0.212 * w,
            max(13, int(w * 0.087)),
            PALETTE[kind][0],
            True,
            0.5,
        )


def desk(cr, w, caption, kind):
    # One stable front edge for all poses. The status display is inset in the desk.
    y = 0.967 * w
    h = 36
    box(cr, 0.037 * w, y + 5, 0.926 * w, h + 2, 16, "#492718", 0.22)
    box(cr, 0.024 * w, y + 2, 0.952 * w, h + 1, 16, "#b57341")
    box(cr, 0.024 * w, y, 0.952 * w, h, 16, "#f1bd7a")
    box(cr, 0.03 * w, y + 1, 0.94 * w, h - 5, 14, "#ffdfac")
    bw = min(0.92 * w, max(min(122, 0.78 * w), 40 + 13 * len(caption)))
    box(cr, (w - bw) / 2, y + 3, bw, 29, 14, "#dcac74")
    box(cr, (w - bw) / 2, y + 4, bw, 28, 14, "#fffbf0")
    fg = PALETTE[kind][0]
    dot(cr, (w - bw) / 2 + 14, y + 18, 4, fg)
    text(cr, caption, w / 2 + 7, y + 17, 12, fg, True, 0.5, bw - 33)
    if w - bw > 60:
        for x in ((w - bw) / 4, w - (w - bw) / 4):
            dot(cr, x, y + 17, 3, "#ddaa71")
            dot(cr, x, y + 18, 2, "#fff0cc")


def titleof(t, settings):
    return (
        settings["aliases"].get(t.sid)
        or ("" if settings["private"] else t.title)
        or t.project
    )


def panel(
    cr,
    snap,
    history_page,
    page,
    now,
    avatar,
    settings,
    hover=None,
    message="",
    error="",
):
    cur = snap.current
    tasks = snap.recent if history_page else cur
    for i in range(5, 0, -1):
        box(cr, 6 - i, 7 - i, W - 12 + i * 2, H - 14 + i * 2, 23 + i, "#533625", 0.047)
    box(cr, 5, 4, W - 10, H - 12, 22, "#fffcf6")
    dot(cr, 47, 42, 24, "#ffebc9")
    cr.save()
    roundclip(cr, 23, 18, 48, 48, 24)
    paint(cr, avatar, 22, 15, 50)
    cr.restore()
    text(cr, "噜噜总管家", 81, 31, 18, TEXT, True)
    online = snap.online and not error
    dot(cr, 87, 55, 3.4, "#288c69" if online else "#bf7133")
    status = "Codex 实时" if online else "仅本地记录"
    if snap.sources:
        status = " · ".join(
            (
                ["Codex"]
                if online or any(t.provider == "Codex" for t in cur + snap.recent)
                else []
            )
            + list(snap.sources)
        )
    if error:
        status = "正在连接" if error == "连接中" else "连接中断"
    if snap.now:
        status += "  ·  " + datetime.fromtimestamp(snap.now).strftime("%H:%M:%S")
    text(cr, status, 95, 54, 11, MUTE)
    for i, k in ((359, "menu"), (394, "close")):
        if hover == k:
            box(cr, i - 14, 28, 28, 28, 10, TINT)
        icon(cr, i, 42, k)
    counts = [
        sum(t.state in ("work", "stale") for t in cur),
        sum(t.state in ("ask", "input") for t in cur),
        sum(t.state in ("error", "stop", "stale", "unknown") for t in cur),
    ]
    box(cr, 22, 80, 384, 56, 15, "#f7edde")
    for i, (n, label, fg) in enumerate(
        zip(counts, ("执行中", "等你处理", "需留意"), ("#19745c", "#af5719", "#ae443c"))
    ):
        center = 86 + i * 128
        if i:
            box(cr, center - 64, 96, 1, 24, 0, "#e6d7c4")
        text(cr, n, center - 21, 106, 22, fg, True, 0.5)
        text(cr, label, center + 17, 107, 12, TEXT, True, 0.5)
    for i, (label, n) in enumerate(
        (
            ("当前" if snap.online or snap.sources else "记录中", len(cur)),
            ("最近 24 小时", len(snap.recent)),
        )
    ):
        x = 22 + 106 * i
        on = i == int(history_page)
        if on or hover == ("recent" if i else "current"):
            box(cr, x, 148, 98 + 20 * i, 30, 12, "#f0e1cc" if on else "#f9f0e6")
        text(
            cr,
            label + "  " + str(n),
            x + 49 + 10 * i,
            162,
            12,
            TEXT if on else MUTE,
            on,
            0.5,
        )
    text(cr, "本轮用时", 400, 162, 12, MUTE, False, 1)
    if not tasks:
        reason = "暂无最近记录" if history_page else "还没有已加载的会话"
        if history_page and not snap.history_ok:
            reason = "暂时无法读取历史记录"
        if not snap.online and not snap.sources and not history_page:
            reason = "实时连接暂不可用"
        if error == "连接中":
            reason = "正在读取本机会话"
        paint(cr, avatar, 180, 214, 68)
        text(cr, reason, 214, 302, 16, TEXT, True, 0.5)
        text(cr, "噜噜会自动刷新", 214, 334, 13, MUTE, False, 0.5)
    for i, t in enumerate(tasks[page * 4 : page * 4 + 4]):
        y = 186 + 57 * i
        if hover == i:
            box(cr, 16, y, 396, 55, 11, "#f8eddd")
        elif i:
            box(cr, 25, y, 376, 0.8, 0, TINT)
        fg, bg = PALETTE[t.state]
        title = titleof(t, settings)
        text(cr, title, 25, y + 16, 14, TEXT, True, width=208)
        prefix = t.provider
        if t.tab:
            prefix += " · pts/" + t.tab.tty
        elif t.provider == "Codex" and t.source != "TUI":
            prefix += " · " + t.source
        if t.tab and not t.tab.foreground:
            prefix += " · 已暂停"
        elif t.method == "启动时间":
            prefix += " · 推断"
        detail = t.project if title != t.project else t.tag
        if t.state == "stale":
            detail = f"{int((now - t.seen) / 60)} 分钟无更新"
        elif t.detail:
            detail = t.detail
        elif t.end and history_page:
            detail = datetime.fromtimestamp(t.end).strftime("%H:%M") + " 结束"
        if t.tag not in detail:
            prefix += " " + t.tag
        text(cr, prefix + "  ·  " + detail, 25, y + 38, 11, MUTE, width=206)
        box(cr, 240, y + 14, 66, 27, 10, bg)
        text(cr, LABEL[t.state], 273, y + 27, 12, fg, True, 0.5)
        text(
            cr,
            duration(t.duration(now)) if t.start else "—",
            402,
            y + 26,
            12,
            TEXT,
            False,
            1,
        )
    box(cr, 24, 418, 380, 1, 0, TINT)
    hint = (
        "单击定位终端  ·  右键备注或复制"
        if not history_page
        else "单击查看操作  ·  右键备注"
    )
    if os.name == "nt":
        hint = "单击复制或切换  ·  右键绑定窗口"
    if snap.unavailable:
        hint = "、".join(snap.unavailable) + " 暂不可用"
    elif not online and snap.sources:
        hint = "本地记录 · 等待状态可能不完整"
    elif not online:
        hint = "自动重连中，记录可能已过期"
    elif not snap.history_ok:
        hint = "实时可用，历史记录暂不可用"
    text(
        cr, message or hint, 24, 439, 12, "#9b5120" if message else MUTE, False, 0, 260
    )
    pages = max(1, (len(tasks) + 3) // 4)
    text(cr, f"{page + 1} / {pages}", 349, 439, 12, TEXT, False, 0.5)
    for x, k in [(304, "prev"), (394, "next")]:
        enabled = page > 0 if k == "prev" else page + 1 < pages
        if enabled and hover == k:
            box(cr, x - 12, 427, 24, 24, 8, TINT)
        icon(cr, x, 440, k, enabled)
