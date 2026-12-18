import os, sys, json, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from crawler.model import find_price, parse_release_date, find_style_code, Product, Variant, enrich, view_row
from crawler.adapters import (ShopifyAdapter, JustDropsAdapter, HtmlAdapter, Ctx, next_page_url, soup_of,
                              clean_url, iter_pages, PageResult)
from crawler.sheets import Table, col_letter
from crawler import worker as W
from datetime import date

# ---------------- helpers
assert find_price('$235') == (235, 'USD'), find_price('$235')
assert find_price('Giá 1.250.000₫') == (1250000, 'VND'), find_price('Giá 1.250.000₫')
assert find_price('¥ 368.00') == (368, 'CNY'), find_price('¥ 368.00')
assert find_price('USD 1,299.99')[0] == 1299.99
assert parse_release_date('Nov 11, 2026') == '2026-11-11'
assert parse_release_date('Jan 7', today=date(2026, 11, 11)) == '2027-01-07'
assert find_style_code("Women's Air Jordan 11 Retro 'Magic Ball' IZ1800-200") == 'IZ1800-200'
assert clean_url('https://dopekicksworld.com/collections/nike-ja-2?page=1&utm_source=chatgpt.com') == \
    'https://dopekicksworld.com/collections/nike-ja-2'
p = enrich(Product('X', '1', "Women's Air Jordan 11 Retro \"Magic Ball\"", 'u'))
assert p.gender == 'WOMEN' and p.colorway == 'Magic Ball' and p.series == 'Air Jordan', (p.gender, p.colorway, p.series)

# ---------------- Shopify
class FakeFetcher:
    def __init__(self, pages): self.pages = pages; self.calls = []
    def http_get(self, url, accept='', delay=None, retries=2):
        self.calls.append(url)
        for k, v in self.pages.items():
            if k in url:
                return types.SimpleNamespace(status=200, text=v, final_url=url)
        return types.SimpleNamespace(status=404, text='', final_url=url)

def shop_product(i):
    return {'id': 1000 + i, 'title': f'Nike Ja 2 "Color {i}" FD7328-{100 + i}', 'handle': f'ja-2-{i}', 'vendor': 'Nike',
            'product_type': 'Shoes', 'tags': ['ja', 'basketball'], 'body_html': '<p>Hi</p>',
            'images': [{'src': f'https://img/{i}.jpg'}, {'src': f'https://img/{i}b.jpg'}],
            'options': [{'name': 'Size', 'position': 1, 'values': ['8', '9']}],
            'variants': [{'id': 5000 + i * 10 + s, 'sku': f'FD7328-{100 + i}-{s}', 'option1': str(8 + s), 'price': '120.00',
                          'compare_at_price': None, 'available': s == 0} for s in range(2)]}

page1 = json.dumps({'products': [shop_product(i) for i in range(250)]})
page2 = json.dumps({'products': [shop_product(i) for i in range(250, 260)]})
ff = FakeFetcher({'page=1': page1, 'page=2': page2, 'cart.js': json.dumps({'currency': 'USD'})})
ctx = Ctx(ff, {'type': 'shopify'}, 'DOPE', lambda: False, lambda m: None)
res = list(iter_pages('https://dopekicksworld.com/collections/nike-ja-2?page=1&utm_source=x', ctx))
assert [r.page_no for r in res] == [1, 2] and len(res[1].products) == 10
sp = res[0].products[3]
assert sp.style_code == 'FD7328-103' and sp.currency == 'USD' and sp.price == 120 and sp.variants[0].size == '8'
assert sp.status == 'IN STOCK' and sp.url == 'https://dopekicksworld.com/products/ja-2-3'
# stop after first page
stops = iter([False, True, True])
ctx2 = Ctx(FakeFetcher({'page=1': page1, 'page=2': page2}), {'type': 'shopify'}, 'DOPE', lambda: True, lambda m: None)
assert len(list(iter_pages('https://dopekicksworld.com/collections/nike-ja-2', ctx2))) == 1

