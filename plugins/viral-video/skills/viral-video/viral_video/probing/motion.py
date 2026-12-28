"""Measure inter-frame translation errors against the intended camera path."""
from __future__ import annotations

import math
import statistics
import subprocess as sp
from pathlib import Path



def _offset(patch, search, radius):
    from PIL import ImageChops

    # Three-point interpolation around the predicted position on each axis.
    size = patch.width

    def error(x, y):
        block = search.crop((x, y, x + size, y + size))
        return sum(i * n for i, n in enumerate(ImageChops.difference(patch, block).histogram()))

    center = error(radius, radius)

    def shift(dx, dy):
        left = error(radius - dx, radius - dy)
        right = error(radius + dx, radius + dy)
        if min(left, right) < center:
            return 1.0 if right < left else -1.0
        return (left - right) / max(1, 2 * (left + right - 2 * center))

    return shift(1, 0), shift(0, 1)


def _predicted_motion(x, y, index, transforms, foreground):
    # Select the layer that occupied this patch center in the previous frame.
    if foreground is not None:
        alpha, front_path = foreground
        a, _, c, _, e, f = front_path[index - 1]
        if alpha.getpixel((int(a*x + c), int(e*y + f))) >= 128:
            transforms = front_path
    px, _, ox, _, py, oy = transforms[index - 1]
    sx, _, tx, _, sy, ty = transforms[index]
    return (px*x + ox - tx) / sx - x, (py*y + oy - ty) / sy - y


def inspect_motion(path: Path, size, transforms, *, static=False, foreground=None):
    """Decode the encoded clip. Matrices map output pixels back to the photo."""
    from PIL import Image, ImageStat

    w, h = size
    half = min(32, w // 10, h // 10)
    points = [(int(w*x), int(h*y)) for x, y in
              ((.5, .5), (.25, .35), (.75, .35), (.25, .65), (.75, .65))]
    previous = None
    residuals = []
    duplicates = 0
    cmd = ["ffmpeg", "-v", "error", "-xerror", "-i", str(path), "-an",
           "-fps_mode", "passthrough", "-pix_fmt", "gray", "-f", "rawvideo", "-"]
    with sp.Popen(cmd, stdout=sp.PIPE) as proc:
        for index in range(len(transforms)):
            raw = proc.stdout.read(w*h)
            if len(raw) != w*h:
                raise ValueError(f"Missing motion frame {index}")
            frame = Image.frombytes("L", size, raw)
            if previous is not None:
                duplicates += previous == frame
                vectors = []
                for x, y in points:
                    dx, dy = _predicted_motion(x, y, index, transforms, foreground)
                    u, v = x + round(dx), y + round(dy)
                    if not (half < u < w-half and half < v < h-half):
                        continue
                    patch = previous.crop((x-half, y-half, x+half, y+half))
                    if ImageStat.Stat(patch).stddev[0] < 6:
                        continue
                    search = frame.crop((u-half-1, v-half-1, u+half+1, v+half+1))
                    ax, ay = _offset(patch, search, 1)
                    vectors.append((ax + round(dx) - dx, ay + round(dy) - dy))
                if vectors:
                    residuals.append(tuple(statistics.median(axis) for axis in zip(*vectors)))
            previous = frame
        if proc.stdout.read(1) or proc.wait():
            raise ValueError("Unexpected frame count or decoding error")

    jumps = sum(math.hypot(*v) > .8 for v in residuals)
    changes = [math.dist(a, b) for a, b in zip(residuals, residuals[1:])]
    reversals = sum(a*c + b*d < -.15 for (a,b),(c,d) in zip(residuals, residuals[1:]))
    warnings = []
    if not static and len(residuals) < max(1, (len(transforms)-1) / 2):
        warnings.append("纹理不足或片段过短，需连播复核运镜")
    if reversals >= max(3, .08 * len(residuals)):
        warnings.append("位移误差反复变向，检查抖动与周期性回跳")
    if not static and duplicates > .2 * (len(transforms)-1):
        warnings.append("重复帧超过 20%，检查是否卡顿")
    return dict(frames=len(transforms), tracked_pairs=len(residuals), duplicates=duplicates,
                jumps=jumps, residual_reversals=reversals,
                peak_residual_change_px=round(max(changes, default=0), 3),
                warnings=warnings, passed=jumps < max(3, .08 * len(residuals)))
