"""Product model, field enrichment from public text, and sheet row builders.

Only fills a field when the value is present in the scraped data or can be read
directly from the product title/SKU. Nothing is invented: empty stays empty and the
missing fields are listed in DATA COMPLETENESS STATUS.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import datetime, date
from typing import Optional
from urllib.parse import urlsplit

# ----------------------------------------------------------------- headers
PRODUCTS_HDR = ['SOURCE', 'PRODUCT ID', 'PRODUCT NAME', 'PRODUCT URL', 'PRODUCT HANDLE', 'COLLECTIONS',
                'BRAND', 'MODEL', 'SERIES', 'STYLE CODE', 'COLORWAY', 'GENDER', 'PRODUCT CATEGORY',
                'RELEASE DATE', 'DISPLAY PRICE', 'COMPARE AT PRICE', 'CURRENCY', 'DESCRIPTION', 'IMAGE URL',
                'ADDITIONAL IMAGE URLS', 'PRODUCT TAGS', 'WEBSITE PRODUCT STATUS', 'FIRST SEEN',
                'LAST VERIFIED', 'LAST SCAN ID', 'DATA COMPLETENESS STATUS','SALES TEXT','SHOP NAME','SHOP URL','PRICE TIERS','TIER STATUS']
VARIANTS_HDR = ['SOURCE', 'PRODUCT ID', 'VARIANT ID', 'PRODUCT NAME', 'STYLE CODE', 'VARIANT SKU',
                'SIZE SYSTEM', 'SIZE TYPE', 'SIZE', 'COLOR', 'VARIANT PRICE', 'COMPARE AT PRICE', 'CURRENCY',
                'AVAILABILITY', 'INVENTORY QUANTITY', 'VARIANT URL', 'LAST VERIFIED', 'SCAN ID', 'DATA STATUS']
MEMBERS_HDR = ['SOURCE', 'COLLECTION URL', 'PRODUCT ID', 'PRODUCT NAME', 'FIRST SEEN', 'LAST SEEN',
               'MEMBERSHIP STATUS', 'SCAN ID']
CHANGES_HDR = ['SOURCE', 'COLLECTION URL', 'PRODUCT ID', 'PRODUCT NAME', 'OLD VALUE', 'NEW VALUE',
               'PREVIOUS SNAPSHOT DATE', 'CURRENT SNAPSHOT DATE', 'CHANGE TYPE', 'VERIFICATION STATUS', 'SCAN ID']
LOG_HDR = ['TIMESTAMP', 'JOB ID', 'SOURCE', 'COLLECTION URL', 'MODULE', 'ACTION', 'STATUS', 'HTTP STATUS',
           'PAGE', 'PROCESSED COUNT', 'DURATION MS', 'MESSAGE']
VIEW_HDR = ['SOURCE', 'COLLECTION URL', 'PRODUCT NAME', 'PRODUCT URL', 'PRODUCT ID', 'STYLE CODE',
            'DISPLAY PRICE', 'CURRENCY', 'SIZE', 'VARIANT SKU', 'IMAGE URL', 'DATA STATUS', 'SCAN ID',
            'LAST VERIFIED','SALES TEXT','SHOP NAME','SHOP URL','PRICE TIERS','TIER STATUS']
QUEUE_HDR = ['JOB ID', 'BATCH ID', 'SOURCE', 'COLLECTION URL', 'CONTROL ROW', 'STATUS', 'CREATED AT',
             'STARTED AT', 'FINISHED AT', 'PRODUCT COUNT', 'ERROR MESSAGE', 'MODE','PAGE RANGE']

DESC_MAX = 2000          # keep Sheets cells small (hard limit is 50 000 chars)
MAX_EXTRA_IMAGES = 15
MAX_ALBUM_IMAGES = 300   # ~100 chars per link -> far below the 50 000-char cell limit


@dataclass
class Variant:
    variant_id: str = ''
    sku: str = ''
    size: str = ''
    size_system: str = ''
    size_type: str = ''
    color: str = ''
    price: object = ''
    compare_at: object = ''
    currency: str = ''
    available: Optional[bool] = None
    inventory: object = ''
    url: str = ''


@dataclass
class Product:
    source: str
    product_id: str
    name: str
    url: str
    handle: str = ''
    brand: str = ''
    model: str = ''
    series: str = ''
    style_code: str = ''
    colorway: str = ''
    gender: str = ''
    category: str = ''
    release_date: str = ''
    price: object = ''
    compare_at: object = ''
    currency: str = ''
    description: str = ''
    image: str = ''
    images: list = field(default_factory=list)
    tags: str = ''
    status: str = ''
    variants: list = field(default_factory=list)
    view_note: str = ''       # short note shown first in PRODUCT VIEW > DATA STATUS
    method: str = ''          # how it was extracted, for the log/completeness
    tiers: str = ''
    tier_status: str = ''
    sales_text: str = ''
    shop_name: str = ''
    shop_url: str = ''
    all_images: bool = False  # image albums (tangma): keep every image link, PRODUCT VIEW lists them all


# ----------------------------------------------------------------- helpers
def now_str(tz) -> str:
    return datetime.now(tz).strftime('%Y-%m-%d %H:%M:%S')


def stable_id(url: str) -> str:
    """Stable ID for sites without a numeric product id: last useful URL path part."""
    parts = urlsplit(url)
    path = parts.path.rstrip('/')
    slug = path.rsplit('/', 1)[-1] if path else ''
    slug = re.sub(r'\.(html?|php|aspx?)$', '', slug, flags=re.I)
    if slug and len(slug) <= 120:
        q = parts.query
        return slug + ('-' + hashlib.md5(q.encode()).hexdigest()[:6] if q and len(slug) < 6 else '')
    return hashlib.md5(url.encode()).hexdigest()[:16]


def to_number(x):
    if x is None or x == '':
        return ''
    if isinstance(x, (int, float)):
        return x
    s = str(x).strip().replace('\xa0', ' ')
    m = re.search(r'-?\d[\d.,]*', s)
    if not m:
        return ''
    num = m.group(0)
    # 1.234,56 -> 1234.56 ; 1,234.56 -> 1234.56 ; 1,234 -> 1234
    if ',' in num and '.' in num:
        num = num.replace('.', '').replace(',', '.') if num.rfind(',') > num.rfind('.') else num.replace(',', '')
    elif num.count('.') > 1:
        num = num.replace('.', '')
    elif ',' in num:
        head, _, tail = num.rpartition(',')
        num = head.replace(',', '') + ('.' + tail if len(tail) <= 2 else tail)
    try:
        v = float(num)
        return int(v) if v.is_integer() else v
    except ValueError:
        return ''


CURRENCY_SYMBOLS = [('US$', 'USD'), ('$', 'USD'), ('€', 'EUR'), ('£', 'GBP'), ('¥', 'CNY'), ('￥', 'CNY'),
                    ('₫', 'VND'), ('đ', 'VND'), ('HK$', 'HKD'), ('S$', 'SGD'), ('A$', 'AUD'), ('C$', 'CAD')]
PRICE_RE = re.compile(
    r'(?:(US\$|HK\$|S\$|A\$|C\$|\$|€|£|¥|￥|₫|USD|EUR|GBP|CNY|RMB|VND|HKD)\s?(\d[\d.,]*))|'
    r'(?:(\d[\d.,]*)\s?(₫|đ|VND|USD|EUR|CNY|RMB|元))', re.I)


def find_price(text: str):
    """Return (number, currency) for the first price-looking token, or ('', '')."""
    if not text:
        return '', ''
    m = PRICE_RE.search(text)
    if not m:
        return '', ''
    sym = m.group(1) or m.group(4) or ''
    raw = m.group(2) or m.group(3)
    s = sym.upper()
    if s in ('₫', 'Đ', 'VND') and re.fullmatch(r'\d{1,3}([.,]\d{3})+', raw):
        raw = re.sub(r'[.,]', '', raw)   # VND has no decimals: 1.250.000 / 250.000
    val = to_number(raw)
    cur = {'RMB': 'CNY', '元': 'CNY', 'Đ': 'VND'}.get(s, s if len(s) == 3 else '')
    if not cur:
        cur = next((c for sy, c in CURRENCY_SYMBOLS if sy.upper() == s), '')
    return val, cur


STYLE_PATTERNS = [
    re.compile(r'\b([A-Z]{1,3}\d{3,5}-\d{3})\b'),          # Nike/Jordan e.g. IZ1800-200, DV0833-104
    re.compile(r'\b(\d{6}-\d{3})\b'),                       # older Nike 555088-134
    re.compile(r'\b([A-Z]{2}\d{4})\b(?=[^A-Za-z0-9]|$)'),   # adidas e.g. IE3438 (only from SKU, see below)
]


def find_style_code(*texts, allow_short=False) -> str:
    for t in texts:
        if not t:
            continue
        t = str(t).upper()
        for i, pat in enumerate(STYLE_PATTERNS):
            if i == 2 and not allow_short:
                continue
            m = pat.search(t)
            if m:
                return m.group(1)
    return ''


GENDER_RULES = [
    (re.compile(r"\b(women'?s|wmns|womens|nữ)\b", re.I), 'WOMEN'),
    (re.compile(r"\b(big kids'?|grade school|\(gs\)|\bgs\b)", re.I), 'KIDS (GS)'),
    (re.compile(r"\b(little kids'?|pre-?school|\(ps\))", re.I), 'KIDS (PS)'),
    (re.compile(r"\b(toddler|baby|infant|\(td\))", re.I), 'TODDLER'),
    (re.compile(r"\b(men'?s|nam)\b", re.I), 'MEN'),
    (re.compile(r"\bunisex\b", re.I), 'UNISEX'),
]
SERIES_WORDS = ['Air Jordan', 'Jordan', 'Dunk', 'Air Force 1', 'Air Max', 'Kobe', 'LeBron', 'KD', 'Ja',
                'Sabrina', 'Vomero', 'Pegasus', 'Alphafly', 'Vaporfly', 'Blazer', 'Cortez', 'Air Rift',
                'Yeezy', 'Samba', 'Gazelle', 'Campus', 'Superstar', 'Forum', 'Ultraboost', 'Spezial',
                'New Balance', '9060', '550', '530', '2002R', '1906R', 'Gel-Kayano', 'Gel-1130', 'Gel-NYC',
                'Chuck Taylor', 'Chuck 70', 'Old Skool', 'Speedcat', 'Palermo', 'Mind 002', 'Air Bakin']
BRAND_WORDS = ['Nike', 'Jordan', 'adidas', 'New Balance', 'ASICS', 'Puma', 'Converse', 'Vans', 'Reebok',
               'Salomon', 'On', 'Hoka', 'Onitsuka Tiger', 'Li-Ning', 'Anta', 'Under Armour', 'Mizuno']


def enrich(p: Product) -> Product:
    """Fill style code / gender / colorway / series / model when readable from the title or SKU."""
    title = p.name or ''
    if not p.style_code:
        skus = ' '.join(v.sku for v in p.variants if v.sku)
        p.style_code = (find_style_code(title, p.handle.replace('-', ' ').upper() if p.handle else '')
                        or find_style_code(skus, allow_short=True)
                        or find_style_code(p.url))
    if not p.gender:
        for pat, g in GENDER_RULES:
            if pat.search(title) or (p.tags and pat.search(p.tags)):
                p.gender = g
                break
    if not p.colorway:
        m = re.search(r"[\"“'‘]([^\"”'’]{3,60})[\"”'’]\s*$", title) or re.search(r"[\"“‘]([^\"”’]{3,60})[\"”’]", title)
        if m:
            p.colorway = m.group(1).strip()
    if not p.brand:
        low = title.lower()
        p.brand = next((b for b in BRAND_WORDS if re.search(r'\b' + re.escape(b.lower()) + r'\b', low)), '')
    if not p.series:
        low = title.lower()
        p.series = next((s for s in SERIES_WORDS if re.search(r'\b' + re.escape(s.lower()) + r'\b', low)), '')
    if not p.model and title:
        m = title
        if p.colorway:
            m = re.sub(r"\s*[\"“'‘]" + re.escape(p.colorway) + r"[\"”'’]\s*", ' ', m)
        if p.style_code:
            m = m.replace(p.style_code, ' ')
        m = re.sub(r"\b(women'?s|men'?s|big kids'?|little kids'?|wmns)\b", ' ', m, flags=re.I)
        m = re.sub(r'\s{2,}', ' ', m).strip(' -|/')
        p.model = m[:150]
    if p.price == '' and p.variants:
        prices = [v.price for v in p.variants if isinstance(v.price, (int, float))]
        if prices:
            p.price = min(prices)
    if p.compare_at == '' and p.variants:
        cps = [v.compare_at for v in p.variants if isinstance(v.compare_at, (int, float)) and v.compare_at]
        if cps:
            p.compare_at = max(cps)
    if not p.image and p.images:
        p.image = p.images[0]
    for v in p.variants:
        if not v.currency:
            v.currency = p.currency
        if v.size and not v.size_system:
            m = re.search(r'\b(US|EU|UK|CM|JP|KR|VN)\b', v.size, re.I)
            if m:
                v.size_system = m.group(1).upper()
        if v.size and not v.size_type:
            m = re.search(r"\b(M|W|GS|PS|TD|Men'?s|Women'?s|Y|C)\b", v.size)
            if m:
                v.size_type = m.group(1).upper()
    return p


def completeness(p: Product) -> str:
    missing = []
    for label, val in [('STYLE CODE', p.style_code), ('PRICE', p.price), ('CURRENCY', p.currency),
                       ('IMAGE', p.image), ('SIZE', [v for v in p.variants if v.size])]:
        if val in ('', None, []):
            missing.append(label)
    return 'COMPLETE' if not missing else 'MISSING: ' + ', '.join(missing)


# ----------------------------------------------------------------- row builders
def product_row(p: Product, collections: str, first_seen: str, when: str, scan_id: str) -> list:
    extra = [u for u in p.images if u and u != p.image][:MAX_ALBUM_IMAGES if p.all_images else MAX_EXTRA_IMAGES]
    return [p.source, p.product_id, p.name, p.url, p.handle, collections, p.brand, p.model, p.series,
            p.style_code, p.colorway, p.gender, p.category, p.release_date, p.price, p.compare_at,
            p.currency, (p.description or '')[:DESC_MAX], p.image, '\n'.join(extra), p.tags, p.status,
            first_seen, when, scan_id, completeness(p)] + ([p.sales_text, p.shop_name, p.shop_url] if p.source == 'TAOBAO' else [p.sales_text,p.shop_name,p.shop_url,p.tiers,p.tier_status] if p.source in ('1688','SIHI') else [])


def variant_rows(p: Product, when: str, scan_id: str) -> list:
    rows = []
    for v in p.variants:
        if not v.variant_id:
            continue
        avail = '' if v.available is None else ('AVAILABLE' if v.available else 'UNAVAILABLE')
        status = 'OK' if v.size else 'SIZE NOT IDENTIFIED'
        rows.append([p.source, p.product_id, v.variant_id, p.name, p.style_code, v.sku, v.size_system,
                     v.size_type, v.size, v.color, v.price, v.compare_at, v.currency or p.currency, avail,
                     v.inventory, v.url, when, scan_id, status])
    return rows


def view_row(p: Product, collection_url: str, data_status: str, scan_id: str, when: str,
             one_row_per_size: bool = False) -> list:
    image = p.image
    if p.all_images:
        image = '\n'.join(dict.fromkeys([u for u in [p.image] + p.images if u][:MAX_ALBUM_IMAGES + 1]))
    base = lambda size, sku, price: [p.source, collection_url, p.name, p.url, p.product_id, p.style_code,
                                     price, p.currency, size, sku, image, data_status, scan_id, when] + ([p.sales_text, p.shop_name, p.shop_url] if p.source == 'TAOBAO' else [p.sales_text,p.shop_name,p.shop_url,p.tiers,p.tier_status] if p.source in ('1688','SIHI') else [])
    if one_row_per_size and p.variants:
        return [base(v.size, v.sku, v.price if v.price != '' else p.price) for v in p.variants]
    sizes = [v.size + ('' if v.available is not False else ' (hết)') for v in p.variants if v.size]
    skus = sorted({v.sku for v in p.variants if v.sku})
    return [base(', '.join(sizes), ', '.join(skus)[:2000], p.price)]


def parse_release_date(text: str, today: Optional[date] = None) -> str:
    """'Nov 11, 2026' / '2026-11-11' / '11/11/2026' / 'Nov 11' (year inferred: nearest upcoming)."""
    if not text:
        return ''
    today = today or date.today()
    t = text.strip()
    m = re.search(r'(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})', t)
    if m:
        return f'{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}'
    months = {m: i for i, m in enumerate(['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep',
                                          'oct', 'nov', 'dec'], 1)}
    m = re.search(r'\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?'
                  r'(?:,?\s*(20\d{2}))?', t, re.I)
    if m:
        mon, day = months[m.group(1).lower()], int(m.group(2))
        year = int(m.group(3)) if m.group(3) else today.year
        if not m.group(3) and (mon < today.month - 2):
            year += 1
        try:
            return date(year, mon, day).isoformat()
        except ValueError:
            return ''
    m = re.search(r'\b(\d{1,2})/(\d{1,2})/(20\d{2})\b', t)
    if m:
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        mon, day = (a, b) if a <= 12 else (b, a)
        try:
            return date(y, mon, day).isoformat()
        except ValueError:
            return ''
    return ''
