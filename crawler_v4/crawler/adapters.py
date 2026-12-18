"""Site adapters. Each adapter yields one PageResult per listing page (or per 'Load More'),
so the worker can save after every page and stop at any point without losing data."""
from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Iterator, Optional
from urllib.parse import urljoin, urlsplit, urlunsplit, parse_qsl, urlencode, quote, unquote

from bs4 import BeautifulSoup

from .fetcher import Fetcher, Page, looks_like_challenge, BlockedError, LoginRequiredError, StopRequested
from .model import Product, Variant, enrich, find_price, find_style_code, parse_release_date, stable_id, to_number

TRACKING_PARAMS = re.compile(r'^(utm_|fbclid|gclid|mc_|ref$|_pos|_sid|_ss|srsltid)', re.I)


def clean_url(url: str, drop=('page',)) -> str:
    s = urlsplit(url.strip())
    q = [(k, v) for k, v in parse_qsl(s.query, keep_blank_values=True)
         if not TRACKING_PARAMS.match(k) and k not in drop]
    return urlunsplit((s.scheme or 'https', s.netloc.lower(), s.path.rstrip('/') or '/', urlencode(q), ''))


def host_of(url: str) -> str:
    return urlsplit(url).netloc.lower().removeprefix('www.')


@dataclass
class PageResult:
    page_no: int
    url: str
    products: list
    http: int = 200
    note: str = ''
    next_url: str = ''      # where a CONTINUE scan picks up (html adapters)
    dups: list = field(default_factory=list)   # yupoo: rows already kept from another album of the shop
    partial: bool = False   # trang dở (dừng / lỗi giữa chừng): vẫn lưu, QUÉT TIẾP làm lại trang này


@dataclass
class Ctx:
    fetcher: Fetcher
    cfg: dict
    source: str
    should_stop: Callable[[], bool]
    log: Callable[[str], None] = print
    # QUÉT TIẾP (CONTINUE): checkpoint of the last run + what this collection already has
    resume: Optional[dict] = None                       # {'page': n, 'url': .., 'next': ..}
    done_ids: set = field(default_factory=set)          # product ids already saved for this link
    done_images: set = field(default_factory=set)       # image links already saved (lower-case, unquoted)
    chrome: object = None   # cầu nối tới Chrome thường (web cần đăng nhập); None = không có
    ai: object = 'auto'     # 'auto' = OpenRouter when sites.json "ai": true and a key is set; False = off; or a client


# ======================================================================= Shopify
class ShopifyAdapter:
    """Public /products.json of a Shopify collection (250 per page)."""
    PAGE_SIZE = 250

    def __init__(self, ctx: Ctx):
        self.ctx = ctx
        self.use_browser = bool(ctx.cfg.get('browser'))
        self.currency = ctx.cfg.get('currency', '')

    def base(self, url):
        s = urlsplit(url)
        m = re.search(r'/collections/([^/?#]+)', s.path)
        root = f'https://{s.netloc}'
        return (root + '/collections/' + m.group(1)) if m else root, root

    def _get_json(self, url):
        f = self.ctx.fetcher
        if not self.use_browser:
            pg = f.http_get(url, accept='application/json')
            if pg.status == 200 and pg.text.lstrip().startswith('{'):
                return pg.status, json.loads(pg.text)
            if pg.status in (401, 403, 429, 430, 503) or looks_like_challenge(pg.status, pg.text):
                if not self.ctx.cfg.get('browser_fallback', True):
                    raise BlockedError(f'HTTP {pg.status}: web chặn truy cập công khai')
                self.ctx.log('  HTTP bị chặn -> chuyển sang trình duyệt.')
                self.use_browser = True
                f.browser_get(self._base_url)  # shows window if a human check is needed
            else:
                return pg.status, None
        pg = f.browser_fetch_json(url)
        if pg.status == 200 and pg.text.lstrip().startswith('{'):
            return pg.status, json.loads(pg.text)
        if looks_like_challenge(pg.status, pg.text) or pg.status in (403, 429):
            f.browser_get(self._base_url)
            pg = f.browser_fetch_json(url)
            if pg.status == 200 and pg.text.lstrip().startswith('{'):
                return pg.status, json.loads(pg.text)
        return pg.status, None

    def _detect_currency(self, root):
        if self.currency:
            return
        try:
            st, data = self._get_json(root + '/cart.js')
            if data and data.get('currency'):
                self.currency = data['currency']
        except Exception:
            pass

    def pages(self, url) -> Iterator[PageResult]:
        base, root = self.base(url)
        self._base_url = base
        self._root = root
        if self.use_browser:
            self.ctx.fetcher.browser_get(base)
        seen_sets = []
        page = 1
        r = self.ctx.resume or {}
        if r.get('page') and r.get('next'):
            page = int(r['page']) + 1
            self.ctx.log(f'  QUÉT TIẾP từ trang {page}.')
        while True:
            st, data = self._get_json(f'{base}/products.json?limit={self.PAGE_SIZE}&page={page}')
            if data is None or 'products' not in data:
                if page == 1:
                    raise NotShopify(f'HTTP {st}: không đọc được products.json')
                raise RuntimeError(f'HTTP {st} ở trang {page}')
            if page == 1:
                self._detect_currency(root)
            items = [self.convert(p) for p in data['products']]
            ids = tuple(sorted(p.product_id for p in items))
            if items and ids in seen_sets:
                break  # site repeats the last page instead of returning empty
            seen_sets = (seen_sets + [ids])[-3:]
            more = len(items) >= self.PAGE_SIZE
            yield PageResult(page, f'{base}?page={page}', items, st, next_url='more' if more else '')
            if not more or self.ctx.should_stop():
                break
            page += 1

    def convert(self, p) -> Product:
        root = self._root
        handle = p.get('handle') or ''
        opts = p.get('options') or []
        size_pos = color_pos = None
        for o in opts:
            name = str(o.get('name', '')).lower() if isinstance(o, dict) else ''
            pos = o.get('position') if isinstance(o, dict) else None
            if pos and re.search(r'size|taille|größe|尺码|码|kích|cỡ', name):
                size_pos = pos
            elif pos and re.search(r'colou?r|màu|颜色', name):
                color_pos = pos
        url = f'{root}/products/{handle}'
        variants = []
        for v in p.get('variants') or []:
            opt = lambda i: (v.get(f'option{i}') or '') if i else ''
            size = opt(size_pos)
            if not size and len(opts) == 1:
                t = v.get('title') or ''
                size = '' if t == 'Default Title' else t
            variants.append(Variant(
                variant_id=str(v.get('id') or ''), sku=str(v.get('sku') or ''), size=str(size),
                color=str(opt(color_pos)), price=to_number(v.get('price')),
                compare_at=to_number(v.get('compare_at_price')), currency=self.currency,
                available=v.get('available') if isinstance(v.get('available'), bool) else None,
                inventory=v.get('inventory_quantity', '') if isinstance(v.get('inventory_quantity'), int) else '',
                url=f'{url}?variant={v.get("id")}'))
        images = [i.get('src') for i in (p.get('images') or []) if isinstance(i, dict) and i.get('src')]
        tags = p.get('tags')
        tags = ', '.join(tags) if isinstance(tags, list) else str(tags or '')
        any_avail = [v.available for v in variants if v.available is not None]
        status = '' if not any_avail else ('IN STOCK' if any(any_avail) else 'SOLD OUT')
        body = BeautifulSoup(p.get('body_html') or '', 'html.parser').get_text(' ', strip=True)
        prod = Product(source=self.ctx.source, product_id=str(p.get('id') or handle), name=str(p.get('title') or ''),
                       url=url, handle=handle, brand=str(p.get('vendor') or ''), category=str(p.get('product_type') or ''),
                       currency=self.currency, description=body, images=images, tags=tags, status=status,
                       variants=variants, method='SHOPIFY JSON')
        return enrich(prod)


class NotShopify(Exception):
    pass


# ======================================================================= generic HTML helpers
DEFAULT_PRODUCT_RE = (r'(/(products?|item|items|goods|detail|details|dp|san-pham|product-detail|'
                      r'productdetail|release)/[^?#]+)|((product|goods|item|detail)[a-z]*[_-]\d+[^/]*\.html?)|'
                      r'(/p/\d+)')
NEXT_WORDS = re.compile(r'^\s*(next|next page|›|»|>|→|下一页|下页|后页|trang sau|tiếp|sau|siguiente|suivant)\s*$', re.I)


def soup_of(html):
    return BeautifulSoup(html or '', 'html.parser')


def jsonld_products(soup, page_url) -> list:
    out = []

    def visit(node, depth=0):
        if depth > 12 or node is None:
            return
        if isinstance(node, list):
            for x in node:
                visit(x, depth + 1)
            return
        if not isinstance(node, dict):
            return
        t = node.get('@type')
        types = t if isinstance(t, list) else [t]
        target = node.get('item') if isinstance(node.get('item'), dict) else node
        tt = target.get('@type')
        if any(str(x).lower() == 'product' for x in (tt if isinstance(tt, list) else [tt])):
            out.append(target)
        for k in ('itemListElement', '@graph', 'mainEntity', 'hasPart', 'item', 'hasVariant'):
            if k in node and node[k] is not target:
                visit(node[k], depth + 1)
        _ = types

    for s in soup.find_all('script', attrs={'type': re.compile('ld\\+json', re.I)}):
        try:
            visit(json.loads(s.string or s.get_text() or ''))
        except Exception:
            continue
    return out


def product_from_jsonld(d, source, page_url) -> Optional[Product]:
    url = urljoin(page_url, str(d.get('url') or d.get('@id') or page_url)).split('#')[0]
    name = str(d.get('name') or '').strip()
    if not name:
        return None
    offers = d.get('offers') or {}
    if isinstance(offers, dict) and isinstance(offers.get('offers'), list):
        offers = offers['offers']
    offer_list = offers if isinstance(offers, list) else [offers]
    img = d.get('image')
    images = [img] if isinstance(img, str) else [x if isinstance(x, str) else (x or {}).get('url', '')
                                                  for x in (img or [])] if isinstance(img, list) else \
        ([img.get('url')] if isinstance(img, dict) and img.get('url') else [])
    brand = d.get('brand')
    brand = brand.get('name', '') if isinstance(brand, dict) else str(brand or '')
    variants = []
    price, cur = '', ''
    for i, o in enumerate(offer_list):
        if not isinstance(o, dict):
            continue
        pr = to_number(o.get('price') or o.get('lowPrice'))
        cur = cur or str(o.get('priceCurrency') or '')
        if pr != '' and (price == '' or pr < price):
            price = pr
        avail = str(o.get('availability') or '')
        size = str(o.get('size') or o.get('name') or '')
        sku = str(o.get('sku') or '')
        if size or sku:
            variants.append(Variant(variant_id=sku or f'{i}', sku=sku, size=size if size != name else '',
                                    price=pr, currency=cur,
                                    available=None if not avail else ('InStock' in avail or 'LimitedAvailability' in avail),
                                    url=str(o.get('url') or url)))
    p = Product(source=source, product_id=str(d.get('productID') or d.get('sku') or stable_id(url)),
                name=name, url=url, brand=brand, style_code=find_style_code(str(d.get('sku') or ''), str(d.get('mpn') or ''), allow_short=True),
                price=price, currency=cur, description=str(d.get('description') or '')[:5000],
                images=[x for x in images if x], category=str(d.get('category') or ''),
                release_date=parse_release_date(str(d.get('releaseDate') or '')), variants=variants,
                method='JSON-LD')
    return p


