"""Same shoe, several photos, no caption: group them WITHOUT AI by comparing photo colours.

Shops usually post every shoe with the same number of photos in a row (e.g. 2: side + pair). So we
look for that regular pattern: neighbour photos of the same shoe look alike (high score), the step to
the next shoe does not (low score). Only when one block size k (2..6) separates clearly are photos
merged; otherwise nothing is merged (1 row per photo, as before). Needs Pillow; without it: no merge.

Second signal, no download needed: shops upload each shoe as one batch, so photo ids go UP inside a
batch and DROP at the next shoe (zuji9777 265082362: 85 photos = 9 batches = 9 shoes).
"""
from __future__ import annotations

import io
import re
from statistics import mean
from typing import List, Optional

MIN_SEP = 0.15       # mean(score inside a shoe) - mean(score between shoes)
MIN_WITHIN = 0.65    # photos of one shoe must look alike


def signature(data: bytes):
    """(colour histogram with background, without white/grey background); None if not an image."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data)).convert('RGB').resize((96, 96))
    except Exception:
        return None
    px = list(im.getdata())

    def hist(pixels):
        h = [0] * 64
        for r, g, b in pixels:
            h[(r >> 6) * 16 + (g >> 6) * 4 + (b >> 6)] += 1
        n = max(1, len(pixels))
        return [x / n for x in h]
    fg = [c for c in px if not (min(c) > 225) and not (max(c) - min(c) < 18 and min(c) > 170)]
    return hist(px), hist(fg)


def score(a, b) -> float:
    inter = lambda x, y: sum(min(p, q) for p, q in zip(x, y))
    return (inter(a[0], b[0]) + inter(a[1], b[1])) / 2


def block_groups(sigs: list, margin: float = 0.0) -> Optional[List[List[int]]]:
    """Indices split into consecutive blocks of the album's photos-per-shoe, or None (no clear pattern).
    margin: how much the least alike photos of one shoe must still beat the most alike step between shoes."""
    n = len(sigs)
    if n < 4 or any(s is None for s in sigs):
        return None
    adj = [score(sigs[i - 1], sigs[i]) for i in range(1, n)]     # adj[i-1]: photo i-1 vs photo i
    best = None
    for k in range(2, 7):
        if n < 2 * k:
            break
        for off in range(k):                                     # 1st photo may be a cover / size chart
            within = [adj[i - 1] for i in range(1, n) if (i - off) % k]
            between = [adj[i - 1] for i in range(1, n) if not (i - off) % k]
            if not within or not between:
                continue
            w, b = mean(within), mean(between)
            if w - b >= MIN_SEP and w >= MIN_WITHIN and min(within) - max(between) > margin:   # clean cut only
                if best is None or w - b > best[0]:
                    best = (w - b, k, off)
    if not best:
        return None
    _, k, off = best
    groups, cur = [], [0]
    for i in range(1, n):
        if (i - off) % k:
            cur.append(i)
        else:
            groups.append(cur)
            cur = [i]
    groups.append(cur)
    return groups


def upload_batches(ids: list) -> Optional[List[List[int]]]:
    """Indices split where the photo id drops (= next upload batch). None if ids are not all numbers."""
    try:
        nums = [int(x) for x in ids]
    except (TypeError, ValueError):
        return None
    if not nums:
        return []
    out = [[0]]
    for i in range(1, len(nums)):
        if nums[i] > nums[i - 1]:
            out[-1].append(i)
        else:
            out.append([i])
    return out


# --- signals from the FILE NAME (no download) ---------------------------------------------------
SET_KEY_RE = re.compile(r'wsxc(\d{10,})_\d+', re.I)          # wsxc1755301617436_8.jpg: 1 key = 1 shoe set
CAM_RE = re.compile(r'^(?:DSC|DSCF|DSCN|IMG|_MG|_DSC)_?(\d{3,6})[a-z]?(?:\.\w+)?$', re.I)   # camera numbers
CAM_GAP = 3


SET_GAP_MS = 5000      # wsxc times of one set differ by a few ms; next shoe was shot >= 60 s later


def set_key(cap: str) -> str:
    m = SET_KEY_RE.search(cap or '')
    return m.group(1) if m else ''


def set_keys(caps: list) -> list:
    """Key per caption ('' = none). Times closer than SET_GAP_MS = one set (wsxc1769006627729_1,
    wsxc1769006627987_8 ...). Key = first time of the set."""
    raw = [set_key(c) for c in caps]
    times = sorted({int(k) for k in raw if k})
    label, start, prev = {}, None, None
    for t in times:
        if prev is None or t - prev > SET_GAP_MS:
            start = t
        label[t] = str(start)
        prev = t
    return [label[int(k)] if k else '' for k in raw]


def camera_groups(caps: list) -> Optional[List[List[int]]]:
    """DSC_1972, DSC_1973, ... DSC_1971 | DSC_1965 ...: one shoot = numbers close to each other.
    Walk in album order, a number more than CAM_GAP away from the current shoot starts the next one.
    None unless every caption is a camera number and the shoots really hold 2+ photos."""
    nums = []
    for c in caps:
        m = CAM_RE.match((c or '').strip())
        if not m:
            return None
        nums.append(int(m.group(1)))
    if len(nums) < 4:
        return None
    groups, cur = [], [0]
    for i in range(1, len(nums)):
        if min(abs(nums[i] - nums[j]) for j in cur) <= CAM_GAP:
            cur.append(i)
        else:
            groups.append(cur)
            cur = [i]
    groups.append(cur)
    return groups if len(groups) < len(nums) * 0.6 else None


# --- SAME PHOTO in another album (cross-album duplicates) -------------------------------------
# Re-posted albums reuse the very same photos. Measured on zuji9777 228186480: the same photo uploaded
# twice -> 0 pixels differ (also small vs big size); 4 colourways shot in the same pose on the same box
# -> 11..46 pixels differ of 576. So a photo only counts as "the same" when (almost) nothing differs.
FP_SIZE = 24
FP_BAD = 40            # a pixel differs when one channel moves more than this
FP_MAX_BAD = 3         # pixels allowed to differ (of 24 x 24)
FP_MAX_HAM = 6         # quick filter: difference hash bits


def fingerprint(data: bytes) -> Optional[str]:
    """'<dhash hex>:<24x24 RGB, 4 bits per channel, hex>' or None."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data)).convert('RGB')
    except Exception:
        return None
    g = list(im.convert('L').resize((9, 8)).getdata())
    dh = 0
    for i in range(64):
        r, c = divmod(i, 8)
        if g[r * 9 + c] > g[r * 9 + c + 1]:
            dh |= 1 << i
    tiny = ''.join('%x%x%x' % (r >> 4, g_ >> 4, b >> 4) for r, g_, b in im.resize((FP_SIZE, FP_SIZE)).getdata())
    return '%016x:%s' % (dh, tiny)


def same_photo(a: str, b: str) -> bool:
    try:
        ha, ta = a.split(':')
        hb, tb = b.split(':')
        if bin(int(ha, 16) ^ int(hb, 16)).count('1') > FP_MAX_HAM or len(ta) != len(tb):
            return False
    except (ValueError, AttributeError):
        return False
    bad = 0
    for i in range(0, len(ta), 3):
        if max(abs(int(ta[i + k], 16) - int(tb[i + k], 16)) for k in range(3)) * 16 > FP_BAD:
            bad += 1
            if bad > FP_MAX_BAD:
                return False
    return True
