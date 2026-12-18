"""OpenRouter (AI) for Yupoo albums: puts photos without a colour caption into colourways and fills
BRAND / MODEL / English colour from the album name + photos.

Key: file `openrouter.key` in the crawler folder, or environment variable OPENROUTER_API_KEY.
The key is only sent to openrouter.ai, never logged and never written to the sheet.
AI answers are untrusted text: only short plain strings are kept (the sheet writes them as RAW text).
Every answer is cached in state/ai_cache.json, so scanning the same album again costs nothing.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import threading
import time
from typing import Callable, Optional

import requests

API_URL = 'https://openrouter.ai/api/v1/chat/completions'
DEFAULT_MODEL = 'google/gemma-4-31b-it:free'   # free (in quota); paid example: anthropic/claude-haiku-5.5
OTHER = 'OTHER'
MAX_REFS = 12            # reference photos of already known colours sent with each batch


def load_key(root: str) -> str:
    k = os.environ.get('OPENROUTER_API_KEY', '').strip()
    if k:
        return k
    p = os.path.join(root, 'openrouter.key')
    if os.path.exists(p):
        with open(p, encoding='utf-8-sig') as f:
            return f.read().strip()
    return ''


def clean(s, n=60) -> str:
    """Plain short text from an AI answer: no control chars, no leading = + - @ (formula-like)."""
    s = re.sub(r'[\x00-\x1f\x7f]+', ' ', str(s or '')).strip()
    s = re.sub(r'\s+', ' ', s).lstrip('=+-@').strip()
    return s[:n]


def parse_json(text: str) -> dict:
    text = (text or '').strip()
    text = re.sub(r'^```(?:json)?|```$', '', text, flags=re.M).strip()
    m = re.search(r'\{.*\}', text, re.S)
    if not m:
        raise ValueError('AI không trả JSON')
    return json.loads(m.group())


class QuotaError(PermissionError):
    """Daily quota used up (free models: ~50 requests/day without credits). Resets 00:00 UTC = 7:00 VN."""


class OpenRouterAI:
    def __init__(self, key: str, model=DEFAULT_MODEL, cache_path: Optional[str] = None,
                 log: Callable[[str], None] = print, timeout: int = 120, batch: int = 20,
                 min_interval: float = 0.0, sleep: Callable[[float], None] = None):
        models = [m for m in ([model] if isinstance(model, str) else list(model or [])) if m] or [DEFAULT_MODEL]
        self.key, self.models, self.model, self.cache_path, self.log = key, models, models[0], cache_path, log
        self.timeout, self.batch = timeout, max(4, int(batch))
        self.min_interval = float(min_interval)        # free models: max 20 requests / minute
        self._sleep = sleep or time.sleep
        self._last = 0.0
        self.session = requests.Session()
        self._lock = threading.Lock()
        self._cache = None
        self.calls = 0
        self.tries = 4          # album SIHI / Taobao / 1688 đặt 1: AI bận thì bỏ qua ngay

    # ------------------------------------------------------------ cache
    def _cache_all(self) -> dict:
        if self._cache is None:
            self._cache = {}
            if self.cache_path and os.path.exists(self.cache_path):
                try:
                    with open(self.cache_path, encoding='utf-8') as f:
                        self._cache = json.load(f)
                except Exception:
                    self._cache = {}
        return self._cache

    def _cache_get(self, key):
        return self._cache_all().get(key)

    def _cache_set(self, key, value):
        with self._lock:
            self._cache_all()[key] = value
            if self.cache_path:
                os.makedirs(os.path.dirname(self.cache_path), exist_ok=True)
                tmp = self.cache_path + '.tmp'
                with open(tmp, 'w', encoding='utf-8') as f:
                    json.dump(self._cache, f, ensure_ascii=False)
                os.replace(tmp, self.cache_path)

    # ------------------------------------------------------------ API
    def _why(self, r) -> str:
        try:
            why = clean(r.json().get('error', {}).get('message', ''), 300)
        except Exception:
            why = ''
        return why.replace(self.key, '<key>') if self.key else why

    def chat(self, content: list) -> dict:
        body = {'model': self.models[0], 'temperature': 0, 'max_tokens': 4000,
                'messages': [{'role': 'user', 'content': content}]}
        if len(self.models) > 1:
            body['models'] = self.models          # OpenRouter falls back to the next model when one is busy
        last = None
        for attempt in range(self.tries):
            wait = self.min_interval - (time.time() - self._last)
            if wait > 0:
                self._sleep(wait)
            try:
                self._last = time.time()
                r = self.session.post(API_URL, json=body, timeout=self.timeout,
                                      headers={'Authorization': f'Bearer {self.key}',
                                               'X-Title': 'product-crawler'})
                self.calls += 1
                if r.status_code == 429:
                    why = self._why(r)
                    if 'per-day' in why or 'per day' in why.lower() or 'daily' in why.lower():
                        quota_used_up()
                        raise QuotaError('OpenRouter: hết lượt AI miễn phí hôm nay (reset 7h sáng giờ VN). ' + why)
                    last = RuntimeError('429 ' + why)          # per-minute limit / model busy -> wait, retry
                    if attempt + 1 < self.tries:
                        self._sleep(15 * (attempt + 1))
                    continue
                if r.status_code in (401, 402, 403):
                    raise PermissionError(f'OpenRouter từ chối key (HTTP {r.status_code}): '
                                          + (self._why(r) or 'key sai, hết tiền hoặc bị giới hạn chi tiêu'))
                r.raise_for_status()
                return parse_json(r.json()['choices'][0]['message']['content'])
            except PermissionError:
                raise
            except Exception as e:          # network / bad JSON -> retry
                last = e
        raise RuntimeError(f'OpenRouter lỗi: {last}')

    @staticmethod
    def _img(data: bytes) -> dict:
        mime = 'image/png' if data[:4] == b'\x89PNG' else 'image/webp' if data[8:12] == b'WEBP' else 'image/jpeg'
        return {'type': 'image_url', 'image_url': {'url': f'data:{mime};base64,' + base64.b64encode(data).decode()}}

    # ------------------------------------------------------------ tasks
    def group_photos(self, title: str, known: dict, photos: list, get_image: Callable[[str], bytes]) -> dict:
        """photos: [{'id', 'thumb'}] without colour caption. known: {colour name: thumb url} (may be empty).
        Returns {photo id: colour name or 'OTHER'}. Same shoe = same name across batches."""
        names = list(known)
        refs = dict(list(known.items())[:MAX_REFS])
        out = {}
        for i in range(0, len(photos), self.batch):
            chunk = photos[i:i + self.batch]
            ck = 'g|' + self.model + '|' + hashlib.md5(json.dumps(
                [title, names, [p['id'] for p in chunk]], ensure_ascii=False).encode()).hexdigest()
            got = self._cache_get(ck)
            if got is None:
                content = [{'type': 'text', 'text': (
                    f'Photos from one shoe supplier album titled "{title}". Each colourway of the shoe usually has '
                    'several photos (side, top, sole, heel, box). Give every PHOTO the colourway it shows.\n'
                    'Many photos have the colour name and/or a code printed on them (e.g. "8853-7 红蓝紫"): '
                    'when you can read it, use exactly that text as the colourway name.\n'
                    f'Known colourways: {json.dumps(names, ensure_ascii=False) if names else "none yet"}.\n'
                    'If a photo shows a known colourway, use that exact name. Otherwise make a short new name in '
                    'Chinese describing the main colours, like the shop does (e.g. 黑粉, 白蓝, 灰绿), at most 8 '
                    'characters, and reuse it for every photo of that same shoe. A photo that does not show a shoe '
                    f'(size chart, text, empty box) gets "{OTHER}".\n'
                    'Answer only JSON: {"photos": {"<photo number>": "<colourway>"}}')}]
                for n, (name, url) in enumerate(refs.items()):
                    try:
                        content += [{'type': 'text', 'text': f'REFERENCE of known colourway "{name}":'},
                                    self._img(get_image(url))]
                    except Exception:
                        pass
                for n, p in enumerate(chunk, 1):
                    content += [{'type': 'text', 'text': f'PHOTO {n}:'}, self._img(get_image(p['thumb']))]
                ans = self.chat(content).get('photos') or {}
                got = {}
                for n, p in enumerate(chunk, 1):
                    got[p['id']] = clean(ans.get(str(n)) or ans.get(n) or OTHER, 20) or OTHER
                self._cache_set(ck, got)
            for p in chunk:
                name = got.get(p['id']) or OTHER
                out[p['id']] = name
                if name != OTHER and name not in names:
                    names.append(name)
                    if len(refs) < MAX_REFS:
                        refs[name] = p['thumb']
        return out

    def describe(self, title: str, colours: list, cover: str, get_image: Callable[[str], bytes]) -> dict:
        """Brand / model (English) for the album + English name of each colourway."""
        ck = 'd|' + self.model + '|' + hashlib.md5(json.dumps([title, colours], ensure_ascii=False).encode()).hexdigest()
        got = self._cache_get(ck)
        if got is None:
            content = [{'type': 'text', 'text': (
                f'Shoe supplier album title (Chinese): "{title}". Colourways: {json.dumps(colours, ensure_ascii=False)}.\n'
                'Identify the shoe. Answer only JSON: {"brand": "<brand in English, e.g. Nike>", '
                '"model": "<model name in English, e.g. Kobe 11 Protro>", '
                '"colours": {"<colourway exactly as given>": "<short English colour name, e.g. Black/Pink>"}}. '
                'Use "" when unsure; do not guess a style code.')}]
            if cover:
                try:
                    content.append(self._img(get_image(cover)))
                except Exception:
                    pass
            ans = self.chat(content)
            cols = ans.get('colours') if isinstance(ans.get('colours'), dict) else {}
            got = {'brand': clean(ans.get('brand'), 40), 'model': clean(ans.get('model'), 60),
                   'colours': {clean(k, 20): clean(v, 40) for k, v in cols.items()}}
            self._cache_set(ck, got)
        return got


_quota_until = 0.0      # after "free-models-per-day": no AI call until the next 00:00 UTC (7:00 VN)


def quota_used_up():
    """Remember until 00:00 UTC that today's free quota is gone, so later links do not waste requests."""
    global _quota_until
    now = time.time()
    _quota_until = now - now % 86400 + 86400


def make_ai(cfg: dict, root: str, log=print):
    """AI client for a site config, or None (no key / switched off / quota used up): the crawler then
    works as before, without AI."""
    if not cfg.get('ai', False) or os.environ.get('CRAWLER_NO_AI'):
        return None
    if time.time() < _quota_until:
        log('  AI: đã hết lượt miễn phí hôm nay, quét không dùng AI (reset 7h sáng giờ VN).')
        return None
    key = load_key(root)
    if not key:
        return None
    model = cfg.get('ai_model') or DEFAULT_MODEL
    models = [model] if isinstance(model, str) else list(model)
    free = any(str(m).endswith(':free') for m in models)
    return OpenRouterAI(key, models, os.path.join(root, 'state', 'ai_cache.json'), log,
                        int(cfg.get('ai_timeout_s', 180 if free else 120)), int(cfg.get('ai_batch', 30 if free else 20)),
                        float(cfg.get('ai_min_interval_s', 3.5 if free else 0)))
