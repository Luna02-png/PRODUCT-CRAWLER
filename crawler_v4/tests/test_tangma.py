"""Offline test for TangmaAdapter, on HTML built like the real tangma2088.com pages."""
import os, sys, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from crawler.adapters import TangmaAdapter, Ctx, iter_pages
from crawler.model import product_row, view_row
from crawler import worker as W

HOST = 'https://tangma2088.com/'
CAT = HOST + 'categoryenen_428880.html?path=0_1580_57358_428880'


def card(gid, name, n, date='2026-07-27'):
    return (f'<div class="category_160"><div class="category_160_txt">{date}</div>'
            f'<div class="category_160_img"><a title="{name}" href="product_{gid}_0.html?path=0_1580_57358_428880_{gid}">'
            f'<img width="160" height="120" data-original="/upfile/category/{gid}.jpg" class="lazyload" alt="{name}" /></a></div>'
            f'<div class="category_160_txt"><a href="product_{gid}_0.html?path=0_1580_57358_428880_{gid}" title="{name}" '
            f'class="brown_a">{name}</a> ({n}) &nbsp;  </a></p></div></div>')


def listing(cards, pager=''):
    return (f'<html><head><meta charset="gb2312"><title>x</title></head><body><div class="home_ul_img">{"".join(cards)}'
            f'</div><div class="pagebox"><div class="yahoo2">{pager}</div></div></body></html>')


def photo(name, i, pid):
    return (f'<div class="product_160"><div class="product_160_txt">2026-07-27</div><div class="product_160_img">'
            f'<a title="{name} ({i})" href="productinfo_{pid}.html?path=x"><img data-original="/upfile/product/202607/'
            f'{name} ({i})_{pid}.jpg" class="lazyload" alt="" /></a></div>'
            f'<div class="product_160_txt">ID:<a href="productinfo_{pid}.html">{pid}</a></div></div>')


def group_page(photos, pager=''):
    return (f'<html><body><div class="pagebox"><div class="yahoo2">{pager}</div></div>'
            f'<div class="home_ul_img">{"".join(photos)}</div></body></html>')


A = 'Amiri S-3XL yktrK103'
pages = {
    'categoryenen_428880.html?path=0_1580_57358_428880': listing(
        [card(436258, A, 3), card(433615, 'Amiri M-XXL sft730', 2), card(401, 'Amiri S-XL 19stxDK013', 1),
         card(402, 'Amiri S-XL  19stxDK013', 2)],
        pager='<a href="categoryenen_428880_2.html?path=0_1580_57358_428880">2</a>'),
    'categoryenen_428880_2.html?path=0_1580_57358_428880': listing([card(436258, A, 3), card(500, 'Empty one', 1)]),
    'product_436258_0.html?path=0_1580_57358_428880_436258': group_page(
        [photo(A, 1, 11), photo(A, 2, 12)], pager='<a href="product_436258_1.html?path=x">2</a><a href="#">next</a>'),
    'product_436258_1.html?path=x': group_page([photo(A, 3, 13), photo(A, 3, 19)]),   # (3) uploaded twice
    'product_433615_0.html?path=0_1580_57358_428880_433615': group_page(
        [photo('Amiri M-XXL sft730', 1, 21), photo(A, 1, 11)]),                         # 2nd = already taken
    'product_402_0.html?path=0_1580_57358_428880_402': group_page(
        [photo('Amiri S-XL 19stxDK013', 1, 41), photo('Amiri S-XL 19stxDK013', 2, 42)]),
    'product_500_0.html?path=0_1580_57358_428880_500': group_page([]),
}


class FakeFetcher:
    def __init__(self, pages): self.pages, self.calls = pages, []
    def http_get(self, url, accept='', delay=None, retries=2):
        self.calls.append(url)
        for k, v in self.pages.items():
            if url.endswith(k):
                return types.SimpleNamespace(status=200, text=v, final_url=url)
        raise RuntimeError('HTTP lỗi khi tải ' + url)


ff = FakeFetcher(pages)
logs = []
cfg = W.site_cfg(CAT, W.load_sites(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'sites.json')))
assert cfg['type'] == 'tangma' and cfg['source'] == 'TANGMA'
ctx = Ctx(ff, cfg, 'TANGMA', lambda: False, logs.append)
res = list(iter_pages(CAT, ctx))
prods = [p for r in res for p in r.products]
assert len(res) == 1, 'saved in 1 batch (<= 5 groups)'
names = [p.name for p in prods]
assert names == [A, 'Amiri M-XXL sft730', 'Amiri S-XL 19stxDK013'], names