def card_container(a, link_re, max_up=6):
    """Climb from the link to the smallest element that looks like a product card."""
    node, best = a, a
    for _ in range(max_up):
        parent = node.parent
        if parent is None or parent.name in ('body', 'html', '[document]'):
            break
        links = {x.get('href') for x in parent.find_all('a', href=True) if link_re.search(x.get('href') or '')}
        if len(links) > 2:
            break
        best = parent
        txt = parent.get_text(' ', strip=True)
        if parent.find('img') and find_price(txt)[0] != '':
            return parent
        node = parent
    return best


def img_src(tag, page_url):
    if not tag:
        return ''
    for k in ('src', 'data-src', 'data-original', 'data-lazy', 'data-srcset', 'srcset'):
        v = (tag.get(k) or '').strip()
        if v and not v.startswith('data:'):
            if 'srcset' in k:   # "url 1x, url 2x" -> first url
                v = v.split(',')[0].strip().rsplit(' ', 1)[0] if ' ' in v.split(',')[0].strip() else v.split(',')[0].strip()
            return urljoin(page_url, v).replace(' ', '%20')
    return ''


def anchor_products(soup, page_url, source, link_pattern, host_only=True) -> list:
    link_re = re.compile(link_pattern, re.I)
    host = host_of(page_url)
    found = {}
    for a in soup.find_all('a', href=True):
        href = urljoin(page_url, a['href']).split('#')[0]
        if not link_re.search(href):
            continue
        if host_only and host_of(href).split('.')[-2:] != host.split('.')[-2:]:
            continue
        card = card_container(a, link_re)
        text = card.get_text(' ', strip=True)
        img = card.find('img')
        name = (a.get_text(' ', strip=True) or a.get('title') or a.get('aria-label')
                or (img.get('alt') if img else '') or '').strip()
        if len(name) < 3 or re.fullmatch(r'(shop|view|details?|buy now|quick view|xem|mua ngay|more)', name, re.I):
            name = (img.get('alt') if img else '') or name
        price, cur = find_price(text)
        key = clean_url(href, drop=())
        prev = found.get(key)
        if prev:
            if len(name) > len(prev.name):
                prev.name = name
            if prev.price == '' and price != '':
                prev.price, prev.currency = price, cur
            if not prev.images and img:
                prev.images = [img_src(img, page_url)]
            continue
        if not name or len(name) > 300:
            continue
        found[key] = Product(source=source, product_id=stable_id(key), name=name, url=key,
                             handle=urlsplit(key).path.rstrip('/').rsplit('/', 1)[-1], price=price, currency=cur,
                             images=[x for x in [img_src(img, page_url)] if x], method='HTML LINK',
                             description='')
        found[key]._card_text = text  # used by site-specific parsers
    return list(found.values())


def next_page_url(soup, page_url, cfg, page_no) -> str:
    if cfg.get('next_selector'):
        el = soup.select_one(cfg['next_selector'])
        if el and el.get('href'):
            return urljoin(page_url, el['href'])
        return ''
    link = soup.find('link', rel=lambda v: v and 'next' in (v if isinstance(v, list) else [v]))
    if link and link.get('href'):
        return urljoin(page_url, link['href'])
    for a in soup.find_all('a', href=True):
        rel = a.get('rel') or []
        label = ' '.join([a.get_text(' ', strip=True), a.get('aria-label') or '', a.get('title') or ''])
        cls = ' '.join(a.get('class') or [])
        if 'next' in rel or NEXT_WORDS.match(a.get_text(' ', strip=True) or '') or \
                re.search(r'\bnext\b|下一页|trang sau', a.get('aria-label') or a.get('title') or '', re.I) or \
                re.search(r'(^|[-_ ])next([-_ ]|$)', cls, re.I):
            href = urljoin(page_url, a['href'])
            if href != page_url and not href.startswith('javascript'):
                return href
        _ = label
    if cfg.get('page_param'):
        s = urlsplit(page_url)
        q = dict(parse_qsl(s.query, keep_blank_values=True))
        q[cfg['page_param']] = str(page_no + 1)
        return urlunsplit((s.scheme, s.netloc, s.path, urlencode(q), ''))
    return ''


def fill_from_detail(p: Product, html: str, page_url: str):
    soup = soup_of(html)
    for d in jsonld_products(soup, page_url):
        q = product_from_jsonld(d, p.source, page_url)
        if not q:
            continue
        for f in ('brand', 'style_code', 'currency', 'description', 'category', 'release_date'):
            if not getattr(p, f) and getattr(q, f):
                setattr(p, f, getattr(q, f))
        if p.price == '' and q.price != '':
            p.price = q.price
        if q.images and not p.images:
            p.images = q.images
        if q.variants and not p.variants:
            p.variants = q.variants
        break
    meta = lambda prop: (soup.find('meta', attrs={'property': prop}) or soup.find('meta', attrs={'name': prop}) or {}).get('content', '')
    if not p.images and meta('og:image'):
        p.images = [urljoin(page_url, meta('og:image'))]
    if p.price == '':
        pr = meta('product:price:amount') or meta('og:price:amount')
        if pr:
            p.price, p.currency = to_number(pr), p.currency or meta('product:price:currency') or meta('og:price:currency')
    if not p.description:
        p.description = meta('og:description') or meta('description')
    text = soup.get_text(' ', strip=True)
    if not p.style_code:
        m = re.search(r'(?:style(?: code)?|sku|mã(?: sản phẩm)?|货号|款号|型号)\s*[:#：]?\s*([A-Z0-9][A-Z0-9-]{4,15})', text, re.I)
        p.style_code = (m.group(1).upper() if m else '') or find_style_code(text[:20000])
    if p.price == '':
        p.price, cur = find_price(text[:20000])
        p.currency = p.currency or cur
    p.method += ' + DETAIL'
    return enrich(p)


# ----------------------------------------------------------------------- repeated-block fallback
# Used only when product-link matching finds (almost) nothing: release calendars, blogs, WooCommerce /
# Magento / custom shops whose links have no /product/ in them. Finds the biggest group of sibling
# elements with the same tag+class where most members carry a price / style code / release date.
FIELD_RE = re.compile(r'^\s*(colou?r(?:way)?|màu|style(?:\s*code|\s*#|\s*no\.?)?|sku|mã(?:\s*sản phẩm)?|货号|款号|'
                      r'release(?:\s*date)?|launch(?:\s*date)?|ngày phát hành|price|retail(?:\s*price)?|giá|价格)'
                      r'\s*[:：]\s*(.*)$', re.I)
DATE_HINT = re.compile(r'\b(release|launch|drop)\w*\b|\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2}\b'
                       r'|\b20\d{2}-\d{2}-\d{2}\b', re.I)
SKIP_TAGS = {'script', 'style', 'noscript', 'br', 'hr', 'link', 'meta', 'svg', 'template'}


def _sig(el):
    return el.name, tuple(sorted(c for c in (el.get('class') or []) if not re.search(r'\d', c)))


def slug_id(text: str) -> str:
    """URL-safe id from a product name (for items that have no link of their own)."""
    s = re.sub(r'[^a-z0-9]+', '-', (text or '').lower()).strip('-')[:80]
    return s or hashlib.md5((text or '').encode()).hexdigest()[:16]


PRICE_TAIL = re.compile(r'(\s*(?:[$€£¥₫]|USD|EUR|GBP|VND)\s?\d[\d.,]*\s*(?:[$€£¥₫]|USD|EUR|GBP|VND)?)+\s*$', re.I)


def block_fields(el) -> dict:
    out = {}
    for line in el.get_text('\n', strip=True).split('\n'):
        m = FIELD_RE.match(line)
        if m and m.group(2).strip():
            key = m.group(1).lower()
            key = ('color' if key.startswith(('colo', 'màu')) else
                   'style' if key.startswith(('style', 'sku', 'mã', '货', '款')) else
                   'date' if key.startswith(('release', 'launch', 'ngày')) else 'price')
            out.setdefault(key, m.group(2).strip())
    return out


def _signal(el) -> int:
    t = el.get_text(' ', strip=True)
    if not t or len(t) > 2500:
        return 0
    return (find_price(t)[0] != '') + bool(find_style_code(t)) + bool(DATE_HINT.search(t)) + bool(block_fields(el))


def _same_site(href, host):
    return host_of(href).split('.')[-2:] == host.split('.')[-2:]


JUNK_LINK = re.compile(r'/(author|authors|tag|tags|category|categories|user|users|profile|account|login|cart|'
                       r'search|page/\d+|comments?|share)(/|$)|[?&](share|replytocom)=', re.I)