# ---------------- justdrops
jd = '''<html><body><h3>Tuesday, Nov 11, 2026</h3><table>
<tr><td><img src="/img/a.jpg" alt="Women's Air Jordan 11 Retro Magic Ball"></td>
<td><a href="/release/nike/air-jordan-11-magic-ball/IZ1800-200">Women's Air Jordan 11 Retro "Magic Ball"</a></td><td>$235</td><td>10:00 AM ET</td></tr>
<tr><td><a href="/release/nike/nike-apex/IU2397-001">Nike Apex</a></td><td>$360</td><td>Jan 7, 2027</td></tr>
</table></body></html>'''
ctx = Ctx(None, {}, 'JUSTDROPS', lambda: False, print)
_, items = JustDropsAdapter(ctx).extract(jd, 'https://justdrops.com/snkrs')
assert len(items) == 2, items
a = {p.style_code: p for p in items}
assert a['IZ1800-200'].price == 235 and a['IZ1800-200'].release_date == '2026-11-11', a['IZ1800-200']
assert a['IU2397-001'].release_date == '2027-01-07' and a['IZ1800-200'].image.endswith('/img/a.jpg')

# ---------------- generic html + next page
gh = '''<html><body><div class="grid">
<div class="item"><a href="/goods/12345.html"><img data-src="/p/1.jpg" alt="AJ1 Chicago"></a><a href="/goods/12345.html">Air Jordan 1 Chicago DZ5485-612</a><span>¥ 368.00</span></div>
<div class="item"><a href="/goods/12346.html"><img src="/p/2.jpg"></a><a href="/goods/12346.html">Dunk Low Panda</a><span>¥ 299</span></div>
</div><div class="pager"><a href="?page=1">1</a><a href="?page=2" class="next">下一页</a></div></body></html>'''
ctx = Ctx(None, {}, 'TEST', lambda: False, print)
soup, items = HtmlAdapter(ctx).extract(gh, 'https://shop.example.com/cat/1')
assert len(items) == 2, [x.url for x in items]
it = {x.name: x for x in items}
assert it['Air Jordan 1 Chicago DZ5485-612'].price == 368 and it['Air Jordan 1 Chicago DZ5485-612'].currency == 'CNY'
assert it['Air Jordan 1 Chicago DZ5485-612'].style_code == 'DZ5485-612'
assert next_page_url(soup, 'https://shop.example.com/cat/1', {}, 1) == 'https://shop.example.com/cat/1?page=2'
assert next_page_url(soup_of('<a href="/x?p=3">3</a>'), 'https://s.com/c?p=2', {'page_param': 'p'}, 2) == 'https://s.com/c?p=3'

# view row
vr = view_row(sp, 'C', 'COMPLETE', 'S', 'T')
assert vr[0][8] == '8, 9 (hết)' and vr[0][6] == 120, vr

# ---------------- fake sheets + worker end to end
class FakeWS:
    def __init__(self, header): self.data = [list(header)]; self.row_count = 1000
    def get_all_values(self): return [list(r) for r in self.data]
    def row_values(self, n): return list(self.data[n - 1]) if n <= len(self.data) else []
    def _set(self, r, c, v):
        while len(self.data) < r: self.data.append([])
        row = self.data[r - 1]
        while len(row) < c: row.append('')
        row[c - 1] = v
    def _range(self, a1):
        import re
        m = re.match(r'([A-Z]+)(\d+)(?::([A-Z]+)(\d+))?', a1)
        col = lambda s: sum((ord(ch) - 64) * 26 ** i for i, ch in enumerate(reversed(s)))
        return int(m.group(2)), col(m.group(1))
    def batch_update(self, data, value_input_option='RAW'):
        for d in data:
            r, c = self._range(d['range'])
            for i, row in enumerate(d['values']):
                for j, v in enumerate(row):
                    self._set(r + i, c + j, str(v) if not isinstance(v, str) else v)
    def update(self, range_name, values, value_input_option='RAW'):
        self.batch_update([{'range': range_name, 'values': values}])
    def batch_clear(self, ranges): self.data = self.data[:1]
    def append_rows(self, rows, **k): self.data.extend([[str(x) for x in r] for r in rows])
    def add_rows(self, n): self.row_count += n
    def cell(self, r, c): return types.SimpleNamespace(value=(self.row_values(r) + [''] * c)[c - 1])
    def freeze(self, rows): pass

