"""Offline test for YupooAdapter, on HTML built like the real nulixieye.x.yupoo.com pages."""
import os, sys, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ['CRAWLER_NO_AI'] = '1'      # tests never call the real OpenRouter API, even when a key is set
import tempfile as _tf
os.environ['CRAWLER_NO_SHOP_DEDUPE'] = '1'   # cross-album store off (own test below)
os.environ['CRAWLER_DEDUPE_DIR'] = _tf.mkdtemp()  # never the real state/ folder
from crawler.adapters import YupooAdapter, Ctx, iter_pages
from crawler.model import product_row, view_row, variant_rows, completeness
from crawler import worker as W

FAKE_IMGS = {}                         # photo url -> bytes; tests never download real photos
def _fake_image_bytes(self, url):
    if url not in FAKE_IMGS:
        raise RuntimeError('no network in tests: ' + url)
    return FAKE_IMGS[url]
YupooAdapter.image_bytes = _fake_image_bytes

HOST = 'https://nulixieye.x.yupoo.com'

def album(aid, title, n=9):
    cov = f'https://photo.yupoo.com/nulixieye/{aid:x}/medium.png'
    return (f'<a class="album__main" title="{title}" href="/albums/{aid}?uid=1"><div class="album__imgwrap">'
            f'<img alt="" data-type="" class="album__absolute album__img autocover" src="{cov}" loading="lazy">'
            f'<noscript><img src="{cov}"></noscript><i class="album__space"></i>'
            f'<div class="text_overflow album__photonumber">{n}</div></div>'
            f'<div class="text_overflow album__title">{title}</div></a>')

def listing(albums, total):
    body = ''.join(f'<div class="showindex__children">{album(*a)}</div>' for a in albums)
    return (f'<html><head><title>album | 起点鞋业</title></head><body><div class="showindex__parent">{body}</div>'
            f'<div class="pagination__main"><a class="pagination__button" href="/albums?tab=gallery&page=2">2</a>'
            f'<div class="pagination__jumpwrap"> in total {total} pages to <input> page confirm</div></div></body></html>')

def album_page(title, desc):
    return (f'<html><body><div class="showalbumheader__main"><h1><span data-name="{title}" '
            f'class="showalbumheader__gallerytitle">{title}</span></h1>'
            f'<div class="showalbumheader__gallerysubtitle htmlwrap__main">{desc}</div></div>'
            f'<div class="showalbum__parent"><div class="showalbum__children"><img class="image__img" '
            f'data-origin-src="//photo.yupoo.com/x/1.png"></div></div></body></html>')

P1 = [(101, '小V--男款休闲鞋38-45'), (102, '小V--男款休闲鞋38-45'), (103, 'MN---35-46'),
      (104, 'do--女款'), (105, '欧文斯情侣款35-47', 5), (112, 'do--女款')]
P2 = [(106, '欧文斯情侣款35-47', 9), (107, '欧文斯情侣款35-47', 12), (108, 'LV-C180[34-41]'), (109, '2')]
P3 = [(110, 'LV-C180210[34-45]]'), (111, '小V--男款休闲鞋38-45')]   # same title again, far away

class FakeFetcher:
    def __init__(self, pages): self.pages, self.calls, self.waited = pages, [], 0
    def http_get(self, url, accept='', delay=None, retries=2):
        self.calls.append(url)
        for k, v in self.pages.items():
            if url.endswith(k):
                return types.SimpleNamespace(status=200, text=v, final_url=url)
        return types.SimpleNamespace(status=200, text='<html><body>empty</body></html>', final_url=url)
    def wait_for_user(self, url, done, reason, todo, timeout=None, **kw):
        self.waited += 1
        from crawler.fetcher import BlockedError
        raise BlockedError('timeout')

pages = {'tab=gallery&page=1': listing(P1, 3), 'tab=gallery&page=2': listing(P2, 3),
         'tab=gallery&page=3': listing(P3, 3),
         '/albums/101?uid=1': album_page('小V--男款休闲鞋38-45', 'Chất liệu: da<br>Đế cao su'),
         '/albums/103?uid=1': album_page('MN---35-46', '')}
ff = FakeFetcher(pages)
logs = []
ctx = Ctx(ff, {'type': 'yupoo', 'details': True, 'split_if_no_size': True, 'source': 'YUPOO_NULIXIEYE'}, 'YUPOO_NULIXIEYE',
          lambda: False, logs.append)
res = list(iter_pages(HOST + '/albums?tab=gallery', ctx))
assert [r.page_no for r in res] == [1, 2, 3], [r.page_no for r in res]
assert not any('page=4' in c for c in ff.calls), 'must stop at "in total 3 pages"'

# final state of each group (last yield wins in the sheet upsert)
final, singles = {}, []
for r in res:
    for p in r.products:
        if p.product_id.startswith('YPA-'):
            singles.append(p)
        else:
            final[p.name] = p
