"""Cross-album duplicates for one Yupoo shop: the same shoe re-posted in another album.

Every row of an album scan keeps the fingerprints of a few of its photos (crawler/imgsim.fingerprint) in
state/yupoo_dedupe/<SOURCE>.json. A row of another album whose photos are THE SAME photos (not just
alike) as a row already kept is a duplicate: no new row, its link is noted on the kept row instead.
The album scanned first keeps the row. Rescanning an album never matches its own rows.
"""
from __future__ import annotations

import json
import os
import re
import threading

from . import imgsim

KEEP_PER_ROW = 4        # photos stored per row
_lock = threading.Lock()


def store_path(root: str, source: str) -> str:
    base = os.environ.get('CRAWLER_DEDUPE_DIR') or os.path.join(root, 'state', 'yupoo_dedupe')
    return os.path.join(base, re.sub(r'[^A-Za-z0-9_.-]+', '_', source or 'SHOP') + '.json')


class ShopPhotos:
    def __init__(self, path: str):
        self.path = path
        self.data = {'rows': {}, 'dups': {}}
        if os.path.exists(path):
            try:
                with open(path, encoding='utf-8') as f:
                    d = json.load(f)
                if isinstance(d.get('rows'), dict) and isinstance(d.get('dups'), dict):
                    self.data = d
            except Exception:
                pass            # broken file: start again (worst case: duplicates are not caught once)

    def find(self, fps: list, album: str):
        """(kept product id, its info, number of same photos) or None.
        Needs 2 same photos, or 1 when one of the two rows has a single photo."""
        best = None
        for pid, row in self.data['rows'].items():
            if row.get('album') == album or not row.get('fp'):
                continue
            n = sum(1 for a in fps if any(imgsim.same_photo(a, b) for b in row['fp']))
            if n and n >= min(2, len(fps), len(row['fp'])) and (best is None or n > best[2]):
                best = (pid, row, n)
        return best

    def set_album(self, album: str, rows: list):
        """rows: [(product id, url, name, fingerprints)] = every row this album has now."""
        self.data['rows'] = {k: v for k, v in self.data['rows'].items() if v.get('album') != album}
        for pid, url, name, fps in rows:
            if fps:
                self.data['rows'][pid] = {'album': album, 'url': url, 'name': name[:120], 'fp': fps[:KEEP_PER_ROW]}

    def add_dup(self, pid: str, link: str):
        links = self.data['dups'].setdefault(pid, [])
        if link not in links:
            links.append(link)

    def dups_of(self, pid: str) -> list:
        return list(self.data['dups'].get(pid, []))

    def save(self):
        with _lock:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(self.data, f, ensure_ascii=False, separators=(',', ':'))
            os.replace(tmp, self.path)