from crawler import sheets as S
from crawler.model import QUEUE_HDR
class FakeBook(S.Book):
    def __init__(self):
        self.ws = {n: FakeWS(h) for n, h in S.SCHEMAS.items()}
        self.control = FakeWS(['RUN', 'SOURCE', 'COLLECTION URL', 'NORMALIZED URL', 'STATUS', 'TOTAL PRODUCTS',
                               'LAST SUCCESSFUL SCAN', 'LAST ATTEMPT', 'ERROR MESSAGE', 'SCAN ID'])
        self.control.data.append(['TRUE', '', 'https://dopekicksworld.com/collections/nike-ja-2?page=1', ''])
        self._stop_cache = (0.0, '')

book = FakeBook()
book.ws[S.QUEUE].data.append(['J1', 'B1', 'AUTO', 'https://dopekicksworld.com/collections/nike-ja-2?page=1&utm_source=x', '2', 'QUEUED', 'now', '', '', '', ''])
book.ws[S.QUEUE].data.append(['J2', 'B1', 'AUTO', 'https://dopekicksworld.com/collections/nike-ja-2', '2', 'QUEUED', 'now', '', '', '', ''])

pages_served = {'n': 0}
def fake_iter_pages(url, ctx):
    for i, pg in enumerate([res[0], res[1]], 1):
        pages_served['n'] += 1
        yield PageResult(i, url, pg.products, 200)
        if ctx.should_stop():
            return
W.iter_pages = fake_iter_pages
wk = W.Worker.__new__(W.Worker)
wk.args = types.SimpleNamespace(one_row_per_size=False, keep_view=False, watch=False, headed=False)
wk.log_file = '/tmp/crawler_test.log'
wk.sites = W.load_sites(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'sites.json'))
wk.state_dir = '/tmp/crawler_state'; os.makedirs(wk.state_dir, exist_ok=True)
for f in os.listdir(wk.state_dir): os.remove(os.path.join(wk.state_dir, f))
wk.book = book
wk.fetcher = types.SimpleNamespace(_headed=False, close=lambda: None, close_browser=lambda: None)

# job 1: stop after first page (simulate menu STOP)
job = book.claim_next('t')
book.ws[S.QUEUE].data[1][5] = 'STOP_REQUESTED'
wk.run_job(job)
q = book.ws[S.QUEUE].data
assert q[1][5] == 'STOPPED (ĐÃ LƯU)', q[1]
assert q[1][9] == '250', q[1]
db = book.ws[S.DB].data
assert len(db) == 251, len(db)
assert len(book.ws[S.VAR].data) == 501
assert len(book.ws[S.VIEW].data) == 251
assert book.control.data[1][4] == 'STOPPED (ĐÃ LƯU)', book.control.data[1]

# job 2: full scan; same batch -> view keeps rows; existing products updated not duplicated
job = book.claim_next('t')
assert job['job_id'] == 'J2'
wk.run_job(job)
assert book.ws[S.QUEUE].data[2][5] == 'COMPLETE', book.ws[S.QUEUE].data[2]
assert len(book.ws[S.DB].data) == 261, len(book.ws[S.DB].data)
assert len(book.ws[S.VIEW].data) == 261, len(book.ws[S.VIEW].data)
first_row = book.ws[S.DB].data[1]
assert first_row[0] == 'DOPE' and first_row[9].startswith('FD7328') and first_row[25].startswith('COMPLETE'), first_row
mem = book.ws[S.MEMBERS].data
assert len(mem) == 261 and all(r[1] == 'https://dopekicksworld.com/collections/nike-ja-2' for r in mem[1:])

# job 3: new batch, product removed -> view cleared, removal logged
book.ws[S.QUEUE].data.append(['J3', 'B2', 'AUTO', 'https://dopekicksworld.com/collections/nike-ja-2', '2', 'QUEUED', 'now', '', '', '', ''])
res[1].products = res[1].products[:9]
job = book.claim_next('t')
wk.run_job(job)
assert len(book.ws[S.VIEW].data) == 260, len(book.ws[S.VIEW].data)
ch = book.ws[S.CHANGES].data
assert any(r[8] == 'REMOVED FROM COLLECTION' for r in ch[1:]), ch[-3:]
assert sum(1 for r in book.ws[S.MEMBERS].data if len(r) > 6 and r[6] == 'REMOVED FROM COLLECTION') == 1