# no size in name -> one row per album: 'do--女款' x2 (104, 112) and '2' (109)
assert sorted(p.handle for p in singles) == ['104', '109', '112'], [p.handle for p in singles]
assert all(p.colorway == '' and p.variants == [] and p.image for p in singles)
assert {p.url for p in singles} == {HOST + '/albums/104?uid=1', HOST + '/albums/109?uid=1', HOST + '/albums/112?uid=1'}
for p in singles:
    final.setdefault(p.name, p)
assert len(final) == 7, list(final)
v = final['小V--男款休闲鞋38-45']
assert v.handle == '101' and v.url == HOST + '/albums/101?uid=1', (v.handle, v.url)
assert v.colorway == '3 colors / 3色' and v.view_note == '3 colors / 3色'
assert v.image == 'https://photo.yupoo.com/nulixieye/65/medium.png', v.image
assert v.images == ['https://photo.yupoo.com/nulixieye/66/medium.png', 'https://photo.yupoo.com/nulixieye/6f/medium.png']
assert HOST + '/albums/102?uid=1' in v.tags and HOST + '/albums/111?uid=1' in v.tags and 'COLORS / 颜色: 3' in v.tags and 'OTHER ALBUMS / 其他相册' in v.tags
assert v.description == 'Chất liệu: da\nĐế cao su', repr(v.description)
assert v.variants[0].size == '38-45'
o = final['欧文斯情侣款35-47']
assert o.colorway == '3 colors / 3色' and o.handle == '107' and o.variants[0].size == '35-47', (o.handle,)
assert o.url == HOST + '/albums/107?uid=1' and o.image.endswith('/6b/medium.png'), (o.url, o.image)
assert HOST + '/albums/105?uid=1' in o.tags and HOST + '/albums/107?uid=1' not in o.tags
assert o.images == ['https://photo.yupoo.com/nulixieye/69/medium.png', 'https://photo.yupoo.com/nulixieye/6a/medium.png'], o.images
# tie (all 9 photos) -> first listed stays representative
assert YupooAdapter.representative([{'id': 'a', 'photos': '9'}, {'id': 'b', 'photos': '9'}])['id'] == 'a'
assert YupooAdapter.representative([{'id': 'a', 'photos': ''}, {'id': 'b', 'photos': '8'}])['id'] == 'b'
assert final['MN---35-46'].variants[0].size == '35-46'
assert final['LV-C180[34-41]'].variants[0].size == '34-41'
assert final['LV-C180210[34-45]]'].variants[0].size == '34-45'
assert final['do--女款'].variants == [] and final['2'].variants == []
assert final['2'].colorway == '' and final['2'].tags == ''
# same group id on every page it appears (so the sheet row is updated, not duplicated)
ids = {p.product_id for r in res for p in r.products if p.name == '小V--男款休闲鞋38-45'}
assert len(ids) == 1
# descriptions fetched once per group only (7 groups), never for 2nd/3rd album
alb_calls = [c for c in ff.calls if '/albums/' in c and 'tab=' not in c]
assert len(alb_calls) == 9 and not any('/albums/102' in c or '/albums/111' in c for c in alb_calls), alb_calls
assert any('/albums/107' in c for c in alb_calls)

# rows
row = product_row(v, 'coll', 'f', 'w', 's')
assert len(row) == 26 and row[2] == v.name and row[10] == '3 colors / 3色' and row[18] == v.image
vr = view_row(v, 'coll', v.view_note + ' | ' + completeness(v), 's', 'w')[0]
assert len(vr) == 14 and vr[8] == '38-45' and vr[11].startswith('3 colors / 3色 | MISSING'), vr
assert variant_rows(v, 'w', 's')[0][8] == '38-45'

# STOP after page 1 keeps page 1 and does not load page 2
ff2 = FakeFetcher(pages)
st = {'n': 0}
def stop():
    return bool(res2)
res2 = []
ctx2 = Ctx(ff2, {'type': 'yupoo', 'details': False}, 'Y', stop, logs.append)
for r in iter_pages(HOST + '/albums?tab=gallery', ctx2):
    res2.append(r)
assert len(res2) == 1 and not any('page=2' in c for c in ff2.calls)
assert not any('/albums/1' in c and 'tab=' not in c for c in ff2.calls), 'details=False -> no album fetch'

# empty first page -> opens window (wait_for_user) then fails cleanly
ff3 = FakeFetcher({})
ctx3 = Ctx(ff3, {'type': 'yupoo'}, 'Y', lambda: False, logs.append)
try:
    list(iter_pages(HOST + '/albums?tab=gallery', ctx3)); raise AssertionError('should fail')
except RuntimeError as e:
    assert 'Không thấy album' in str(e) and ff3.waited == 1

# page URL building
a = YupooAdapter(ctx)
assert a.page_url(HOST + '/albums', 2) == HOST + '/albums?tab=gallery&page=2'
assert a.page_url(HOST + '/categories/123?isSubCate=false&page=5', 1) == HOST + '/categories/123?isSubCate=false&page=1'