def _item_link(els, page_url, host, page_key):
    """The card's own link: the one wrapping its title / image / marked as bookmark, never author/tag/cart."""
    best, best_rank = None, 99
    for el in els:
        for i, a in enumerate(el.find_all('a', href=True)):
            href = urljoin(page_url, a['href']).split('#')[0]
            if not href.startswith('http') or not _same_site(href, host) or clean_url(href, drop=()) == page_key \
                    or not urlsplit(href).path.strip('/') or JUNK_LINK.search(href):
                continue
            rank = 0 if (a.find(['h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'img']) or 'bookmark' in (a.get('rel') or [])
                         or a.get('aria-labelledby')) else 1
            if rank < best_rank:
                best, best_rank = a, rank
    return best


def _item_image(els, page_url) -> str:
    """First real image: <img> src/data-src/srcset, <picture><source srcset>, or the <noscript> copy."""
    bad = re.compile(r'(blank|placeholder|spacer|pixel|loading)\.(gif|png|svg)', re.I)
    for el in els:
        for tag in el.find_all('img'):
            u = img_src(tag, page_url)
            if u and not bad.search(u):
                return u
    for el in els:
        for tag in el.find_all('source'):
            parts = [x.strip().split(' ')[0] for x in (tag.get('srcset') or tag.get('data-srcset') or '').split(', ')
                     if x.strip() and not x.strip().startswith('data:')]
            if parts:   # srcset lists small -> large: take the largest
                return urljoin(page_url, parts[-1]).replace(' ', '%20')
    return ''


def _is_card(el, page_url, host, page_key) -> bool:
    """Item card without price/code (news post, 'sold out' tile): own link on this site + image or title."""
    t = el.get_text(' ', strip=True)
    if len(t) < 10 or len(t) > 2500 or not (el.find('img') or el.find(['h1', 'h2', 'h3', 'h4', 'h5', 'h6'])):
        return False
    return _item_link([el], page_url, host, page_key) is not None


def repeated_blocks(soup, page_url, source) -> list:
    host, page_key = host_of(page_url), clean_url(page_url, drop=())
    best, best_score = [], 0
    for parent in soup.find_all(True):
        if parent.name in SKIP_TAGS or parent.name in ('head', 'select', 'nav', 'footer', 'header'):
            continue
        kids = [k for k in parent.find_all(recursive=False) if k.name not in SKIP_TAGS]
        if len(kids) < 3:
            continue
        groups = {}
        for k in kids:
            groups.setdefault(_sig(k), []).append(k)
        for members in groups.values():
            if len(members) < 3:
                continue
            sigs = [_signal(m) for m in members]
            hits = sum(1 for s in sigs if s)
            cards = sum(1 for m in members if _is_card(m, page_url, host, page_key))
            if not ((hits >= 3 and hits >= 0.5 * len(members)) or (cards >= 4 and cards >= 0.7 * len(members))):
                continue
            score = hits * 10 + sum(sigs) + cards * 3
            if score > best_score:
                best, best_score = members, score
    out = {}
    for m in best:
        if not _signal(m) and not _is_card(m, page_url, host, page_key):
            continue
        # image + link may live in the block or in a neighbouring sibling (image column | info column)
        pair = [m] + [s for s in (m.find_previous_sibling(), m.find_next_sibling())
                      if s is not None and s.name not in SKIP_TAGS and _sig(s) != _sig(m) and not _signal(s)]
        link = _item_link(pair, page_url, host, page_key)
        img = next((x for el in pair for x in el.find_all('img')), None)
        image = _item_image(pair, page_url)
        f = block_fields(m)
        text = m.get_text(' ', strip=True)
        name = ''
        for cand in [m.find(['h1', 'h2', 'h3', 'h4', 'h5', 'h6']), m.find(['strong', 'b']), link,
                     m.find(class_=re.compile(r'title|name', re.I)), img]:
            if cand is None:
                continue
            s = (cand.get('alt', '') if cand.name == 'img' else cand.get_text(' ', strip=True)) or \
                (cand.get('title', '') if cand.name == 'a' else '')
            s = PRICE_TAIL.sub('', s.strip()).strip()
            if 3 <= len(s) <= 200 and not FIELD_RE.match(s) and not re.match(r'(buy|shop|view|read more|xem)\b', s, re.I):
                name = s
                break
        if not name:
            first = next((x for x in m.get_text('\n', strip=True).split('\n') if not FIELD_RE.match(x)), '')
            name = first if 3 <= len(first) <= 200 else ''
        if not name:
            continue
        style = (find_style_code(f.get('style', ''), allow_short=True) or f.get('style', '')).upper() \
            if f.get('style', '').upper() not in ('', 'TBA', 'N/A', 'TBD') else ''
        style = style or find_style_code(text)
        price, cur = find_price(f['price']) if 'price' in f else find_price(text)
        raw_date = f.get('date', '')
        release = parse_release_date(raw_date) or raw_date[:40] if raw_date else parse_release_date(text)
        url = urljoin(page_url, link['href']).split('#')[0] if link else \
            page_key + '#' + (style or slug_id(name + f.get('color', '')))
        if url in out:      # one article / link shared by two colorways
            url += '#' + (style or slug_id(name + f.get('color', '') + str(len(out))))
        out[url] = Product(source=source, product_id=style or stable_id(url), name=name, url=url,
                           handle=urlsplit(url).path.rstrip('/').rsplit('/', 1)[-1], style_code=style,
                           colorway=f.get('color', ''), price=price, currency=cur or ('USD' if price != '' and '$' in text else ''),
                           release_date=release, images=[image] if image else [],
                           description=' | '.join(m.get_text('\n', strip=True).split('\n'))[:1000],
                           method='HTML BLOCK')
    return list(out.values())


# ======================================================================= generic HTML
class HtmlAdapter:
    """Any listing page: JSON-LD + product links, follows 'next' links or ?page=N."""

    def __init__(self, ctx: Ctx):
        self.ctx = ctx
        self.use_browser = bool(ctx.cfg.get('browser'))
        # Web cần đăng nhập đọc bằng Chrome thường của người dùng. Web có bộ đọc riêng giữ cách cũ.
        self.can_chrome = type(self) is HtmlAdapter and ctx.chrome is not None
        self.use_chrome = self.can_chrome and bool(ctx.cfg.get('login'))

    def chrome_get(self, url) -> Page:
        data = self.ctx.chrome.request(self.ctx, url, 'page', 1)
        if data is None:
            raise StopRequested()
        return Page(url, 200, data['html'], data.get('url') or url, 'chrome')

    def to_chrome(self, url) -> Page:
        self.ctx.log('  Web cần đăng nhập -> chuyển sang Chrome thường (phiên đăng nhập của bạn).')
        self.use_chrome = True
        return self.chrome_get(url)

    def open_browser(self, url, **kw) -> Page:
        """Trình duyệt của worker; gặp trang đăng nhập thì chuyển sang Chrome thường."""
        if not self.can_chrome:
            return self.ctx.fetcher.browser_get(url, **kw)
        try:
            return self.ctx.fetcher.browser_get(url, login_wait=False, **kw)
        except LoginRequiredError:
            return self.to_chrome(url)

    def fetch(self, url):
        f, cfg = self.ctx.fetcher, self.ctx.cfg
        if self.use_chrome:
            return self.chrome_get(url)
        if not self.use_browser:
            pg = f.http_get(url, retries=int(cfg.get('http_retries', 2)))
            if looks_like_challenge(pg.status, pg.text) or pg.status in (401, 403, 429) or \
                    Fetcher._is_login_page(pg.final_url, pg.text):
                if self.can_chrome and (pg.status == 401 or Fetcher._is_login_page(pg.final_url, pg.text)):
                    return self.to_chrome(url)
                self.ctx.log(f'  HTTP {pg.status}: bị chặn / cần đăng nhập -> chuyển sang trình duyệt.')
                self.use_browser = True
            else:
                return pg
        return self.open_browser(url, wait_selector=cfg.get('wait_selector', ''))

    def extract(self, html, page_url):
        cfg = self.ctx.cfg
        soup = soup_of(html)
        prods = {}
        for d in jsonld_products(soup, page_url):
            p = product_from_jsonld(d, self.ctx.source, page_url)
            if p and p.url != clean_url(page_url, drop=()):
                prods[p.url] = p
        pattern = cfg.get('product_link_regex') or DEFAULT_PRODUCT_RE
        for p in anchor_products(soup, page_url, self.ctx.source, pattern):
            if p.url in prods:
                q = prods[p.url]
                q.images = q.images or p.images
                if q.price == '':
                    q.price, q.currency = p.price, p.currency
            else:
                prods[p.url] = p
        if len(prods) < 3 and not cfg.get('product_link_regex') and not cfg.get('no_block_fallback'):
            blocks = repeated_blocks(soup, page_url, self.ctx.source)
            if len(blocks) >= 3 and len(blocks) > len(prods):
                prods = {p.url: p for p in blocks}
        return soup, [enrich(p) for p in prods.values()]

    def details(self, products):
        if not self.ctx.cfg.get('details'):
            return
        f = self.ctx.fetcher
        for p in products:
            if self.ctx.should_stop():
                return
            try:
                pg = self.chrome_get(p.url) if self.use_chrome \
                    else self.open_browser(p.url, tab='detail') if self.use_browser \
                    else f.http_get(p.url)
                fill_from_detail(p, pg.text, p.url)
            except (BlockedError, LoginRequiredError):
                raise
            except StopRequested:
                return
            except Exception as e:
                self.ctx.log(f'  Bỏ qua trang chi tiết {p.url}: {e}')

    def first_page_fallback(self, url):
        """Trang 1 không thấy SP: thử trình duyệt (web dùng JavaScript), rồi mở cửa sổ cho bạn xử lý
        (xác thực / đăng nhập / chọn khu vực...) và chờ đến khi SP hiện ra."""
        f = self.ctx.fetcher
        if self.use_chrome:          # đã đọc bằng Chrome thường mà vẫn trống
            return soup_of(''), []
        if not self.use_browser:
            self.ctx.log('  Không thấy SP qua HTTP -> thử trình duyệt.')
            self.use_browser = True
            pg = self.open_browser(url, wait_selector=self.ctx.cfg.get('wait_selector', ''))
            soup, items = self.extract(pg.text, pg.final_url or url)
            if items or self.use_chrome:
                return soup, items
        if self.can_chrome:          # có thể web chỉ hiện SP khi đã đăng nhập -> thử bằng Chrome thường
            try:
                pg = self.to_chrome(url)
                return self.extract(pg.text, pg.final_url or url)
            except RuntimeError as e:
                self.use_chrome = False
                self.ctx.log(f'  Chrome thường không đọc được ({e}) -> mở cửa sổ riêng của worker.')
        found = {}

        def done(html, cur):
            s, it = self.extract(html, cur)
            if it:
                found['r'] = (s, it)
            return bool(it)
        try:
            f.wait_for_user(url, done, 'KHÔNG THẤY SẢN PHẨM',
                            'Nếu web đòi xác thực / đăng nhập / bấm đồng ý thì làm trong cửa sổ Chrome. '
                            'Nếu trang thật sự trống thì bỏ qua.', timeout=int(self.ctx.cfg.get('empty_wait_s', 120)))
        except BlockedError:
            return soup_of(''), []
        return found['r']

    def pages(self, url) -> Iterator[PageResult]:
        page_no, seen_sets, visited = 1, [], set()
        current = url
        r = self.ctx.resume or {}
        if r.get('next') and r.get('page'):
            current, page_no = r['next'], int(r['page']) + 1
            self.ctx.log(f'  QUÉT TIẾP từ trang {page_no}: {current}')
        while current and current not in visited:
            visited.add(current)
            try:
                pg = self.fetch(current)
                if pg.status >= 400 and not pg.text:
                    raise RuntimeError(f'HTTP {pg.status}')
                soup, items = self.extract(pg.text, pg.final_url or current)
                if not items and page_no == 1:
                    soup, items = self.first_page_fallback(current)
            except StopRequested:
                return
            ids = tuple(sorted(p.url for p in items))
            if not items:
                if page_no == 1 and self.use_chrome:
                    raise RuntimeError('Chrome thường mở được trang nhưng không thấy sản phẩm. Đăng nhập web này trong Chrome, '
                                       'kiểm tra trang có hiện sản phẩm rồi chạy lại.')
                if page_no == 1:
                    raise RuntimeError('Không tìm thấy sản phẩm trên trang 1. Chạy tools/probe_url.bat để xem cấu trúc web.')
                break
            if ids in seen_sets:
                break
            seen_sets = (seen_sets + [ids])[-3:]
            self.details(items)
            nxt = next_page_url(soup, pg.final_url or current, self.ctx.cfg, page_no)
            yield PageResult(page_no, current, items, pg.status, next_url=nxt or '')
            if self.ctx.should_stop():
                break
            current, page_no = nxt, page_no + 1
            if page_no > int(self.ctx.cfg.get('max_pages', 500)):
                break


# ======================================================================= justdrops
class JustDropsAdapter(HtmlAdapter):
    LINK = r'/release/[^/]+/[^/]+/[A-Za-z0-9-]+/?$'

    def extract(self, html, page_url):
        soup = soup_of(html)
        link_re = re.compile(self.LINK)
        out = {}
        for a in soup.find_all('a', href=True):
            href = urljoin(page_url, a['href']).split('#')[0].split('?')[0]
            if not link_re.search(href):
                continue
            row = a.find_parent(['tr', 'li', 'article']) or card_container(a, link_re)
            text = row.get_text(' ', strip=True)
            style = href.rstrip('/').rsplit('/', 1)[-1].upper()
            img = row.find('img')
            name = a.get_text(' ', strip=True) or (img.get('alt') if img else '')
            if href in out:
                if len(name) > len(out[href].name):
                    out[href].name = name
                continue
            heading = row.find_previous(['h1', 'h2', 'h3', 'h4'])
            date_txt = text + ' ' + (heading.get_text(' ', strip=True) if heading else '')
            price, cur = find_price(text)
            p = Product(source=self.ctx.source, product_id=style, name=name, url=href,
                        handle=href.rstrip('/').rsplit('/', 2)[-2], style_code=style if re.search(r'\d', style) else '',
                        price=price, currency=cur or ('USD' if price != '' else ''),
                        release_date=parse_release_date(date_txt), images=[x for x in [img_src(img, page_url)] if x],
                        description=text[:500], method='JUSTDROPS HTML')
            out[href] = p
        items = [enrich(p) for p in out.values() if p.name]
        return soup, items


# ======================================================================= sneakerbardetroit.com
class SneakerBarDetroitAdapter(HtmlAdapter):
    """sneakerbardetroit.com/sneaker-release-dates (also /air-jordan-release-dates): one WordPress page,
    each release = <div class="one-half first"><a href=article><img></a></div> followed by
    <div class="one-half"><div class="release-box"><strong>Name</strong><br>Color: ..<br>Style Code: ..
    <br>Release Date: ..<br>Price: ..<br>Buy: <a>Store</a></div></div>. Article links have no /product/
    pattern, so the generic HTML adapter finds nothing."""

    FIELD = re.compile(r'^\s*(color|colou?rway|style code|sku|release date|price)\s*:\s*(.*)$', re.I)

    def extract(self, html, page_url):
        soup = soup_of(html)
        out = {}
        for box in soup.select('.release-box'):
            title = box.find(['strong', 'b', 'h3', 'h4'])
            name = title.get_text(' ', strip=True) if title else ''
            if not name or name.lower().startswith('buy'):
                continue
            fields = {}
            for line in box.get_text('\n', strip=True).split('\n'):
                m = self.FIELD.match(line)
                if m:
                    fields[m.group(1).lower()] = m.group(2).strip()
            half = box.find_parent('div', class_='one-half') or box
            pic = half.find_previous_sibling('div')
            if pic is None or 'first' not in (pic.get('class') or []):
                pic = None
            a = pic.find('a', href=True) if pic else None
            img = (pic or half).find('img')
            style = (fields.get('style code') or fields.get('sku') or '').upper()
            style = '' if style in ('TBA', 'N/A', '') else style
            url = urljoin(page_url, a['href']).split('#')[0] if a else \
                clean_url(page_url, drop=()) + '#' + (style or slug_id(name + fields.get('color', '')))
            date_txt = fields.get('release date', '')
            if not re.search(r'\d{1,2}', re.sub(r'20\d{2}', '', date_txt)):   # "2027" / "Holiday 2026"
                heading = box.find_previous('h2')                              # "December 2026 Sneaker ..."
                month = heading.get_text(' ', strip=True) if heading else ''
                release = date_txt
            else:
                month, release = '', parse_release_date(date_txt) or date_txt
            price, cur = find_price(fields.get('price', ''))
            buy = [f'{x.get_text(" ", strip=True)}: {x["href"]}' for x in box.find_all('a', href=True)]
            p = Product(source=self.ctx.source, product_id=style or stable_id(url), name=name, url=url,
                        handle=urlsplit(url).path.rstrip('/').rsplit('/', 1)[-1],
                        style_code=style, colorway=fields.get('color') or fields.get('colorway') or '',
                        price=price, currency=cur or ('USD' if price != '' else ''),
                        release_date=release or month.replace('Sneaker Release Dates', '').strip(),
                        images=[x for x in [img_src(img, page_url)] if x],
                        description=' | '.join(box.get_text('\n', strip=True).split('\n')
                                               + (['Buy ' + ', '.join(buy)] if buy else []))[:1000],
                        method='SBD RELEASE-BOX')
            if url in out:      # same article reused for two colorways -> keep both
                url = url + '#' + (style or slug_id(name + p.colorway))
                p.url = url
            out[url] = p
        return soup, [enrich(p) for p in out.values()]


# ======================================================================= Nike SNKRS launch
class NikeLaunchAdapter(HtmlAdapter):
    """nike.com/launch/upcoming: reads cards, clicks 'Load More' / scrolls; each batch = one page."""

    JS_CARDS = """() => {
      const out = [];
      document.querySelectorAll('a[href*="/launch/t/"]').forEach(a => {
        let card = a.closest('figure, article, li, [data-qa*="card"], div[class*="card"]') || a.parentElement;
        const img = (card && card.querySelector('img')) || a.querySelector('img');
        out.push({href: a.href, text: (a.innerText || '').trim(), label: a.getAttribute('aria-label') || '',
                  card: card ? (card.innerText || '').trim().slice(0, 600) : '',
                  img: img ? (img.currentSrc || img.src || img.getAttribute('data-src') || '') : '',
                  alt: img ? (img.alt || '') : ''});
      });
      return out;
    }"""

    def pages(self, url) -> Iterator[PageResult]:
        f = self.ctx.fetcher
        self.use_browser = True
        f.browser_get(url)
        page = f.tab('main')
        seen, page_no, stale = set(), 1, 0
        while True:
            cards = page.evaluate(self.JS_CARDS)
            new = []
            for c in cards:
                href = c['href'].split('?')[0].split('#')[0]
                if href in seen:
                    continue
                seen.add(href)
                new.append(self.card_product(c, href))
            new = [p for p in new if p.name]
            if new:
                self.details(new)
                yield PageResult(page_no, url + f'#batch{page_no}', new, 200, f'{len(seen)} SP đã thấy')
                page_no, stale = page_no + 1, 0
            else:
                stale += 1
            if self.ctx.should_stop() or stale >= 3:
                break
            if not self.load_more(page):
                stale += 1
                if stale >= 2:
                    break

    def load_more(self, page) -> bool:
        try:
            btn = page.locator('button:has-text("Load More"), a:has-text("Load More"), '
                               'button:has-text("Show More"), button:has-text("Xem thêm")').first
            if btn.count() and btn.is_visible():
                btn.scroll_into_view_if_needed()
                btn.click()
                page.wait_for_timeout(2500)
                return True
        except Exception:
            pass
        before = page.evaluate('document.body.scrollHeight')
        page.mouse.wheel(0, 6000)
        page.wait_for_timeout(2500)
        return page.evaluate('document.body.scrollHeight') > before

    def card_product(self, c, href) -> Product:
        lines = [x.strip() for x in (c['card'] or c['text']).split('\n') if x.strip()]
        name = c['label'] or c['alt'] or ' '.join(l for l in lines if not re.fullmatch(r'\w{3}\s*\d{1,2}|\d{1,2}\s*\w{3}', l))[:200]
        slug = href.rstrip('/').rsplit('/', 1)[-1]
        style = find_style_code(c['card'], c['text'], slug.upper().replace('-', ' '))
        price, cur = find_price(c['card'])
        date_text = ' '.join(lines[:3])
        m = re.search(r'\b(\d{1,2})\s*(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\w*', date_text, re.I)
        rel = parse_release_date(f'{m.group(2)} {m.group(1)}' if m else date_text)
        p = Product(source=self.ctx.source, product_id=style or slug, name=name, url=href, handle=slug,
                    brand='Nike', style_code=style, price=price, currency=cur, release_date=rel,
                    images=[c['img']] if c['img'] else [], method='NIKE LAUNCH CARD')
        return enrich(p)

    def details(self, products):
        if not self.ctx.cfg.get('details', True):
            return
        f = self.ctx.fetcher
        for p in products:
            if self.ctx.should_stop():
                break
            if p.style_code and p.price != '':
                continue
            try:
                pg = f.browser_get(p.url, tab='detail')
                fill_from_detail(p, pg.text, p.url)
                if p.style_code and p.product_id != p.style_code and not re.search(r'\d{3}-\d{3}', p.product_id):
                    p.product_id = p.style_code
            except BlockedError:
                raise
            except Exception as e:
                self.ctx.log(f'  Bỏ qua chi tiết {p.url}: {e}')
        f.tab('main').bring_to_front()


# ======================================================================= yupoo
class YupooAdapter(HtmlAdapter):
    """Yupoo shop (xxx.x.yupoo.com/albums?tab=gallery). One row per GROUP = albums with the exact
    same title (different colours). Representative = first album of the group in list order.
    Groups can span pages: the same group is re-saved (upsert) with the updated album count."""
    ALBUM_RE = re.compile(r'/albums/(\d+)')
    # 36-46, 36--46, 36~46, 36\uff0d46, 36\uff5e46, 36\u201446, 36\u4e0046, 36\u523046, 36\u81f346, 36\u7801-46\u7801
    SIZE_RE = re.compile(r'(?<!\d)([2-5]\d(?:\.5)?)\s*[\u7801\u78bc]?\s*'
                         r'[-~\u2013\u2014\u2015\uff0d\uff5e\u4e00\u5230\u81f3]+\s*([2-5]\d(?:\.5)?)(?!\d)')
    # size list: "40 40.5 41 42 ... 46", "28\uff0c29\uff0c30\uff0c31" (>= 3 sizes, ascending) -> first-last
    SIZE_LIST_RE = re.compile(r'(?<![\d.])[2-5]\d(?:\.5)?(?:[\s,\uff0c\u3001/]+[2-5]\d(?:\.5)?){2,}(?![\d.])')
    TOTAL_RE = re.compile(r'in total\s+(\d+)\s+pages|\u5171\s*(\d+)\s*\u9875', re.I)

    def __init__(self, ctx: Ctx):
        super().__init__(ctx)
        self.groups = {}          # title -> Product
        self.members = {}         # title -> [album ids]
        self._ai, self._img_session, self._album_ref = None, None, ''

    @staticmethod
    def size_from_title(title: str) -> str:
        m = YupooAdapter.SIZE_RE.search(title or '')
        if m:
            a, b = float(m.group(1)), float(m.group(2))
            if a < b:
                return f'{m.group(1)}-{m.group(2)}'
        for m in YupooAdapter.SIZE_LIST_RE.finditer(title or ''):
            nums = re.findall(r'\d+(?:\.5)?', m.group())
            vals = [float(x) for x in nums]
            if all(x < y for x, y in zip(vals, vals[1:])):
                return f'{nums[0]}-{nums[-1]}'
        return ''

    @staticmethod
    def group_id(title: str) -> str:
        return 'YPG-' + hashlib.md5(title.strip().encode('utf-8')).hexdigest()[:12]

    def page_url(self, url, n):
        s = urlsplit(url)
        q = [(k, v) for k, v in parse_qsl(s.query, keep_blank_values=True) if k != 'page']
        if s.path.rstrip('/').endswith('/albums') and not any(k == 'tab' for k, _ in q):
            q.append(('tab', 'gallery'))
        q.append(('page', str(n)))
        return urlunsplit((s.scheme or 'https', s.netloc, s.path, urlencode(q), ''))

    def albums(self, html, page_url):
        soup = soup_of(html)
        out = []
        for a in soup.select('a.album__main[href]'):
            href = a['href']
            m = self.ALBUM_RE.search(href)
            if not m:
                continue
            title_el = a.select_one('.album__title')
            title = (a.get('title') or (title_el.get_text(' ', strip=True) if title_el else '')).strip()
            img = a.select_one('img.album__img') or a.find('img')
            cover = img_src(img, page_url) if img else ''
            if not cover:
                ns = a.find('noscript')
                mm = re.search(r'src=["\']([^"\']+)', ns.decode_contents() if ns else '')
                cover = urljoin(page_url, mm.group(1)) if mm else ''
            num = a.select_one('.album__photonumber')
            out.append({'id': m.group(1), 'url': urljoin(page_url, href), 'title': title, 'cover': cover,
                        'photos': num.get_text(strip=True) if num else ''})
        tot = self.TOTAL_RE.search(soup.get_text(' ', strip=True))
        total = int(tot.group(1) or tot.group(2)) if tot else 0
        return out, total

    def album_description(self, url):
        try:
            pg = self.fetch(url)
        except (BlockedError, LoginRequiredError):
            raise
        except Exception as e:
            self.ctx.log(f'  Bỏ qua mô tả album {url}: {e}')
            return ''
        s = soup_of(pg.text).select_one('.showalbumheader__gallerysubtitle')
        return s.get_text('\n', strip=True) if s else ''

    def update_group(self, al):
        t = al['title'] or f"(không tên) {al['id']}"
        single = bool(self.ctx.cfg.get('split_if_no_size', True)) and not self.size_from_title(t)
        if single:      # generic name (no size) -> each album is its own row, nothing merged
            p = Product(self.ctx.source, 'YPA-' + al['id'], t, al['url'], handle=al['id'])
            p.image, p.method = al['cover'], 'YUPOO ALBUM'
            return p
        p = self.groups.get(t)
        if p is None:
            p = Product(self.ctx.source, self.group_id(t), t, al['url'], handle=al['id'])
            size = self.size_from_title(t)
            if size:
                p.variants = [Variant(variant_id=p.product_id + '-SIZE', size=size, size_type='RANGE (từ tên)')]
            p.method = 'YUPOO'
            self.groups[t] = p
            self.members[t] = []
        if al['id'] not in [x['id'] for x in self.members[t]]:
            self.members[t].append(al)
        mem = self.members[t]
        rep = self.representative(mem)
        if not p.image or p.handle != rep['id']:
            p.url, p.handle, p.image = rep['url'], rep['id'], rep['cover']
        rest = [x for x in mem if x['id'] != rep['id']]
        n = len(mem)
        label = f"{n} {'color' if n == 1 else 'colors'} / {n}色"
        p.colorway = label
        p.images = [x['cover'] for x in rest if x['cover']]
        p.tags = f'COLORS / 颜色: {n}' + ('\nOTHER ALBUMS / 其他相册:\n' + '\n'.join(x['url'] for x in rest)
                                          if rest else '')
        p.view_note = label
        return p

    @staticmethod
    def photo_count(al) -> int:
        m = re.search(r'\d+', al.get('photos') or '')
        return int(m.group()) if m else 0

    @classmethod
    def representative(cls, mem):
        """Most complete album = the one with the MOST photos; tie -> the one listed first."""
        best = mem[0]
        for x in mem[1:]:
            if cls.photo_count(x) > cls.photo_count(best):
                best = x
        return best

    # ------------------------------------------------ single album link (xxx.x.yupoo.com/albums/<id>)
    ALBUM_PATH_RE = re.compile(r'/albums/(\d+)/?$')

    @classmethod
    def album_id_of(cls, url) -> str:
        m = cls.ALBUM_PATH_RE.search(urlsplit(url).path)
        return m.group(1) if m else ''

    def album_page(self, html, page_url):
        """Title, cover, description, photo links and total photo pages of ONE album page."""
        soup = soup_of(html)
        t = soup.select_one('.showalbumheader__gallerytitle')
        title = ((t.get('data-name') or t.get_text(' ', strip=True)) if t else '').strip()
        if not title:
            og = soup.select_one('meta[property="og:title"]')
            title = (og.get('content') or '').split(' | ')[0].strip() if og else ''
        cov = soup.select_one('.showalbumheader__gallerycover img')
        cover = img_src(cov, page_url) if cov else ''
        if not cover:
            og = soup.select_one('meta[property="og:image"]')
            cover = urljoin(page_url, og.get('content') or '') if og and og.get('content') else ''
        d = soup.select_one('.showalbumheader__gallerysubtitle')
        desc = d.get_text('\n', strip=True) if d else ''
        photos, items = [], []
        for box in soup.select('.showalbum__children'):
            img = next((i for i in box.select('img') if not i.find_parent('noscript')), None)  # skip noscript copy
            if img is None:
                continue
            src = ''
            for k in ('data-origin-src', 'data-src', 'src'):
                v = (img.get(k) or '').strip()
                if v and not v.startswith('data:'):
                    src = urljoin(page_url, v).replace(' ', '%20')
                    break
            if not src or src in photos:
                continue
            photos.append(src)
            h = box.select_one('.image__decwrap h3')
            cap = ((h.get('title') or h.get_text(' ', strip=True)) if h else '') or img.get('alt') or ''
            pid = box.get('data-id') or ''
            if not pid:
                ch = box.select_one('[data-photoid]')
                pid = ch.get('data-photoid', '') if ch else ''
            small = (img.get('src') or '').strip()          # 500px thumbnail: what is sent to the AI
            thumb = urljoin(page_url, small) if small and not small.startswith('data:') else src
            items.append({'src': src, 'id': pid, 'cap': cap, 'thumb': thumb})
        tot = self.TOTAL_RE.search(soup.get_text(' ', strip=True))
        total = int(tot.group(1) or tot.group(2)) if tot else 0
        return {'title': title, 'cover': cover, 'desc': desc, 'photos': photos, 'items': items, 'total': total}

    # caption that is only a file name / camera number -> no colour information
    FILE_CAP_RE = re.compile(r'\.(jpe?g|png|gif|webp|heic|bmp|tiff?|mp4|mov)$|^[0-9a-f]{16,}$|'
                             r'^(img|dsc|dscn|image|wsxc|mmexport|wx_camera|微信图片)[\w\s()（）.-]*$', re.I)
    NUM_PREFIX_RE = re.compile(r'^\s*(?:-\s*\d{1,3}|\d{1,2}\s*[、.．)）:：])\s*')   # "-15黑粉", "3、红色"

    @classmethod
    def photo_caption(cls, cap: str) -> str:
        """Colour label of one photo ('黑粉36--46'), '' when the caption carries no colour."""
        c = re.sub(r'\s+', ' ', cap or '').strip()
        if not c:
            return ''
        if cls.FILE_CAP_RE.search(c):
            # file name that still names the colour: "017-8 橘 黄(1).jpg" -> "017-8 橘黄"
            stem = re.sub(r'\.\w{2,4}$', '', c)
            stem = re.sub(r'\s*[(（]\d+[)）]\s*$', '', stem).strip()
            if not re.search(r'[一-鿿]', stem) or re.match(r'^(微信图片|mmexport)', stem):
                return ''
            stem = re.sub(r'(?<=[一-鿿])\s+(?=[一-鿿])', '', stem)     # 橘 黄 -> 橘黄
            stem = re.sub(r'(?<=[\dA-Za-z])(?=[一-鿿])', ' ', stem)            # 017-2白色 -> 017-2 白色
            return stem.strip(' -_')
        c = cls.NUM_PREFIX_RE.sub('', c).strip(' -_')
        return c if re.search(r'[^\W\d_]', c) else ''     # needs a letter / CJK char, not just "-3"

    CODE_COLOUR_RE = re.compile(r'^([A-Za-z]{0,4}\d{2,}[-_]\d{1,3})\s+(\S.*)$')        # "017-8 橘黄"

    def photo_url(self, album_url, photo_id) -> str:
        """Yupoo photo page = <shop>/<photo id>?uid=1 (what the site shows when a photo is clicked)."""
        s = urlsplit(album_url)
        q = urlencode([(k, v) for k, v in parse_qsl(s.query, keep_blank_values=True) if k == 'uid'])
        return urlunsplit((s.scheme or 'https', s.netloc, f'/{photo_id}', q, '')) if photo_id else album_url

    # ------------------------------------------------ AI (OpenRouter), see crawler/ai.py
    def get_ai(self):
        if self._ai is None:
            a = self.ctx.ai
            if a == 'auto':
                import os
                from .ai import make_ai
                a = make_ai(self.ctx.cfg, os.path.dirname(os.path.dirname(os.path.abspath(__file__))), self.ctx.log)
            self._ai = a or False
        return self._ai or None

    def image_bytes(self, url) -> bytes:
        """Yupoo photos only load with the shop as Referer (direct links answer 567)."""
        import requests
        from .fetcher import UA
        if self._img_session is None:
            self._img_session = requests.Session()
        r = self._img_session.get(url, timeout=30, headers={'User-Agent': UA, 'Referer': self._album_ref})
        if r.status_code != 200 or not r.headers.get('content-type', '').startswith('image'):
            raise RuntimeError(f'Không tải được ảnh {url} (HTTP {r.status_code})')
        return r.content

    def album_products(self, url, aid, info, items):
        """Rows of one album, minus the shoes already kept from ANOTHER album of the same shop
        (same photos): those go to self.dups, noted on the kept row (crawler/shopdedupe.py)."""
        self._row_photos, self.dups = {}, []
        out = self._album_rows(url, aid, info, items)
        return self.shop_dedupe(out, aid)

    def shop_dedupe(self, out, aid):
        import os
        from . import shopdedupe
        if not out or not self.ctx.cfg.get('album_dedupe_shop', True) or os.environ.get('CRAWLER_NO_SHOP_DEDUPE'):
            return out
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        store = shopdedupe.ShopPhotos(shopdedupe.store_path(root, self.ctx.source))
        keep = []
        for p in out:
            its = self._row_photos.get(p.product_id, [])[:8]
            fps = [f for f in (self.photo_info(it)['fp'] for it in its) if f]
            hit = store.find(fps, aid) if fps else None
            if hit:
                orig, row, n = hit
                self.dups.append({'orig': orig, 'orig_url': row['url'], 'orig_name': row.get('name', ''),
                                  'dup_url': p.url, 'name': p.name, 'album': aid, 'same': n})
                store.add_dup(orig, p.url)
                continue
            old = store.dups_of(p.product_id)
            if old:
                p.tags = (p.tags + '\n' if p.tags else '') + '\n'.join('TRÙNG Ở ALBUM KHÁC: ' + u for u in old)
            keep.append((p, fps))
        store.set_album(aid, [(p.product_id, p.url, p.name, fps) for p, fps in keep])
        store.save()
        if self.dups:
            self.ctx.log(f'  Album {aid}: {len(self.dups)} đôi đã có ở album khác của shop -> không tạo dòng mới.')
        return [p for p, _ in keep]

    def _album_rows(self, url, aid, info, items):
        """1 row per colourway (1 shoe = 1 row, 1 photo): colour from the caption under the photos, and for
        photos without a caption the AI decides (when a key is set). The album link goes to COLLECTION URL."""
        title = info['title'] or f'(không tên) {aid}'
        s = urlsplit(url)
        q = urlencode([(k, v) for k, v in parse_qsl(s.query, keep_blank_values=True) if k != 'page'])
        album_url = urlunsplit((s.scheme or 'https', s.netloc, s.path, q, ''))
        self._album_ref, self._sigs = album_url, {}
        album_size = self.size_from_title(title) or self.size_from_title(info['desc'])   # "40 40.5 41 ... 46"
        split = bool(self.ctx.cfg.get('album_split_by_caption', True))
        all_imgs = bool(self.ctx.cfg.get('album_all_images', False))   # False: 1 photo per shoe (the 1st one)
        order = {it['src']: i for i, it in enumerate(items)}

        groups, other = {}, []
        for it in items:
            c = self.photo_caption(it['cap'])
            (groups.setdefault(c, []) if c else other).append(it)
        captioned = set(groups)

        ai, ai_names, desc_ai = (self.get_ai() if split else None), set(), {}
        units = None                  # same-shoe groups found from the photos themselves (no AI)
        if ai and other and (groups or len(other) > 1):
            try:
                self.ctx.log(f'  AI ({ai.model}): chia {len(other)} ảnh chưa ghi màu theo đôi / màu...')
                assign = ai.group_photos(title, {c: its[0]['thumb'] for c, its in groups.items()}, other,
                                         self.image_bytes)
                units = self.similar_groups(other, order)
                units, n_bad = self.apply_ai(units, assign, groups, captioned, ai_names)
                other = [it for g, _ in units for it in g]
                if n_bad:
                    self.ctx.log(f'  AI: bỏ {n_bad} lần chia không khớp ảnh (tách 1 đôi ra nhiều màu / ảnh không '
                                 'giống màu được gán) -> các ảnh đó giữ dòng riêng theo cách chia từ ảnh.')
            except PermissionError as e:          # wrong key / no credit: stop using AI for this job
                self.ctx.log(f'  {e}. Tắt AI cho lần quét này.')
                self._ai, ai, units = False, None, None
            except Exception as e:
                self.ctx.log(f'  AI lỗi, album này làm như không có AI: {e}')
                units = None
        if ai:
            try:
                desc_ai = ai.describe(title, list(groups), info['cover'] or (items[0]['thumb'] if items else ''),
                                      self.image_bytes)
            except PermissionError as e:
                self.ctx.log(f'  {e}. Tắt AI cho lần quét này.')
                self._ai = False
            except Exception as e:
                self.ctx.log(f'  AI không nhận ra hãng / model: {e}')
        brand, model = desc_ai.get('brand', ''), desc_ai.get('model', '')
        en = desc_ai.get('colours', {})

        def make(pid, cn, its, size, colour='', by_ai=False):
            # the shop's own captioned photo first (PRODUCT URL / image), then the photos AI added
            its = sorted(its, key=lambda x: (cn in captioned and self.photo_caption(x['cap']) != cn,
                                             order.get(x['src'], 0)))
            first = its[0] if its else None
            en_c = (en.get(cn) or en.get(colour) or '') if colour else ''
            label = ' '.join(x for x in (brand, model, en_c) if x)
            name = ' | '.join(x for x in (label, title, cn) if x)
            p = Product(self.ctx.source, pid, name, self.photo_url(url, first['id']) if first else album_url,
                        handle=(first['id'] if first else '') or aid)
            self._row_photos[pid] = its
            p.method, p.description, p.brand, p.model = 'YUPOO ALBUM', info['desc'], brand, model
            p.colorway = colour + (f' / {en_c}' if en_c else '')
            photos = [x['src'] for x in its] or [info['cover']]
            p.image, p.images, p.all_images = photos[0], (photos[1:] if all_imgs else []), all_imgs
            if size:
                p.variants = [Variant(variant_id=pid + '-SIZE', size=size, size_type='RANGE (từ tên)')]
            p.view_note = f'{len(its)} ảnh' + (' | màu do AI chia' if by_ai else '') + (' | hãng/model do AI' if label else '')
            notes = []
            if by_ai:
                notes.append(f'MÀU DO AI CHIA TỪ ẢNH ({ai.model if ai else "AI"}) - nên xem lại')
            if label:
                notes.append('HÃNG / MODEL / TÊN MÀU TIẾNG ANH DO AI ĐOÁN - nên xem lại')
            if len(its) > 1:
                notes.append(f'ĐÔI NÀY CÓ {len(its)} ẢNH TRONG ALBUM')
            p.tags = '\n'.join(notes)
            return p

        if not split:                 # sites.json "album_split_by_caption": false -> 1 row for the album
            return [make('YPA-' + aid, '', items, album_size)]

        def photo_key(it):
            return it['id'] or hashlib.md5(it['src'].encode()).hexdigest()[:8]

        out = []
        for cap, its in groups.items():
            colour = self.SIZE_RE.sub('', cap).strip(' -_:：,，') or cap
            code = ''
            m = self.CODE_COLOUR_RE.match(colour)
            if m:                     # "017-8 橘黄" -> style code 017-8, colour 橘黄
                code, colour = m.group(1), m.group(2).strip()
            if cap in ai_names:
                pid = f'YPA-{aid}-P{photo_key(min(its, key=lambda x: order.get(x["src"], 0)))}'
            else:
                pid = f'YPA-{aid}-' + hashlib.md5(cap.encode('utf-8')).hexdigest()[:8]
            p = make(pid, cap, its, self.size_from_title(cap) or album_size, colour, cap in ai_names)
            p.style_code = code or p.style_code
            out.append(p)
        # photos without any colour name (shop caption, file name or AI): 1 row per shoe, named after the
        # file. Photos of the same shoe are merged without AI (file name set, upload batch, photo colours).
        loose = units if units is not None else self.similar_groups(other, order)
        if captioned and loose and len(loose) == len(captioned) and all(len(g) >= 2 for g, _ in loose) \
                and self.look_like_named(loose, [groups[c][0] for c in captioned]):
            # as many unlabeled shoes as named colours AND each looks like one of them (zuji9777 250514138:
            # 14 colours + 14 x 6 DSC photos): they are the detail photos of those colours -> no extra rows.
            # (265083335: 8 named + 8 pairs of OTHER shoes, scores <= 0.45 -> the pairs keep their rows)
            n_extra = sum(len(g) for g, _ in loose)
            for p in out:
                p.tags = (p.tags + '\n' if p.tags else '') + (
                    f'ALBUM CÒN {n_extra} ẢNH CHI TIẾT KHÔNG GHI MÀU = {len(loose)} ĐÔI, ĐÚNG BẰNG SỐ MÀU '
                    'ĐÃ CÓ TÊN -> COI LÀ ẢNH CỦA CÁC MÀU NÀY, KHÔNG TẠO DÒNG RIÊNG')
            return out
        for its, how in loose:
            n = order.get(its[0]['src'], 0) + 1
            p = make(f'YPA-{aid}-P{photo_key(its[0])}', re.sub(r'\s+', ' ', its[0]['cap']).strip() or f'ẢNH {n}',
                     its, album_size)
            if len(its) > 1:
                p.view_note += f' | cùng đôi theo {how}'
                p.tags += f'\nCÙNG 1 ĐÔI THEO {how.upper()} (nên xem lại), KHÔNG GHI MÀU'
            else:
                p.tags = (p.tags + '\n' if p.tags else '') + f'ẢNH SỐ {n} TRONG ALBUM, KHÔNG GHI MÀU (tên = tên file)'
            out.append(p)
        return out

    def photo_info(self, it) -> dict:
        """{'sig': colour signature, 'fp': fingerprint} of a photo (small image, 1 download), cached per
        album scan; None values when it cannot load."""
        from . import imgsim
        cache = self.__dict__.setdefault('_sigs', {})
        u = it['thumb'] or it['src']
        if u not in cache:
            try:
                data = self.image_bytes(u)
                cache[u] = {'sig': imgsim.signature(data), 'fp': imgsim.fingerprint(data)}
            except Exception as e:
                self.ctx.log(f'  So ảnh lỗi: {e}')
                cache[u] = {'sig': None, 'fp': None}
        return cache[u]

    def photo_sig(self, it):
        return self.photo_info(it)['sig']

    NAMED_MIN = 0.55       # an unlabeled shoe "looks like" a named colour from this score

    def look_like_named(self, loose, named) -> bool:
        from . import imgsim
        refs = [s for s in (self.photo_sig(it) for it in named) if s]
        if not refs:
            return False
        for g, _ in loose:
            sigs = [s for s in (self.photo_sig(it) for it in g[:6]) if s]
            if not sigs or max(imgsim.score(a, b) for a in sigs for b in refs) < self.NAMED_MIN:
                return False
        return True

    AI_FIT_MIN = 0.5       # photos AI gives to a named colour must look like that colour's photos
    AI_JOIN_MIN = 0.5      # 2 groups AI gives the same NEW name must look like each other

    def best_score(self, a_its, b_its):
        from . import imgsim
        a = [s for s in (self.photo_sig(it) for it in a_its[:6]) if s]
        b = [s for s in (self.photo_sig(it) for it in b_its[:6]) if s]
        return max(imgsim.score(x, y) for x in a for y in b) if a and b else None

    def apply_ai(self, units, assign, groups, captioned, ai_names):
        """The AI answer checked against the photos, whatever way the shop lays out the album:
        a same-shoe group found from the photos (file name set, upload batch, camera numbers, colour
        pattern) is never split by AI; it goes to an AI colour only when its photos agree on it and look
        like that colour (zuji9777 265083335: AI gave the 2 photos of each 8853 shoe 2 different 017 colours).
        Returns (groups left without colour, number of AI answers refused); fills groups / ai_names."""
        checks = self.__dict__.setdefault('_ai_checks', [])
        keep, add, new, n_bad = [], [], {}, 0
        for g, how in units:
            votes = [assign.get(it['id']) or 'OTHER' for it in g]
            named = [v for v in votes if v != 'OTHER']
            if not named:
                keep.append((g, how))
                continue
            top = max(sorted(set(named)), key=named.count)
            ok = len(set(named)) == 1 or (len(g) >= 3 and named.count(top) * 3 >= len(named) * 2)
            why, sc = ('' if ok else 'tách 1 đôi ra nhiều màu'), None
            if ok and top in captioned:
                sc = self.best_score(g, groups[top])
                if sc is not None and sc < self.AI_FIT_MIN:
                    ok, why = False, 'không giống màu được gán'
            elif ok and top in new:
                sc = self.best_score(g, new[top])
                if sc is not None and sc < self.AI_JOIN_MIN:
                    ok, why = False, 'không giống đôi cùng tên'
            checks.append((top, [it['id'] for it in g], votes, sc, ok, why))
            if ok:
                add.append((top, g))
                if top not in captioned:
                    new.setdefault(top, []).extend(g)
            else:
                n_bad += 1
                keep.append((g, how))
        for name, g in add:
            groups.setdefault(name, []).extend(g)
            if name not in captioned:
                ai_names.add(name)
        return keep, n_bad

    def similar_groups(self, other, order) -> list:
        """Unlabeled photos -> [([photos of 1 shoe], how), ...] in album order (crawler/imgsim.py):
        1. same set key in the file name (wsxc<time>_<n>) = same shoe, wherever it is in the album;
        2. per upload batch (photo id goes up; drops at the next shoe): camera numbers (DSC_1972...),
           a clear 'k photos per shoe' colour pattern, or the whole batch when the album is made of batches;
        3. otherwise 1 photo per group."""
        pos = lambda it: order.get(it['src'], 0)
        other = sorted(other, key=pos)
        if not self.ctx.cfg.get('album_group_similar', True):
            return [([it], '') for it in other]
        from . import imgsim

        def idn(it):
            try:
                return int(it['id'])
            except (TypeError, ValueError):
                return None

        def same_batch(x, y):                 # y right after x in the album, uploaded right after it
            return pos(y) == pos(x) + 1 and idn(x) is not None and idn(y) is not None and idn(y) > idn(x)
        keys = imgsim.set_keys([it['cap'] for it in other])
        # 1-2 extra photos (hex / 微信图片) uploaded right after a set (or right before it) belong to that set;
        # a longer run without key (7 x IMG_3950...) is another shoe and is grouped below
        i = 0
        while i < len(other):
            if keys[i]:
                i += 1
                continue
            j = i
            while j + 1 < len(other) and not keys[j + 1] and same_batch(other[j], other[j + 1]):
                j += 1
            if j - i < 2:
                if i and keys[i - 1] and same_batch(other[i - 1], other[i]):
                    k = keys[i - 1]
                elif j + 1 < len(other) and keys[j + 1] and same_batch(other[j], other[j + 1]):
                    k = keys[j + 1]
                else:
                    k = ''
                for x in range(i, j + 1):
                    keys[x] = k
            i = j + 1
        found, by_key, rest = [], {}, []
        for it, k in zip(other, keys):
            if not k:
                rest.append(it)
            elif k in by_key:
                by_key[k][0].append(it)
            else:
                by_key[k] = ([it], 'tên file')
                found.append(by_key[k])

        runs = []
        for it in rest:                         # runs of photos that are next to each other in the album
            if runs and pos(it) == pos(runs[-1][-1]) + 1:
                runs[-1].append(it)
            else:
                runs.append([it])
        for run in runs:
            batches = [[run[i] for i in b] for b in (imgsim.upload_batches([it['id'] for it in run])
                                                     or [list(range(len(run)))])]
            by_batch = sum(len(b) >= 2 for b in batches) >= 2
            for batch in batches:
                cams = imgsim.camera_groups([it['cap'] for it in batch])
                if cams:
                    found += [([batch[i] for i in g], 'số ảnh máy chụp') for g in cams]
                    continue
                groups = None
                if len(batch) >= 4:       # split a batch that clearly holds k photos per shoe
                    groups = imgsim.block_groups([self.photo_sig(it) for it in batch], 0.15 if by_batch else 0.0)
                if groups:
                    found += [([batch[i] for i in g], 'màu ảnh') for g in groups]
                elif by_batch:
                    found.append((batch, 'đợt up ảnh'))
                else:
                    found += [([it], '') for it in batch]
        return sorted(found, key=lambda g: pos(g[0][0]))

    def album_pages(self, url, aid) -> Iterator[PageResult]:
        """Every photo page of ONE album, then: 1 product per colour caption (or 1 for the album).
        Decided after all photo pages are read, so a colour spread over 2 pages stays 1 product."""
        photos, items, seen, info0, last = [], [], set(), None, None
        maxp = int(self.ctx.cfg.get('max_pages', 500))
        n = 1
        while n <= maxp:
            cur = self.page_url(url, n)
            pg = self.fetch(cur)
            if pg.status >= 400 and not pg.text:
                raise RuntimeError(f'HTTP {pg.status}')
            info = self.album_page(pg.text, pg.final_url or cur)
            if n == 1 and not (info['title'] or info['photos']):
                found = {}

                def done(html, u):
                    i = self.album_page(html, u)
                    if i['title'] or i['photos']:
                        found['r'] = i
                    return bool(found)
                self.use_browser = True
                try:
                    self.ctx.fetcher.wait_for_user(
                        cur, done, 'KHÔNG ĐỌC ĐƯỢC ALBUM',
                        'Nếu Yupoo đòi xác thực / mật khẩu shop / bấm đồng ý thì làm trong cửa sổ Chrome.',
                        timeout=int(self.ctx.cfg.get('empty_wait_s', 180)))
                except BlockedError:
                    pass
                if not found:
                    raise RuntimeError('Không đọc được album (album bị xoá, cần mật khẩu hoặc bị chặn).')
                info = found['r']
            new = [it for it in info['items'] if it['src'] not in photos]
            key = tuple(info['photos'])
            if n > 1 and (not new or key in seen):
                break
            seen.add(key)
            photos += [it['src'] for it in new]
            items += new
            info0 = info0 or info
            last = (n, cur, pg.status)
            self.ctx.log(f'  Album {aid} trang ảnh {n}: +{len(new)} ảnh, tổng {len(photos)}')
            if self.ctx.should_stop() or not info['total'] or n >= info['total']:
                break
            n += 1
        if info0 is None:
            return
        prods = self.album_products(url, aid, info0, items)
        note = (f'album {aid}: {len(photos)} ảnh -> {len(prods)} SP'
                + (' (theo màu ghi dưới ảnh)' if len(prods) > 1 else ''))
        if self.dups:
            note += f' | {len(self.dups)} đôi trùng album khác (không tạo dòng)'
        yield PageResult(last[0], last[1], prods, last[2], note, dups=list(self.dups))

    def pages(self, url) -> Iterator[PageResult]:
        aid = self.album_id_of(url)
        if aid:
            yield from self.album_pages(url, aid)
            return
        n, total, seen_pages = 1, 0, set()
        maxp = int(self.ctx.cfg.get('max_pages', 500))
        while n <= maxp:
            cur = self.page_url(url, n)
            pg = self.fetch(cur)
            if pg.status >= 400 and not pg.text:
                raise RuntimeError(f'HTTP {pg.status}')
            items, t = self.albums(pg.text, pg.final_url or cur)
            if not items and n == 1:
                found = {}

                def done(html, u):
                    it, tt = self.albums(html, u)
                    if it:
                        found['r'] = (it, tt)
                    return bool(it)
                self.use_browser = True
                try:
                    self.ctx.fetcher.wait_for_user(
                        cur, done, 'KHÔNG THẤY ALBUM',
                        'Nếu Yupoo đòi xác thực / mật khẩu shop / bấm đồng ý thì làm trong cửa sổ Chrome.',
                        timeout=int(self.ctx.cfg.get('empty_wait_s', 180)))
                except BlockedError:
                    pass
                if not found:
                    raise RuntimeError('Không thấy album nào trên trang 1 (shop trống, cần mật khẩu hoặc bị chặn).')
                items, t = found['r']
            total = t or total
            if not items:
                break
            key = tuple(a['id'] for a in items)
            if key in seen_pages:
                break
            seen_pages.add(key)
            touched = {}
            for al in items:
                if self.ctx.should_stop():
                    break
                p = self.update_group(al)
                touched[p.product_id] = p
            if self.ctx.cfg.get('details', True):      # description of the CURRENT representative only
                for p in touched.values():
                    if self.ctx.should_stop():
                        break
                    if getattr(p, 'desc_of', None) != p.handle:
                        p.description, p.desc_of = self.album_description(p.url), p.handle
            yield PageResult(n, cur, list(touched.values()), pg.status,
                             f'{len(items)} album -> {len(touched)} nhóm')
            if self.ctx.should_stop() or (total and n >= total):
                break
            n += 1


# ======================================================================= tangma (photo albums)
class TangmaAdapter(HtmlAdapter):
    """tangma2088.com and sites built on the same template.

    Category page (categoryenen_<id>.html) -> cards of GROUPS (product_<id>_0.html, 1 group = 1 product)
    -> photos of the group (/upfile/product/...jpg, already the original file).
    Cards that point to another category are followed automatically (sub-categories).
    - 1 row per group, every photo link of the group (PRODUCT VIEW > IMAGE URL, 1 link per line).
    - Groups with the same name (ignoring spaces / case): only 1 is kept = the one with the MOST
      photos (tie -> the one listed first). The other links go to PRODUCT TAGS.
    - A photo link already taken by an earlier group is not repeated.
    - Saves after every group, so STOP keeps everything already read."""
    GROUP_RE = re.compile(r'product(?:en)?_(\d+)_(\d+)\.html', re.I)
    CAT_RE = re.compile(r'category(?:en)*_(\d+)\.html', re.I)
    SIZE_RE = re.compile(r'(?<![A-Za-z0-9])((?:\d?X{0,3}[SML]|XS|\d?XL|[2-6]XL)\s*[-~]\s*(?:\d?X{0,3}[SML]|\d?XL|[2-6]XL)|'
                         r'[2-5]\d(?:\.5)?\s*[-~]\s*[2-5]\d(?:\.5)?)(?![A-Za-z0-9])', re.I)
    CODE_RE = re.compile(r'^(?=.*\d)(?=.*[A-Za-z])[A-Za-z0-9._-]{4,}$')

    @staticmethod
    def name_key(name: str) -> str:
        return re.sub(r'\s+', ' ', name or '').strip().lower()

    @staticmethod
    def img_url(src: str, page_url: str) -> str:
        u = urlsplit(urljoin(page_url, src.strip()))
        path = quote(unquote(u.path), safe="/%()_-.~!*'")
        return urlunsplit((u.scheme or 'https', u.netloc, path, u.query, ''))

    @staticmethod
    def stem(url: str) -> str:
        """'.../Amiri S-3XL yktrK103 (1)_5745321.jpg' -> 'amiri s-3xl yktrk103 (1)' (same photo uploaded twice)."""
        name = unquote(urlsplit(url).path.rsplit('/', 1)[-1])
        name = re.sub(r'(_\d+)?\.\w+$', '', name)
        return re.sub(r'\s+', ' ', name).strip().lower()

    def pager_links(self, soup, page_url, pattern, same_id=''):
        out = []
        for a in soup.select('.pagebox a[href], .yahoo2 a[href], .pages a[href], .page a[href]'):
            href = a['href'].strip()
            if not href or href.startswith(('#', 'javascript')):
                continue
            u = urljoin(page_url, href)
            m = pattern.search(urlsplit(u).path)
            if m and (not same_id or m.group(1) == same_id):
                out.append(u)
        return out

    # ---------------------------------------------------------- category pages
    def listing(self, html, page_url):
        soup = soup_of(html)
        groups, subcats = [], []
        for box in soup.select('div.category_160'):
            a = box.select_one('.category_160_img a[href]') or box.select_one('a[href]')
            if not a:
                continue
            url = urljoin(page_url, a['href'])
            path = urlsplit(url).path
            name_a = box.select_one('a.brown_a') or a
            name = (name_a.get('title') or name_a.get_text(' ', strip=True) or a.get('title') or '').strip()
            txts = [t.get_text(' ', strip=True) for t in box.select('.category_160_txt')]
            date = next((t for t in txts if re.fullmatch(r'20\d{2}-\d{2}-\d{2}', t)), '')
            cnt = re.search(r'\((\d+)\)', txts[-1] if txts else '')
            img = box.find('img')
            cover = self.img_url(img.get('data-original') or img.get('src') or '', page_url) if img else ''
            m = self.GROUP_RE.search(path)
            if m:
                groups.append({'id': m.group(1), 'url': url, 'name': name, 'date': date,
                               'count': int(cnt.group(1)) if cnt else 0, 'cover': cover})
            elif self.CAT_RE.search(path):
                subcats.append(url)
        return soup, groups, subcats

    def collect_groups(self, url):
        """Read every listing page (pagination + sub-categories) before opening the groups,
        so duplicates are known in advance."""
        todo, seen, groups = [url], set(), []
        maxp = int(self.ctx.cfg.get('max_pages', 500))
        while todo and len(seen) < maxp:
            cur = todo.pop(0)
            key = clean_url(cur, drop=())
            if key in seen:
                continue
            seen.add(key)
            if self.ctx.should_stop():
                break
            pg = self.fetch(cur)
            soup, gs, subs = self.listing(pg.text, pg.final_url or cur)
            if not gs and not subs and len(seen) == 1:
                raise RuntimeError('Không thấy nhóm nào trên trang danh mục (trang trống, cần đăng nhập '
                                   'hoặc web đổi giao diện). Chạy tools/probe_url.bat rồi gửi kết quả.')
            groups += gs
            self.ctx.log(f'  Danh mục {cur}: {len(gs)} nhóm' + (f', {len(subs)} danh mục con' if subs else ''))
            todo += subs + self.pager_links(soup, pg.final_url or cur, self.CAT_RE)
        return groups

    @staticmethod
    def dedupe_groups(groups):
        """Same name -> keep the group with the most photos (tie: first listed). Same id -> once."""
        by_key, order = {}, []
        for g in groups:
            k = TangmaAdapter.name_key(g['name']) or 'id:' + g['id']
            if k not in by_key:
                by_key[k] = []
                order.append(k)
            if g['id'] not in [x['id'] for x in by_key[k]]:
                by_key[k].append(g)
        out = []
        for k in order:
            mem = by_key[k]
            best = mem[0]
            for x in mem[1:]:
                if x['count'] > best['count']:
                    best = x
            best = dict(best, dups=[x for x in mem if x is not best])
            out.append(best)
        return out

    # ---------------------------------------------------------- group pages
    def group_photos(self, html, page_url):
        soup = soup_of(html)
        imgs = []
        boxes = soup.select('div.product_160 img') or [i for i in soup.find_all('img')
                                                        if '/upfile/product/' in (i.get('data-original') or i.get('src') or '')]
        for img in boxes:
            src = img.get('data-original') or img.get('data-src') or img.get('src') or ''
            if src and not src.startswith('data:'):
                imgs.append(self.img_url(src, page_url))
        title = ''
        a = soup.select_one('div.product_160 a[title]')
        if a:
            title = re.sub(r'\s*\(\d+\)\s*$', '', a['title']).strip()
        return soup, imgs, title

    def read_group(self, g):
        urls, seen_pages, imgs, title = [g['url']], set(), [], ''
        while urls:
            cur = urls.pop(0)
            if cur in seen_pages:
                continue
            seen_pages.add(cur)
            pg = self.fetch(cur)
            soup, got, t = self.group_photos(pg.text, pg.final_url or cur)
            imgs += got
            title = title or t
            urls += [u for u in self.pager_links(soup, pg.final_url or cur, self.GROUP_RE, g['id'])
                     if u not in seen_pages]
        return imgs, title

    def make_product(self, g, imgs):
        name = re.sub(r'\s+', ' ', g['name']).strip() or f"(không tên) {g['id']}"
        p = Product(self.ctx.source, 'TM-' + g['id'], name, g['url'], handle=g['id'])
        p.image, p.images, p.all_images, p.method = imgs[0], imgs[1:], True, 'TANGMA'
        m = self.SIZE_RE.search(name)
        if m:
            size = re.sub(r'\s+', '', m.group(1)).upper()
            p.variants = [Variant(variant_id=p.product_id + '-SIZE', size=size, size_type='RANGE (từ tên)')]
            p.brand = name[:m.start()].strip(' -_') or ''
        last = name.split(' ')[-1]
        if len(name.split(' ')) > 1 and self.CODE_RE.match(last) and not (m and last.upper() in m.group(1).upper()):
            p.style_code = last
        tags = []
        if g.get('date'):
            tags.append(f"NGÀY ĐĂNG: {g['date']}")
        if g.get('dups'):
            tags.append('NHÓM TRÙNG TÊN (BỎ QUA):\n' + '\n'.join(x['url'] for x in g['dups']))
        p.tags = '\n'.join(tags)
        p.view_note = f'{len(imgs)} ảnh' + (f" | trùng tên: {len(g['dups'])} nhóm (đã bỏ)" if g.get('dups') else '')
        return enrich(p)

    def pages(self, url) -> Iterator[PageResult]:
        path = urlsplit(url).path
        gm = self.GROUP_RE.search(path)
        if gm:      # link of 1 group
            groups = [{'id': gm.group(1), 'url': url, 'name': '', 'date': '', 'count': 0, 'cover': '', 'dups': []}]
        else:
            raw = self.collect_groups(url)
            groups = self.dedupe_groups(raw)
            dropped = len(raw) - len(groups)
            self.ctx.log(f'  Tổng {len(raw)} nhóm' + (f', bỏ {dropped} nhóm trùng tên' if dropped else '')
                         + f' -> quét {len(groups)} nhóm.')
        seen_urls, failed, n = set(self.ctx.done_images), [], 0
        if self.ctx.done_ids:
            before = len(groups)
            groups = [g for g in groups if 'TM-' + g['id'] not in self.ctx.done_ids]
            self.ctx.log(f'  QUÉT TIẾP: bỏ qua {before - len(groups)} nhóm đã có, còn {len(groups)} nhóm mới / chưa quét.')
        # Save every few groups, not after each one: 1 save = ~8 Google Sheets calls and Google allows
        # ~60 writes / minute, so saving after every group (a few seconds each) hit the quota.
        every_n = max(1, int(self.ctx.cfg.get('save_every_groups', 5)))
        every_s = float(self.ctx.cfg.get('save_every_s', 20))
        buf, notes, last, batch_no, stopped = [], [], time.time(), 0, False
        for i, g in enumerate(groups, 1):
            if self.ctx.should_stop():
                stopped = True
                break
            try:
                imgs, title = self.read_group(g)
            except (BlockedError, LoginRequiredError):
                raise
            except Exception as e:
                failed.append(g['url'])
                self.ctx.log(f'  Nhóm {i}/{len(groups)} lỗi, bỏ qua: {g["name"]} ({e})')
                continue
            if not g['name']:
                g['name'] = title
            fresh, stems = [], set()
            for u in imgs:
                k, s = unquote(u).lower(), self.stem(u)
                if k in seen_urls or s in stems:
                    continue
                seen_urls.add(k)
                stems.add(s)
                fresh.append(u)
            if not fresh:
                self.ctx.log(f'  Nhóm {i}/{len(groups)}: {g["name"]}: không có ảnh mới (trống / trùng nhóm trước), bỏ qua.')
                continue
            n += 1
            p = self.make_product(g, fresh)
            note = f'nhóm {i}/{len(groups)}: {p.name} | {len(fresh)} ảnh' + \
                   (f' (bỏ {len(imgs) - len(fresh)} ảnh trùng)' if len(imgs) > len(fresh) else '')
            self.ctx.log('    ' + note)
            buf.append(p)
            notes.append(note)
            if len(buf) >= every_n or time.time() - last >= every_s:
                batch_no += 1
                yield PageResult(batch_no, buf[0].url, buf, 200, ' || '.join(notes)[:900])
                buf, notes, last = [], [], time.time()
        if buf:                      # also on STOP: what was read is saved
            batch_no += 1
            yield PageResult(batch_no, buf[0].url, buf, 200, ' || '.join(notes)[:900])
        if failed and not stopped:
            raise RuntimeError(f'{len(failed)} nhóm không tải được do lỗi mạng, chạy lại link để lấy nốt: '
                               + ' '.join(failed[:10]))


# ======================================================================= factory
def make_adapter(kind: str, ctx: Ctx):
    if kind == 'sihi':
        from .sihi import Adapter
        return Adapter(ctx)
    if kind == 'ali1688':
        from .ali1688 import Adapter
        return Adapter(ctx)
    if kind == 'taobao':
        from .taobao import TaobaoAdapter
        return TaobaoAdapter(ctx)
    return {'shopify': ShopifyAdapter, 'html': HtmlAdapter, 'justdrops': JustDropsAdapter,
            'sneakerbardetroit': SneakerBarDetroitAdapter, 'nike_launch': NikeLaunchAdapter, 'yupoo': YupooAdapter, 'tangma': TangmaAdapter}[kind](ctx)


def iter_pages(url: str, ctx: Ctx) -> Iterator[PageResult]:
    kind = ctx.cfg.get('type', 'auto')
    if kind == 'auto':
        kind = 'shopify' if '/collections/' in urlsplit(url).path else 'html'
        if kind == 'shopify':
            try:
                yield from ShopifyAdapter(ctx).pages(url)
                return
            except NotShopify as e:
                ctx.log(f'  Không phải Shopify ({e}); thử đọc HTML.')
                kind = 'html'
    yield from make_adapter(kind, ctx).pages(url)


# ======================================================================= probe
def probe(url: str, ctx: Ctx) -> str:
    """Human-readable report of a site's structure, to tune sites.json."""
    f = ctx.fetcher
    lines = [f'PROBE {url}']
    pg = f.http_get(url)
    lines.append(f'HTTP status: {pg.status} | final URL: {pg.final_url} | {len(pg.text)} bytes')
    if looks_like_challenge(pg.status, pg.text) or pg.status in (401, 403, 429) or ctx.cfg.get('browser'):
        lines.append('-> Dùng trình duyệt (bị chặn HTTP hoặc cấu hình browser=true)')
        pg = f.browser_get(url, ctx.cfg.get('wait_selector', ''))
        lines.append(f'Browser: final URL {pg.final_url} | {len(pg.text)} bytes')
    soup = soup_of(pg.text)
    lines.append('Title: ' + (soup.title.get_text(strip=True) if soup.title else ''))
    lines.append('Có ô mật khẩu (trang login?): ' + str(bool(soup.find('input', attrs={'type': 'password'}))))
    s = urlsplit(url)
    try:
        js = f.http_get(f'https://{s.netloc}/products.json?limit=1', accept='application/json')
        lines.append(f'Shopify products.json: HTTP {js.status} {"(CÓ)" if js.text.lstrip().startswith("{") else ""}')
    except Exception as e:
        lines.append(f'Shopify products.json: lỗi {e}')
    lines.append(f'JSON-LD Product: {len(jsonld_products(soup, url))}')
    pats = Counter()
    examples = {}
    for a in soup.find_all('a', href=True):
        href = urljoin(url, a['href'])
        if host_of(href) != host_of(url):
            continue
        pat = re.sub(r'\d+', '{n}', urlsplit(href).path)
        pat = re.sub(r'/[^/]{25,}', '/{slug}', pat)
        pats[pat] += 1
        examples.setdefault(pat, (href, a.get_text(' ', strip=True)[:60]))
    lines.append('\nMẪU LINK PHỔ BIẾN (pattern | số lần | ví dụ):')
    for pat, n in pats.most_common(25):
        ex = examples[pat]
        lines.append(f'  {n:4d}  {pat}  ->  {ex[0]}  [{ex[1]}]')
    lines.append('\nỨNG VIÊN TRANG SAU:')
    lines.append('  ' + (next_page_url(soup, url, {}, 1) or '(không thấy)'))
    for a in soup.find_all('a', href=True):
        t = a.get_text(' ', strip=True)
        if re.fullmatch(r'\d{1,3}', t or ''):
            lines.append(f'  số trang "{t}": {urljoin(url, a["href"])}')
    lines.append('\nSẢN PHẨM ĐỌC ĐƯỢC VỚI CẤU HÌNH HIỆN TẠI (10 đầu):')
    _, items = HtmlAdapter(ctx).extract(pg.text, url)
    lines.append(f'  Tổng: {len(items)}')
    for p in items[:10]:
        lines.append(f'  - {p.name[:70]} | {p.price} {p.currency} | {p.url}')
    blocks = repeated_blocks(soup, url, ctx.source)
    lines.append(f'\nKHỐI LẶP LẠI (dự phòng khi không có link /product/): {len(blocks)}')
    for p in blocks[:10]:
        lines.append(f'  - {p.name[:60]} | {p.style_code} | {p.release_date} | {p.price} {p.currency} | {p.url}')
    return '\n'.join(lines)