# duplicate-name groups: only 402 (2 photos > 1) is opened, 401 never fetched
assert not any('product_401_' in c for c in ff.calls), ff.calls
assert prods[2].product_id == 'TM-402' and 'product_401_0.html' in prods[2].tags, prods[2].tags
assert 'trùng tên: 1 nhóm' in prods[2].view_note
# group listed on 2 category pages -> read once
assert sum('product_436258_0' in c for c in ff.calls) == 1

# group pagination followed, duplicate upload of (3) dropped, spaces encoded
p = prods[0]
allimg = [p.image] + p.images
assert len(allimg) == 3, allimg
assert allimg[0] == 'https://tangma2088.com/upfile/product/202607/Amiri%20S-3XL%20yktrK103%20(1)_11.jpg', allimg[0]
assert p.style_code == 'yktrK103' and p.brand == 'Amiri' and p.variants[0].size == 'S-3XL', (p.style_code, p.brand, p.variants)

# photo already taken by an earlier group is not repeated
assert [prods[1].image] + prods[1].images == ['https://tangma2088.com/upfile/product/202607/Amiri%20M-XXL%20sft730%20(1)_21.jpg']
assert prods[1].variants[0].size == 'M-XXL'

# empty group skipped, no product row
assert 'TM-500' not in [x.product_id for x in prods]

# rows: VIEW lists every link (1 per line), DATABASE keeps all extras
v = view_row(p, CAT, 'x', 'scan', 'now')[0]
assert v[10].split('\n') == allimg, v[10]
r = product_row(p, CAT, 'a', 'b', 'c')
assert r[18] == allimg[0] and r[19].split('\n') == allimg[1:]

# a group link alone works too
ff2 = FakeFetcher(pages)
one = list(iter_pages(HOST + 'product_402_0.html?path=0_1580_57358_428880_402', Ctx(ff2, cfg, 'TANGMA', lambda: False, print)))
assert one[0].products[0].name == 'Amiri S-XL 19stxDK013' and len(one[0].products[0].images) == 1

# network failure on one group: the others are still yielded, then the job ends PARTIAL
bad = dict(pages)
del bad['product_433615_0.html?path=0_1580_57358_428880_433615']
got = []
try:
    for r in iter_pages(CAT, Ctx(FakeFetcher(bad), cfg, 'TANGMA', lambda: False, lambda m: None)):
        got += [p.product_id for p in r.products]
    raise AssertionError('must raise at the end')
except RuntimeError as e:
    assert '1 nhóm không tải được' in str(e)
assert got == ['TM-436258', 'TM-402'], got

# encoding fix for gb2312 pages without a charset header
from crawler.fetcher import fix_encoding
html = '<html><head><meta http-equiv="Content-Type" content="text/html; charset=gb2312" /></head><body>产品分类</body></html>'
fake = types.SimpleNamespace(content=html.encode('gbk'), encoding='ISO-8859-1')
fix_encoding(fake)
assert fake.encoding == 'gb18030' and fake.content.decode(fake.encoding) == html

# batches: 1 group per save when save_every_groups=1; 2 per save when 2
for k, want in ((1, 3), (2, 2)):
    c2 = dict(cfg, save_every_groups=k)
    r2 = list(iter_pages(CAT, Ctx(FakeFetcher(pages), c2, 'TANGMA', lambda: False, lambda m: None)))
    assert len(r2) == want and sum(len(r.products) for r in r2) == 3, (k, [len(r.products) for r in r2])

# gspread rewrites the ranges in place: a retry must not send "'SHEET'!'SHEET'!A2"
from crawler import sheets as S
sent = []
class WS:
    title = 'PRODUCT DATABASE'
    calls = 0
    def batch_update(self, data, value_input_option='RAW'):
        for d in data:
            d['range'] = f"'{self.title}'!" + d['range']        # what gspread 6 does
        sent.append([d['range'] for d in data])
        WS.calls += 1
        if WS.calls == 1:
            raise Exception('APIError: [429]: Quota exceeded')
S.time.sleep = lambda s: None
t = S.Table.__new__(S.Table)
t.ws, t.header, t.key_cols, t.width = WS(), ['A', 'B'], [0], 2
t.rows, t.index, t.dirty, t.new_from = [['1', 'x']], {'1': 0}, {0}, 1
t.flush()
assert sent[-1] == ["'PRODUCT DATABASE'!A2:B2"], sent

print('OK tangma:', len(prods), 'nhóm')