# sites.json + worker: config, source and normalized URL
sites = W.load_sites(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'sites.json'))
cfg = W.site_cfg(HOST + '/albums?tab=gallery', sites)
assert cfg['type'] == 'yupoo' and cfg['source_from_subdomain']
assert W.normalize_job_url(HOST + '/albums?tab=gallery&page=3', cfg) == HOST + '/albums?tab=gallery'
# single album link (/albums/<id>) -> 1 row with every photo, photo pages followed
def one_album(title, photos, total=0, desc=''):
    imgs = ''.join(f'<div class="showalbum__children image__main"><div class="image__imagewrap">'
                   f'<img class="autocover image__img" data-origin-src="//photo.yupoo.com/z/{i}/o.jpeg" '
                   f'data-src="https://photo.yupoo.com/z/{i}/big.jpeg" src="https://photo.yupoo.com/z/{i}/small.jpeg">'
                   f'<noscript><img src="https://photo.yupoo.com/z/{i}/medium.jpeg"></noscript>'
                   f'</div></div>' for i in photos)
    pag = f'<div class="pagination__jumpwrap"> in total {total} pages to</div>' if total else ''
    return (f'<html><head><meta property="og:title" content="{title} | 相册 | shop"></head><body>'
            f'<div class="showalbumheader__gallerydec"><h1><span class="showalbumheader__gallerytitle" '
            f'data-name="{title}">{title}</span></h1><div class="showalbumheader__gallerysubtitle">{desc}</div></div>'
            f'<div class="showalbumheader__gallerycover"><img src="https://photo.yupoo.com/z/cov/medium.jpeg"></div>'
            f'<div class="showalbum__parent">{imgs}</div>{pag}</body></html>')

fa = FakeFetcher({'/albums/555?uid=1&page=1': one_album('爱德华兹3代 36-45', [1, 2, 3], 2, 'Mô tả'),
                  '/albums/555?uid=1&page=2': one_album('爱德华兹3代 36-45', [4, 5], 2),
                  '/albums/556?uid=1&page=1': one_album('爱德华兹3代', [7])})
ra = list(iter_pages(HOST + '/albums/555?uid=1', Ctx(fa, {'type': 'yupoo'}, 'Y', lambda: False, logs.append)))
assert [r.page_no for r in ra] == [2] and not any('page=3' in c for c in fa.calls), fa.calls
assert len(ra[0].products) == 5           # no colour name anywhere -> 1 row per photo (each has its own link)
pa = ra[-1].products[0]
assert pa.product_id.startswith('YPA-555-P') and pa.handle == '555' and pa.name == '爱德华兹3代 36-45 | ẢNH 1', pa.name
assert pa.url == HOST + '/albums/555?uid=1', pa.url          # this fake page has no photo id -> album link
assert pa.image == 'https://photo.yupoo.com/z/1/o.jpeg' and not pa.all_images and pa.images == [], pa.images  # 1 photo
assert pa.description == 'Mô tả' and pa.variants[0].size == '36-45' and pa.view_note == '1 ảnh'
assert [p.name.split(' | ')[-1] for p in ra[0].products] == ['ẢNH 1', 'ẢNH 2', 'ẢNH 3', 'ẢNH 4', 'ẢNH 5']
assert len({p.product_id for p in ra[0].products}) == 5
pb =list(iter_pages(HOST + '/albums/556?uid=1', Ctx(fa, {'type': 'yupoo'}, 'Y', lambda: False, logs.append)))
assert len(pb) == 1 and pb[0].products[0].variants == [] and pb[0].products[0].image.endswith('/7/o.jpeg')
fe = FakeFetcher({})
try:
    list(iter_pages(HOST + '/albums/999?uid=1', Ctx(fe, {'type': 'yupoo'}, 'Y', lambda: False, logs.append)))
    raise AssertionError('should fail')
except RuntimeError as e:
    assert 'Không đọc được album' in str(e) and fe.waited == 1
assert W.normalize_job_url(HOST + '/albums/555?uid=1', cfg) == HOST + '/albums/555?uid=1'

# album whose photos carry a colour caption (like zuji9777 250514488) -> 1 product per colour
def cap_album(title, photos, total=0):
    imgs = ''.join(f'<div class="showalbum__children image__main" data-id="{pid}"><div class="image__imagewrap">'
                   f'<img class="image__img" alt="{cap}" data-origin-src="https://photo.yupoo.com/z/{pid}/o.png" '
                   f'src="https://photo.yupoo.com/z/{pid}/small.png"><noscript><img src="https://photo.yupoo.com/z/{pid}/m.png">'
                   f'</noscript><div class="image__clickhandle" data-photoid="{pid}"></div></div>'
                   f'<div class="image__decwrap"><h3 class="text_overflow" title="{cap}">{cap}</h3>'
                   f'<time>2026-08-16</time></div></div>' for pid, cap in photos)
    pag = f'<div class="pagination__jumpwrap"> in total {total} pages to</div>' if total else ''
    return (f'<html><body><div class="showalbumheader__gallerydec"><h1><span class="showalbumheader__gallerytitle" '
            f'data-name="{title}">{title}</span></h1><div class="showalbumheader__gallerysubtitle"></div></div>'
            f'<div class="showalbumheader__gallerycover"><img src="https://photo.yupoo.com/z/cov/medium.png"></div>'
            f'<div class="showalbum__parent">{imgs}</div>{pag}</body></html>')