# ---------------- sneakerbardetroit.com (release-box layout)
from crawler.adapters import SneakerBarDetroitAdapter
sbd = '''<div class="td-page-content"><h2>December 2026 Sneaker Release Dates</h2>
<div class="one-half first"><a href="https://sneakerbardetroit.com/chevy-nike-book-2-red-stardust-io9841-600/">
<img src="https://sneakerbardetroit.com/wp-content/uploads/a.jpg"></a></div>
<div class="one-half"><div class="release-box"><strong>Chevy x Nike Book 2</strong><br>
Color: Red Stardust/Sail-Metallic Silver-Black<br>Style Code: IO9841-600<br>Release Date: December 1, 2026<br>
Price: $155<br><strong><em>Buy: <a href="https://www.nike.com/x">Nike</a></em></strong></div></div>
<h2>2027 Sneaker Release Dates</h2>
<div class="one-half first"><a href="https://sneakerbardetroit.com/nike-air-flight-one-og-black-white-2027/">
<img data-src="/wp-content/uploads/b.png"></a></div>
<div class="one-half"><div class="release-box"><strong>Nike Air Flight One “Black/White”</strong><br>
Release Date: 2027<br>Price: TBA<br><strong><em>Buy: <a href="https://www.nike.com/y">Nike</a></em></strong></div></div></div>'''
_, items = SneakerBarDetroitAdapter(Ctx(None, {}, 'SNEAKERBARDETROIT', lambda: False, print)).extract(
    sbd, 'https://sneakerbardetroit.com/sneaker-release-dates/')
assert len(items) == 2, items
a, b = items
assert a.name == 'Chevy x Nike Book 2' and a.style_code == 'IO9841-600' and a.price == 155 and a.currency == 'USD'
assert a.release_date == '2026-12-01' and a.colorway.startswith('Red Stardust') and a.brand == 'Nike'
assert a.url.endswith('/chevy-nike-book-2-red-stardust-io9841-600/') and a.image.endswith('a.jpg')
assert b.style_code == '' and b.price == '' and b.release_date == '2027' and b.image.endswith('b.png'), b
# same page through the GENERIC html adapter (no site config): repeated-block fallback must find both
_, items = HtmlAdapter(Ctx(None, {}, 'X', lambda: False, print)).extract(
    sbd.replace('</div></div></div>', '</div></div>' + sbd[sbd.index('<div class="one-half first">'):]),
    'https://sneakerbardetroit.com/sneaker-release-dates/')
assert len(items) >= 3 and all(p.method == 'HTML BLOCK' for p in items), [(p.name, p.method) for p in items]
# shop grid whose links have no /product/ in them (custom / WooCommerce slugs), price glued to the title
grid = '<ul class="grid">' + ''.join(
    f'<li class="card"><a href="/nike-dunk-low-{i}"><img src="/i{i}.jpg"> Nike Dunk Low {i} €1{i}9.00</a>'
    f'<span class="price">€1{i}9.00</span></li>' for i in range(5)) + '</ul>'
_, items = HtmlAdapter(Ctx(None, {}, 'X', lambda: False, print)).extract(grid, 'https://shop.example/sneakers')
assert len(items) == 5 and items[0].name == 'Nike Dunk Low 0' and items[0].price == 109 and \
    items[0].url == 'https://shop.example/nike-dunk-low-0', [(p.name, p.price, p.url) for p in items]
# news page (hypebeast / highsnobiety style): no price, author link first, lazy image only in <noscript>
news = '<ul class="list">' + ''.join(
    f'<li class="item"><article><picture><source srcset="/s{i}.jpg 384w, /l{i}.jpg 1920w"><img src="" alt="x"></picture>'
    f'<noscript><img src="/real{i}.jpg"></noscript><h3>Nike Air Max {i} Gets a Lemony Makeover</h3>'
    f'<a href="/author/jane/">Jane</a><a href="/p/nike-air-max-{i}/" rel="bookmark"></a></article></li>'
    for i in range(6)) + '</ul>'
_, items = HtmlAdapter(Ctx(None, {}, 'X', lambda: False, print)).extract(news, 'https://news.example/tag/sneakers/')
assert len(items) == 6, [(p.name, p.url) for p in items]
assert items[0].name == 'Nike Air Max 0 Gets a Lemony Makeover' and items[0].url == 'https://news.example/p/nike-air-max-0/' \
    and items[0].image == 'https://news.example/real0.jpg', (items[0].name, items[0].url, items[0].image)
print('ALL OFFLINE TESTS PASSED')
