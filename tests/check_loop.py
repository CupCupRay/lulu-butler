import sys
from io import BytesIO

sys.path.insert(0, "src")
from view import Clip, media
from PIL import Image
import numpy as np

for k in ["input", "work", "idle", "ask", "done", "error", "sleep"]:
    c = Clip(k, 240)
    n = len(c.frames)
    if k == "sleep":
        assert c.ms >= 3000 and Clip(k, 320).ms == c.ms
    start = c.loop_start
    assert (start > 0) == (k in ("done", "error"))
    assert c.period == (90 if k == "work" else 2 * (n - 1 - start))
    assert all(c.frame(i / 60) is c.frames[i] for i in range(n))
    for i in range(start, start + 2 * c.period):
        j = (i - start) % c.period
        expected = j if k == "work" else start + min(j, c.period - j)
        assert c.frame(i / 60) is c.frames[expected]
        assert c.frame(i / 60) is not c.frame((i + 1) / 60)
    x = np.stack(
        [
            np.frombuffer(a.get_data(), dtype=np.uint8).reshape(
                a.get_height(), a.get_width(), 4
            )[::2, ::2]
            for a in c.frames
        ]
    )
    d = np.mean(np.abs(np.diff(x.astype(np.int16), axis=0)), axis=(1, 2, 3))
    print(
        k,
        len(c.frames),
        "cycle",
        c.period,
        "seam",
        round(float(d[start]), 2),
        "turn",
        round(float(d[-1]), 2),
        "rest median and peak",
        round(float(np.median(d)), 2),
        round(float(d.max()), 2),
        "between",
        np.argmax(d),
    )
    if k == "work":
        seam = np.mean(np.abs(x[-1].astype(np.int16) - x[0]))
        print("work wrap", round(float(seam), 2))
        assert 0 < seam <= d.max() and np.all(d > 0)
    else:
        assert d[start] < d.max() and d[-1] < d.max()

# The door opens once. The cup is lowered once, then the pose holds.
drink = Clip("drink", 144)
assert drink.ms >= 5000
assert all(drink.frame(i / 60) is f for i, f in enumerate(drink.frames))
assert drink.frame(drink.ms / 1000) is drink.frame(30) is drink.frames[-1]
print("drink", len(drink.frames), "one-shot", drink.ms, "ms")

# Check both encoded sizes. Skip the crossfade between the door and tea shots.
for width in (288, 576):
    scale = width // 288
    with Image.open(BytesIO(media(f"drink-{width}"))) as clip:
        assert clip.n_frames == len(drink.frames)
        for i in range(clip.n_frames):
            clip.seek(i)
            alpha = np.asarray(clip)[:, :, 3]
            if i < 112:
                # The solid door panel must never become transparent during interpolation.
                panel = alpha[52 * scale : 282 * scale, 42 * scale : 68 * scale]
                assert panel.min() >= 250, (width, i, "door")
            elif i >= 126:
                # A cut in the cheek or shoulder creates a sharp horizontal step.
                rows = alpha[178 * scale : 246 * scale] > 127
                left = rows.argmax(axis=1)
                assert left.min() > 0, (width, i, "left margin")
                assert np.abs(np.diff(left)).max() <= 4, (width, i, "cheek")