T = '科比11代网布面【内置脚床+气垫，官方复刻版】男女鞋：36--46出货'
g1 = [(11, '选秀日36--46'), (12, '选秀日36--46'), (13, '黑粉36--46'), (14, '黑粉36--46'), (15, 'DSC_1972.JPG'),
      (16, '-3')]
g2 = [(17, '黑粉36--46'), (18, '-15刺客'), (19, 'dbbb1d997a500e752531775229ef4f2c.jpg'), (20, '  选秀日36--46 ')]
fc = FakeFetcher({'/albums/777?uid=1&page=1': cap_album(T, g1, 2), '/albums/777?uid=1&page=2': cap_album(T, g2, 2)})
rc = list(iter_pages(HOST + '/albums/777?uid=1', Ctx(fc, {'type': 'yupoo'}, 'Y', lambda: False, logs.append)))
assert len(rc) == 1, len(rc)
byname = {p.name: p for p in rc[0].products}
assert list(byname) == [T + ' | 选秀日36--46', T + ' | 黑粉36--46', T + ' | 刺客', T + ' | DSC_1972.JPG', T + ' | -3',
                        T + ' | dbbb1d997a500e752531775229ef4f2c.jpg'], list(byname)
x = byname[T + ' | 选秀日36--46']
assert x.url == HOST + '/11?uid=1' and x.handle == '11', (x.url, x.handle)   # Yupoo photo page of the 1st photo
assert x.image == 'https://photo.yupoo.com/z/11/o.png' and x.images == [], x.images   # 1 shoe = 1 photo
assert x.colorway == '选秀日' and x.variants[0].size == '36-46' and x.view_note == '3 ảnh'
assert x.tags == 'ĐÔI NÀY CÓ 3 ẢNH TRONG ALBUM' and x.product_id.startswith('YPA-777-'), x.tags
k = byname[T + ' | 黑粉36--46']
assert k.image == 'https://photo.yupoo.com/z/13/o.png' and k.view_note == '3 ảnh'   # colour spans 2 pages
c = byname[T + ' | 刺客']
assert c.colorway == '刺客' and c.variants[0].size == '36-46' and c.url == HOST + '/18?uid=1'   # size from album name
o = byname[T + ' | DSC_1972.JPG']      # photo without colour name: own row, named after the file
assert o.product_id == 'YPA-777-P15' and o.url == HOST + '/15?uid=1' and o.view_note == '1 ảnh' and o.colorway == ''
assert o.image == 'https://photo.yupoo.com/z/15/o.png' and 'ẢNH SỐ 5 TRONG ALBUM' in o.tags, o.tags
assert byname[T + ' | dbbb1d997a500e752531775229ef4f2c.jpg'].url == HOST + '/19?uid=1'
assert len({p.product_id for p in rc[0].products}) == 6
assert sum(int(p.view_note.split()[0]) for p in rc[0].products) == 10            # no photo lost
# same ids on a re-scan (sheet row updated, not duplicated)
rc2 = list(iter_pages(HOST + '/albums/777?uid=1', Ctx(fc, {'type': 'yupoo'}, 'Y', lambda: False, logs.append)))
assert [p.product_id for p in rc2[0].products] == [p.product_id for p in rc[0].products]
# switch off in sites.json -> 1 row for the album
r_off = list(iter_pages(HOST + '/albums/777?uid=1',
                        Ctx(fc, {'type': 'yupoo', 'album_split_by_caption': False}, 'Y', lambda: False, logs.append)))
assert [p.product_id for p in r_off[0].products] == ['YPA-777'] and r_off[0].products[0].view_note == '10 ảnh'
# 1 colour caption + 1 photo without colour -> 1 row for the colour + 1 row for that photo
f1 = FakeFetcher({'/albums/778?uid=1&page=1': cap_album('X 36-45', [(1, '黑36-45'), (2, '黑36-45'), (3, 'a.jpg')])})
r1 = list(iter_pages(HOST + '/albums/778?uid=1', Ctx(f1, {'type': 'yupoo'}, 'Y', lambda: False, logs.append)))
assert [p.product_id for p in r1[0].products] == ['YPA-778-' + __import__('hashlib').md5('黑36-45'.encode()).hexdigest()[:8],
                                                  'YPA-778-P3']
# colour written in the FILE name (like 265083335 "017-8 橘 黄(1).jpg") -> colour row, code in STYLE CODE
f3 = FakeFetcher({'/albums/781?uid=1&page=1': cap_album('爱德华兹3代', [(1, 'dbbb1d997a500e752531775229ef4f2c.jpg'),
                                                                     (2, '017-8 橘 黄(1).jpg'), (3, '017-2白 色.jpg')])})
r3 = {p.colorway: p for p in list(iter_pages(HOST + '/albums/781?uid=1',
      Ctx(f3, {'type': 'yupoo'}, 'Y', lambda: False, logs.append)))[0].products}
assert list(r3) == ['橘黄', '白色', ''], list(r3)
assert r3['橘黄'].style_code == '017-8' and r3['橘黄'].name == '爱德华兹3代 | 017-8 橘黄' and r3['橘黄'].url == HOST + '/2?uid=1'
assert r3['白色'].style_code == '017-2' and r3[''].name == '爱德华兹3代 | dbbb1d997a500e752531775229ef4f2c.jpg'
# one photo per colour (like 228209017) -> 1 product per photo
f2 = FakeFetcher({'/albums/779?uid=1&page=1': cap_album('欧文1代 36----45出货', [(1, '白西瓜红'), (2, '全明星'), (3, '  捕蝇草绿')])})
r2 = list(iter_pages(HOST + '/albums/779?uid=1', Ctx(f2, {'type': 'yupoo'}, 'Y', lambda: False, logs.append)))
assert [p.colorway for p in r2[0].products] == ['白西瓜红', '全明星', '捕蝇草绿']
assert all(p.variants[0].size == '36-45' and p.view_note == '1 ảnh' for p in r2[0].products)
# caption rules
P = YupooAdapter.photo_caption
assert [P(x) for x in ['-15黑粉', '3、红色', '-3', 'DSC_1972.JPG', 'image_1785409797733.jpg', 'wsxc1755301617436_8.jpg',
                       'dbbb1d997a500e752531775229ef4f2c.jpg', '017-8 橘 黄(1).jpg', '', '  复活节    ', '36--46',
                       '017-2白 色.jpg', '微信图片_20260816.jpg', '017-3 黑武士(1).jpg']] == \
    ['黑粉', '红色', '', '', '', '', '', '017-8 橘黄', '', '复活节', '', '017-2 白色', '', '017-3 黑武士']
assert YupooAdapter.size_from_title('莫兰特4代男女鞋：36--46出货') == '36-46'
assert YupooAdapter.size_from_title('欧文1代 36----45出货') == '36-45'
for t, want in [('欧文8 36一46 含半码', '36-46'), ('X 36－46', '36-46'), ('X 36～45', '36-45'), ('X 36——46', '36-46'),
                ('X 36码-46码', '36-46'), ('X 36到46', '36-46'), ('X 35.5-45', '35.5-45'),
                ('Kyrie 9 货号：DJ6017-10010 39 40 40.5 41 42 42.5 43 44 44.5 45 46', '39-46'),
                ('2K4童鞋～湖人 28，29，30，31，32，33，34，35', '28-35'),
                ('2026足球世界杯帽子', ''), ('2137款 杜兰特16代', ''), ('Air Jordan 37 乔丹37代', ''),
                ('KOBE 4 货号386430-103', ''), ('爱德华兹3代', ''), ('X 46-36', ''), ('X 40 38 42', '')]:
    assert YupooAdapter.size_from_title(t) == want, (t, YupooAdapter.size_from_title(t), want)
print('YUPOO TESTS OK')

# ---------------- end to end through Worker + fake Google Sheet
import importlib
from crawler import sheets as S
src_off = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'test_offline.py'), encoding='utf-8').read()
harness = src_off[src_off.index('class FakeWS'):src_off.index('book = FakeBook()')]
exec(harness)
book = FakeBook()
book.control.data[1] = ['TRUE', '', HOST + '/albums?tab=gallery', '']
book.ws[S.QUEUE].data.append(['Y1', 'B9', '', HOST + '/albums?tab=gallery', '2', 'QUEUED', 'now', '', '', '', ''])
wk = W.Worker.__new__(W.Worker)
wk.args = types.SimpleNamespace(one_row_per_size=False, keep_view=False, watch=False, headed=False)
wk.log_file = '/tmp/crawler_test_y.log'
wk.sites = sites
wk.state_dir = '/tmp/crawler_state_y'; os.makedirs(wk.state_dir, exist_ok=True)
for f in os.listdir(wk.state_dir): os.remove(os.path.join(wk.state_dir, f))
wk.book = book
fz = FakeFetcher(pages); fz._headed = False; fz.close = lambda: None; fz.close_browser = lambda: None
wk.fetcher = fz
wk.run_job(book.claim_next('t'))
q = book.ws[S.QUEUE].data[1]
assert q[5] == 'COMPLETE' and q[9] == '8', q
db = book.ws[S.DB].data
assert len(db) == 9, len(db)                       # 5 groups + 3 single albums, no duplicates
rowv = [r for r in db if r[2] == '小V--男款休闲鞋38-45'][0]
assert rowv[0] == 'YUPOO_NULIXIEYE' and rowv[10] == '3 colors / 3色' and '/albums/111?uid=1' in rowv[20], rowv
view = book.ws[S.VIEW].data
assert len(view) == 9
vv = [r for r in view if r[2] == '小V--男款休闲鞋38-45'][0]
assert vv[8] == '38-45' and vv[11].startswith('3 colors / 3色 |') and vv[3] == HOST + '/albums/101?uid=1', vv
assert book.control.data[1][3] == HOST + '/albums?tab=gallery', book.control.data[1]
assert not any('/albums/1' in c and 'tab=' not in c for c in fz.calls), 'sites.json details=false -> no album fetch'
ro = [r for r in book.ws[S.DB].data if r[2] == '欧文斯情侣款35-47']
assert len(ro) == 1 and ro[0][3] == HOST + '/albums/107?uid=1' and ro[0][4] == '107', ro   # row updated, not duplicated
vo = [r for r in book.ws[S.VIEW].data if r[2] == '欧文斯情侣款35-47']
assert len(vo) == 1 and vo[0][3] == HOST + '/albums/107?uid=1', vo
print('YUPOO WORKER TEST OK')

# ---------------- album link with colour captions through Worker -> 1 sheet row per colour
book.control.data.append(['TRUE', '', HOST + '/albums/777?uid=1', ''])
book.ws[S.QUEUE].data.append(['Y2', 'B10', '', HOST + '/albums/777?uid=1', str(len(book.control.data)), 'QUEUED',
                              'now', '', '', '', ''])
fz2 = FakeFetcher(fc.pages); fz2._headed = False; fz2.close = lambda: None; fz2.close_browser = lambda: None
wk.fetcher = fz2
wk.run_job(book.claim_next('t'))
q2 = book.ws[S.QUEUE].data[-1]
assert q2[5] == 'COMPLETE' and q2[9] == '6', q2
rows777 = [r for r in book.ws[S.DB].data if str(r[1]).startswith('YPA-777')]
assert len(rows777) == 6 and {r[10] for r in rows777} == {'选秀日', '黑粉', '刺客', ''}, [r[10] for r in rows777]
v777 = [r for r in book.ws[S.VIEW].data if str(r[4]).startswith('YPA-777')]
assert len(v777) == 6 and all(r[1] == HOST + '/albums/777?uid=1' for r in v777)        # COLLECTION URL = album
xs = [r for r in v777 if r[2].endswith('| 选秀日36--46')][0]
assert xs[3] == HOST + '/11?uid=1' and xs[8] == '36-46' and xs[10] == 'https://photo.yupoo.com/z/11/o.png' and xs[11].startswith('3 ảnh |'), xs
print('YUPOO ALBUM WORKER TEST OK')

# size missing in the album name but listed in the description (zuji9777 265082362)
fd = FakeFetcher({'/albums/780?uid=1&page=1': one_album('科比9代 橄榄球加州山蛇联名款', [1, 2], 0, '40 40.5 41 42 43 44 44.5 45 46')})
rd = list(iter_pages(HOST + '/albums/780?uid=1', Ctx(fd, {'type': 'yupoo'}, 'Y', lambda: False, logs.append)))
assert rd[0].products[0].variants[0].size == '40-46', rd[0].products[0].variants
print('YUPOO DESC SIZE TEST OK')

# same shoe, 2 photos each, no caption -> merged by photo colours (1 row / shoe, link = 1st photo)
import io
from PIL import Image
def shoe_jpg(rgb, box):
    im = Image.new('RGB', (96, 96), 'white')
    im.paste(Image.new('RGB', (box[2] - box[0], box[3] - box[1]), rgb), box[:2])
    b = io.BytesIO(); im.save(b, 'JPEG'); return b.getvalue()
cols = [(200, 30, 30), (30, 60, 200), (40, 160, 60), (20, 20, 20)]
for i in range(8):
    FAKE_IMGS[f'https://photo.yupoo.com/z/{90 + i}/small.jpeg'] = shoe_jpg(cols[i // 2], (10, 30, 86, 70) if i % 2 else (20, 20, 76, 80))
    FAKE_IMGS[f'https://photo.yupoo.com/z/{70 + i}/small.jpeg'] = shoe_jpg((200, 30, 30), (10 + i, 30, 86, 70))
fg = FakeFetcher({'/albums/790?uid=1&page=1': one_album('科比 40-46', list(range(90, 98))),
                  '/albums/791?uid=1&page=1': one_album('科比 40-46', list(range(70, 78)))})
rg = list(iter_pages(HOST + '/albums/790?uid=1', Ctx(fg, {'type': 'yupoo'}, 'Y', lambda: False, logs.append)))[0].products
assert len(rg) == 4, [p.name for p in rg]
assert [p.image.split('/')[-2] for p in rg] == ['90', '92', '94', '96'] and all(p.images == [] for p in rg)
assert rg[0].view_note == '2 ảnh | cùng đôi theo màu ảnh' and 'CÙNG 1 ĐÔI THEO MÀU ẢNH' in rg[0].tags, rg[0].tags
assert len({p.product_id for p in rg}) == 4
rn = list(iter_pages(HOST + '/albums/791?uid=1', Ctx(fg, {'type': 'yupoo'}, 'Y', lambda: False, logs.append)))[0].products
assert len(rn) == 8, len(rn)                # all look alike, no regular pattern -> nothing merged
ro = list(iter_pages(HOST + '/albums/790?uid=1', Ctx(fg, {'type': 'yupoo', 'album_group_similar': False}, 'Y',
                                                     lambda: False, logs.append)))[0].products
assert len(ro) == 8                         # switched off in sites.json -> 1 row per photo
print('YUPOO SAME SHOE MERGE TEST OK')

# file-name sets (wsxc<time>_<n>): same key = same shoe, also re-uploaded / interleaved; hex photo joins its set
K1, K2, K3, K4 = '1755301617436', '1773325524617', '1773325558472', '1755301544389'
fk = FakeFetcher({'/albums/800?uid=1&page=1': cap_album('科比 40-46', [
    (598, f'wsxc{K1}_8.jpg'), (600, f'wsxc{K1}_7.jpg'), (601, f'wsxc{K1}_0.jpg'),
    (478, f'wsxc{K2}_1.jpg'), (479, f'wsxc{K2}_0.jpg'), (487, 'f2dd7cb7e031390304fe708f96eb3a0b.jpg'),
    (450, f'wsxc{K3}_1.jpg'), (453, f'wsxc{K1}_9.jpg'), (451, f'wsxc{K3}_0.jpg'),
    (423, f'wsxc{K4}_1.jpg'), (425, f'wsxc{K4}_0.jpg'), (422, f'wsxc{K4}_1.jpg'), (424, f'wsxc{K4}_0.jpg')]),
    '/albums/801?uid=1&page=1': cap_album('科比 40-46', [(10, 'a.jpg'), (11, 'b.jpg'), (12, 'c.jpg'),
                                                       (5, 'd.jpg'), (6, 'e.jpg'), (7, 'f.jpg'), (1, 'g.jpg'), (2, 'h.jpg')])})
rk = list(iter_pages(HOST + '/albums/800?uid=1', Ctx(fk, {'type': 'yupoo'}, 'Y', lambda: False, logs.append)))[0].products
assert [(p.url.split('/')[-1], p.view_note) for p in rk] == [
    ('598?uid=1', '4 ảnh | cùng đôi theo tên file'), ('478?uid=1', '3 ảnh | cùng đôi theo tên file'),
    ('450?uid=1', '2 ảnh | cùng đôi theo tên file'), ('423?uid=1', '4 ảnh | cùng đôi theo tên file')], \
    [(p.url, p.view_note) for p in rk]
# upload batches: photo id drops = next shoe (zuji9777 265082362)
rb = list(iter_pages(HOST + '/albums/801?uid=1', Ctx(fk, {'type': 'yupoo'}, 'Y', lambda: False, logs.append)))[0].products
assert [(p.url.split('/')[-1], p.view_note) for p in rb] == [
    ('10?uid=1', '3 ảnh | cùng đôi theo đợt up ảnh'), ('5?uid=1', '3 ảnh | cùng đôi theo đợt up ảnh'),
    ('1?uid=1', '2 ảnh | cùng đôi theo đợt up ảnh')], [(p.url, p.view_note) for p in rb]

# camera numbers + named colours: as many DSC shoots as named colours AND alike -> detail photos, no extra rows
for pid in (900, 901, 902, 903, 904, 905):
    FAKE_IMGS[f'https://photo.yupoo.com/z/{pid}/small.png'] = shoe_jpg((20, 20, 20), (10, 30, 86, 70))
for pid in (910, 911):
    FAKE_IMGS[f'https://photo.yupoo.com/z/{pid}/small.png'] = shoe_jpg((20, 20, 20), (10, 30, 86, 70))
for pid in (912, 913, 914, 915):       # other shoes (pink, other photo style): must keep their own rows
    FAKE_IMGS[f'https://photo.yupoo.com/z/{pid}/small.png'] = shoe_jpg((250, 120, 200), (0, 0, 96, 96))
dsc = lambda a, b: [(a, '-1 黑白'), (a + 1, '-2 白黑'), (a + 2, 'DSC_0110.JPG'), (a + 3, 'DSC_0111.JPG'),
                    (a + 4, 'DSC_0105.JPG'), (a + 5, 'DSC_0104.JPG')]
fn = FakeFetcher({'/albums/802?uid=1&page=1': cap_album('UA 36-45', dsc(900, 0)),
                  '/albums/803?uid=1&page=1': cap_album('UA 36-45', dsc(910, 0))})
r802 = list(iter_pages(HOST + '/albums/802?uid=1', Ctx(fn, {'type': 'yupoo'}, 'Y', lambda: False, logs.append)))[0].products
assert [p.colorway for p in r802] == ['黑白', '白黑'] and 'KHÔNG TẠO DÒNG RIÊNG' in r802[0].tags, [p.name for p in r802]
r803 = list(iter_pages(HOST + '/albums/803?uid=1', Ctx(fn, {'type': 'yupoo'}, 'Y', lambda: False, logs.append)))[0].products
assert len(r803) == 4 and r803[2].view_note == '2 ảnh | cùng đôi theo số ảnh máy chụp', [(p.name, p.view_note) for p in r803]
print('YUPOO FILE NAME / BATCH / NAMED DEDUPE TEST OK')
from crawler import imgsim
assert imgsim.set_keys(['wsxc1769006627729_1.jpg', 'wsxc1769006627987_8.jpg', 'x.jpg', 'wsxc1769006359347_8.jpg',
                        'wsxc1769006359288_6.jpg', 'wsxc1769006298917_8.jpg']) == \
    ['1769006627729', '1769006627729', '', '1769006359288', '1769006359288', '1769006298917']
print('YUPOO SET KEY TEST OK')

# ---------------- same shoe re-posted in ANOTHER album of the shop -> no new row, link noted on the kept row
from crawler import shopdedupe
cols2 = {30: (200, 20, 20), 31: (20, 200, 20), 32: (20, 20, 200), 33: (200, 200, 20), 42: (120, 20, 160), 43: (20, 160, 160)}
for pid, c in cols2.items():
    FAKE_IMGS[f'https://photo.yupoo.com/z/{pid}/small.png'] = shoe_jpg(c, (10, 20, 80, 70))
for new, old in ((40, 30), (41, 31), (50, 32), (51, 33)):          # the same photos, uploaded again
    FAKE_IMGS[f'https://photo.yupoo.com/z/{new}/small.png'] = FAKE_IMGS[f'https://photo.yupoo.com/z/{old}/small.png']
FAKE_IMGS['https://photo.yupoo.com/z/44/small.png'] = shoe_jpg((200, 20, 20), (14, 24, 84, 74))   # alike, not same
dpages = {'/albums/830?uid=1&page=1': cap_album('科比 40-46', [(30, '黑白'), (31, '黑白'), (32, '白红'), (33, '白红')]),
          '/albums/831?uid=1&page=1': cap_album('科比 40-46', [(40, '黑白'), (41, '黑白'), (42, '绿'), (43, '绿')]),
          '/albums/832?uid=1&page=1': cap_album('科比 40-46', [(50, '白红'), (51, '白红')]),
          '/albums/833?uid=1&page=1': cap_album('科比 40-46', [(44, '红'), (31, '红')])}
del os.environ['CRAWLER_NO_SHOP_DEDUPE']
def run_album(aid, row_tag):
    book.control.data.append(['TRUE', '', HOST + f'/albums/{aid}?uid=1', ''])
    book.ws[S.QUEUE].data.append([row_tag, 'B' + row_tag, '', HOST + f'/albums/{aid}?uid=1', str(len(book.control.data)),
                                  'QUEUED', 'now', '', '', '', ''])
    fzd = FakeFetcher(dpages); fzd._headed = False; fzd.close = lambda: None; fzd.close_browser = lambda: None
    wk.fetcher = fzd
    wk.run_job(book.claim_next('t'))
    return book.ws[S.QUEUE].data[-1]
assert run_album(830, 'D1')[5] == 'COMPLETE'
q = run_album(831, 'D2')
assert q[5] == 'COMPLETE | 1 ĐÔI TRÙNG ALBUM KHÁC (KHÔNG TẠO DÒNG)' and q[9] == '1', q
r831 = [r for r in book.ws[S.DB].data if str(r[1]).startswith('YPA-831')]
assert [r[10] for r in r831] == ['绿'], [r[10] for r in r831]                       # 黑白 is not added again
kept = [r for r in book.ws[S.DB].data if str(r[1]).startswith('YPA-830') and r[10] == '黑白'][0]
assert 'TRÙNG Ở ALBUM KHÁC: ' + HOST + '/40?uid=1' in kept[20], kept[20]
ch = [r for r in book.ws[S.CHANGES].data if r[8] == 'DUPLICATE IN OTHER ALBUM']
assert len(ch) == 1 and ch[0][4] == HOST + '/30?uid=1' and ch[0][5] == HOST + '/40?uid=1', ch
q = run_album(832, 'D3')                     # every shoe of the album is a duplicate: still COMPLETE, not FAILED
assert q[5].startswith('COMPLETE') and '1 ĐÔI TRÙNG' in q[5], q
assert not [r for r in book.ws[S.DB].data if str(r[1]).startswith('YPA-832')]
assert run_album(830, 'D4')[5] == 'COMPLETE'  # rescan of the kept album: not a duplicate of itself, note stays
kept = [r for r in book.ws[S.DB].data if str(r[1]).startswith('YPA-830') and r[10] == '黑白'][0]
assert kept[20].count('TRÙNG Ở ALBUM KHÁC: ' + HOST + '/40?uid=1') == 1, kept[20]
assert len([r for r in book.ws[S.DB].data if str(r[1]).startswith('YPA-830')]) == 2
q = run_album(833, 'D5')                     # 1 same photo of 2, other only alike -> NOT a duplicate (needs 2)
assert q[5] == 'COMPLETE' and [r for r in book.ws[S.DB].data if str(r[1]).startswith('YPA-833')], q
os.environ['CRAWLER_NO_SHOP_DEDUPE'] = '1'
print('YUPOO CROSS-ALBUM DUPLICATE TEST OK')
