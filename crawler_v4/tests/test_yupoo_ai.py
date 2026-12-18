"""Offline tests for the Yupoo album + AI (OpenRouter) path. Never calls the real API."""
import hashlib, json, os, sys, tempfile, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ['CRAWLER_NO_AI'] = '1'      # even with openrouter.key present, nothing here reaches the network
import tempfile as _tf
os.environ['CRAWLER_NO_SHOP_DEDUPE'] = '1'   # cross-album store off (own test below)
os.environ['CRAWLER_DEDUPE_DIR'] = _tf.mkdtemp()  # never the real state/ folder
from crawler.adapters import Ctx, iter_pages, YupooAdapter
from crawler import ai as AI

FAKE_IMGS = {}                         # photo url -> bytes; tests never download real photos
def _fake_image_bytes(self, url):
    if url not in FAKE_IMGS:
        raise RuntimeError('no network in tests: ' + url)
    return FAKE_IMGS[url]
YupooAdapter.image_bytes = _fake_image_bytes

HOST = 'https://zuji9777.x.yupoo.com'
logs = []


class FakeFetcher:
    def __init__(self, pages): self.pages, self.calls, self.waited = pages, [], 0
    def http_get(self, url, accept='', delay=None, retries=2):
        self.calls.append(url)
        for k, v in self.pages.items():
            if url.endswith(k):
                return types.SimpleNamespace(status=200, text=v, final_url=url)
        return types.SimpleNamespace(status=200, text='<html><body>empty</body></html>', final_url=url)
    def wait_for_user(self, *a, **kw):
        from crawler.fetcher import BlockedError
        raise BlockedError('timeout')


def cap_album(title, photos):
    imgs = ''.join(f'<div class="showalbum__children image__main" data-id="{pid}"><div class="image__imagewrap">'
                   f'<img class="image__img" alt="{cap}" data-origin-src="https://photo.yupoo.com/z/{pid}/o.png" '
                   f'src="https://photo.yupoo.com/z/{pid}/small.png"><noscript><img src="https://photo.yupoo.com/z/{pid}/m.png">'
                   f'</noscript></div><div class="image__decwrap"><h3 title="{cap}">{cap}</h3></div></div>'
                   for pid, cap in photos)
    return (f'<html><body><div class="showalbumheader__gallerydec"><h1><span class="showalbumheader__gallerytitle" '
            f'data-name="{title}">{title}</span></h1><div class="showalbumheader__gallerysubtitle"></div></div>'
            f'<div class="showalbumheader__gallerycover"><img src="https://photo.yupoo.com/z/cov/medium.png"></div>'
            f'<div class="showalbum__parent">{imgs}</div></body></html>')


class FakeAI:
    model = 'fake/model'
    def __init__(self, assign, desc=None, fail=None):
        self.assign, self.desc, self.fail, self.calls = assign, desc or {}, fail, []
    def group_photos(self, title, known, photos, get_image):
        self.calls.append(('group', title, dict(known), [p['id'] for p in photos]))
        if self.fail:
            raise self.fail
        return {p['id']: self.assign.get(p['id'], 'OTHER') for p in photos}
    def describe(self, title, colours, cover, get_image):
        self.calls.append(('describe', title, list(colours)))
        return self.desc


def run(url, fetcher, ai, cfg=None):
    return list(iter_pages(url, Ctx(fetcher, dict({'type': 'yupoo'}, **(cfg or {})), 'Y', lambda: False,
                                    logs.append, ai=ai)))


# 1) album with NO colour caption (like 爱德华兹3代): AI splits photos per shoe -> 1 row per shoe, 1 photo each
TA = '爱德华兹3代'
fn = [(201, 'a1.jpg'), (202, 'a2.jpg'), (203, 'a3.jpg'), (204, 'b1.jpg'), (205, 'b2.jpg'), (206, 'chart.jpg')]
fai = FakeFetcher({'/albums/801?uid=1&page=1': cap_album(TA, fn)})
fake = FakeAI({'201': '黑粉', '202': '黑粉', '203': '黑粉', '204': '白蓝', '205': '白蓝'},
              {'brand': 'Adidas', 'model': 'AE 3', 'colours': {'黑粉': 'Black/Pink', '白蓝': 'White/Blue'}})
res = run(HOST + '/albums/801?uid=1', fai, fake)
ps = res[0].products
assert [p.name for p in ps] == ['Adidas AE 3 Black/Pink | 爱德华兹3代 | 黑粉', 'Adidas AE 3 White/Blue | 爱德华兹3代 | 白蓝',
                                'Adidas AE 3 | 爱德华兹3代 | chart.jpg'], [p.name for p in ps]
a, b, o = ps
assert a.url == HOST + '/201?uid=1' and a.image == 'https://photo.yupoo.com/z/201/o.png' and a.images == []
assert a.product_id == 'YPA-801-P201' and b.product_id == 'YPA-801-P204' and o.product_id == 'YPA-801-P206'
assert a.brand == 'Adidas' and a.model == 'AE 3' and a.colorway == '黑粉 / Black/Pink', (a.brand, a.model, a.colorway)
assert a.view_note == '3 ảnh | màu do AI chia | hãng/model do AI', a.view_note
assert 'nên xem lại' in a.tags and 'ĐÔI NÀY CÓ 3 ẢNH' in a.tags
assert b.url == HOST + '/204?uid=1' and o.url == HOST + '/206?uid=1' and o.view_note.startswith('1 ảnh')
assert fake.calls[0] == ('group', TA, {}, ['201', '202', '203', '204', '205', '206'])
assert fake.calls[1] == ('describe', TA, ['黑粉', '白蓝'])
assert res[0].products[0].url != HOST + '/albums/801?uid=1'          # album link only in COLLECTION URL

# 2) mixed album (like 250514138): shop captions + unlabeled photos -> AI puts them into the shop colours
fm = FakeFetcher({'/albums/802?uid=1&page=1': cap_album('X 36-45', [(1, '-2黑粉'), (2, '-1白蓝'), (3, 'DSC_1.JPG'),
                                                                  (4, 'DSC_2.JPG'), (5, 'DSC_3.JPG')])})
fake2 = FakeAI({'3': '黑粉', '4': '白蓝', '5': '绿'})
pm = {p.colorway: p for p in run(HOST + '/albums/802?uid=1', fm, fake2)[0].products}
assert list(pm) == ['黑粉', '白蓝', '绿'], list(pm)
assert pm['黑粉'].view_note == '2 ảnh' and pm['白蓝'].view_note == '2 ảnh' and pm['黑粉'].url == HOST + '/1?uid=1'
assert pm['黑粉'].product_id == 'YPA-802-' + hashlib.md5('黑粉'.encode()).hexdigest()[:8]   # shop colour: stable id
assert pm['绿'].product_id == 'YPA-802-P5' and 'màu do AI chia' in pm['绿'].view_note
assert pm['绿'].variants[0].size == '36-45'
assert fake2.calls[0][2] == {'黑粉': 'https://photo.yupoo.com/z/1/small.png', '白蓝': 'https://photo.yupoo.com/z/2/small.png'}

# 3) every photo captioned by the shop -> AI only names brand / model (no grouping call)
fc = FakeFetcher({'/albums/803?uid=1&page=1': cap_album('科比11代 36--46', [(1, '黑粉36--46'), (2, '黑粉36--46'),
                                                                         (3, '刺客36--46')])})
fake3 = FakeAI({}, {'brand': 'Nike', 'model': 'Kobe 11', 'colours': {'黑粉36--46': 'Black/Pink'}})
p3 = run(HOST + '/albums/803?uid=1', fc, fake3)[0].products
assert [c[0] for c in fake3.calls] == ['describe'] and [p.brand for p in p3] == ['Nike', 'Nike']
assert p3[0].name == 'Nike Kobe 11 Black/Pink | 科比11代 36--46 | 黑粉36--46', p3[0].name   # English name found
assert p3[0].colorway == '黑粉 / Black/Pink' and p3[1].colorway == '刺客'
assert p3[0].image == 'https://photo.yupoo.com/z/1/o.png' and p3[0].images == []

# 4) wrong key -> AI off for the rest of the job, album saved like before (1 row)
fk = FakeAI({}, fail=PermissionError('OpenRouter từ chối key (HTTP 401)'))
rk = run(HOST + '/albums/801?uid=1', fai, fk)
P801 = [f'YPA-801-P{i}' for i in range(201, 207)]          # no AI -> 1 row per photo, each with its link
assert [p.product_id for p in rk[0].products] == P801 and rk[0].products[0].brand == ''
assert [c[0] for c in fk.calls] == ['group']
assert rk[0].products[0].url == HOST + '/201?uid=1' and rk[0].products[0].image.endswith('/201/o.png')
# network error -> album saved without AI
assert [p.product_id for p in run(HOST + '/albums/801?uid=1', fai, FakeAI({}, fail=RuntimeError('x')))[0].products] \
    == P801
# AI off (ai=False) -> unchanged behaviour
assert [p.product_id for p in run(HOST + '/albums/801?uid=1', fai, False)[0].products] == P801
assert [p.product_id for p in run(HOST + '/albums/801?uid=1', fai, False,
                                  {'album_split_by_caption': False})[0].products] == ['YPA-801']
# album_all_images=true -> every photo of the shoe is listed again
pa = run(HOST + '/albums/801?uid=1', fai, fake, {'album_all_images': True})[0].products[0]
assert pa.all_images and pa.images == ['https://photo.yupoo.com/z/202/o.png', 'https://photo.yupoo.com/z/203/o.png']

# 5) make_ai: needs "ai": true, a key, and not CRAWLER_NO_AI
assert AI.make_ai({'ai': True}, tempfile.mkdtemp()) is None and AI.make_ai({}, tempfile.mkdtemp()) is None
d = tempfile.mkdtemp()
open(os.path.join(d, 'openrouter.key'), 'w').write('sk-or-test\n')
assert AI.load_key(d) == 'sk-or-test'
assert AI.make_ai({'ai': True}, d) is None                      # CRAWLER_NO_AI set
del os.environ['CRAWLER_NO_AI']
cli0 = AI.make_ai({'ai': True, 'ai_model': 'x/y'}, d)
assert cli0 and cli0.model == 'x/y' and cli0.key == 'sk-or-test'
assert AI.make_ai({'ai': False}, d) is None
os.environ['CRAWLER_NO_AI'] = '1'

# 6) OpenRouterAI: batches, reuses names across batches, references, cache, cleans answers
tmp = tempfile.mkdtemp()
sent = []
def fake_chat(content):
    texts = [c['text'] for c in content if c['type'] == 'text']
    sent.append(texts)
    if 'Identify the shoe' in texts[0]:
        return {'brand': '=HYPERLINK("x")Nike', 'model': 'Kobe 11', 'colours': {'黑粉': 'Black/Pink'}}
    n = sum(1 for t in texts if t.startswith('PHOTO '))
    return {'photos': {str(i): ('黑粉' if i <= 2 else '=SUM(A1)') for i in range(1, n + 1)}}
cli = AI.OpenRouterAI('sk-or-secret', cache_path=os.path.join(tmp, 'c.json'), log=logs.append, batch=4)
cli.chat = fake_chat
imgs = lambda u: b'\xff\xd8\xff\xe0fakejpeg'
photos = [{'id': str(i), 'thumb': f't{i}'} for i in range(1, 7)]
got = cli.group_photos('T', {}, photos, imgs)
assert len(sent) == 2                                                  # 6 photos, batch 4 -> 2 calls
assert got['1'] == '黑粉' and got['3'] == 'SUM(A1)', got              # formula-like answer neutralised
assert '"黑粉"' in sent[1][0] and any('REFERENCE of known colourway "黑粉"' in t for t in sent[1])
dd = cli.describe('T', ['黑粉'], 'cov', imgs)
assert dd == {'brand': 'HYPERLINK("x")Nike', 'model': 'Kobe 11', 'colours': {'黑粉': 'Black/Pink'}}, dd
n = len(sent)
cli2 = AI.OpenRouterAI('sk-or-secret', cache_path=os.path.join(tmp, 'c.json'), batch=4)
cli2.chat = fake_chat
assert cli2.group_photos('T', {}, photos, imgs) == got and cli2.describe('T', ['黑粉'], 'cov', imgs) == dd
assert len(sent) == n                                                  # 2nd scan: all from cache, no API cost
assert 'sk-or-secret' not in open(os.path.join(tmp, 'c.json'), encoding='utf-8').read()   # key never stored
assert AI.parse_json('```json\n{"a": 1}\n```') == {'a': 1}
assert AI.OpenRouterAI._img(b'\x89PNG....')['image_url']['url'].startswith('data:image/png;base64,')

# 7) real HTTP call shape (fake session): key only in the Authorization header, 401 -> PermissionError
class Sess:
    def __init__(self, code, body): self.code, self.body, self.seen = code, body, []
    def post(self, url, json=None, timeout=None, headers=None):
        self.seen.append((url, json, headers))
        return types.SimpleNamespace(status_code=self.code, json=lambda: self.body,
                                     raise_for_status=lambda: None)
c3 = AI.OpenRouterAI('sk-or-secret', batch=4)
c3.session = Sess(200, {'choices': [{'message': {'content': '{"brand": "Nike"}'}}]})
assert c3.chat([{'type': 'text', 'text': 'hi'}]) == {'brand': 'Nike'}
u, body, h = c3.session.seen[0]
assert u == 'https://openrouter.ai/api/v1/chat/completions' and h['Authorization'] == 'Bearer sk-or-secret'
assert body['model'] == AI.DEFAULT_MODEL and 'sk-or-secret' not in json.dumps(body)
c3.session = Sess(401, {})
try:
    c3.chat([{'type': 'text', 'text': 'hi'}]); raise AssertionError('should refuse')
except PermissionError as e:
    assert '401' in str(e) and 'sk-or' not in str(e)

# 8) free models: fallback list, per-minute 429 -> wait + retry, daily quota -> stop AI until 7:00 VN
class Seq:
    def __init__(self, answers): self.answers, self.seen = list(answers), []
    def post(self, url, json=None, timeout=None, headers=None):
        self.seen.append(json)
        code, body = self.answers.pop(0)
        return types.SimpleNamespace(status_code=code, json=lambda: body, raise_for_status=lambda: None)
ok = (200, {'choices': [{'message': {'content': '{"x": 1}'}}]})
slept = []
free = ['google/gemma-4-31b-it:free', 'nvidia/nemotron-3.5-super-vl:free']
c4 = AI.OpenRouterAI('sk-or-secret', free, min_interval=3.5, sleep=slept.append)
c4.session = Seq([(429, {'error': {'message': 'Rate limit exceeded: free-models-per-min.'}}), ok, ok])
assert c4.chat([{'type': 'text', 'text': 'hi'}]) == {'x': 1}
assert c4.session.seen[0]['model'] == free[0] and c4.session.seen[0]['models'] == free     # fallback list sent
assert 15 in slept, slept                                                                 # waited after per-minute 429
assert c4.chat([{'type': 'text', 'text': 'hi'}]) == {'x': 1}
assert any(0 < s <= 3.5 for s in slept), slept                                           # <= 20 requests / minute
c5 = AI.OpenRouterAI('sk-or-secret', free, sleep=slept.append)
c5.session = Seq([(429, {'error': {'message': 'Rate limit exceeded: free-models-per-day. Add 10 credits'}})])
try:
    c5.chat([{'type': 'text', 'text': 'hi'}]); raise AssertionError('should stop')
except AI.QuotaError as e:
    assert 'hết lượt AI miễn phí hôm nay' in str(e) and len(c5.session.seen) == 1          # no retry burning quota
del os.environ['CRAWLER_NO_AI']
lg = []
assert AI.make_ai({'ai': True}, d, lg.append) is None and 'hết lượt miễn phí' in lg[0]    # later links skip AI
AI._quota_until = 0
c6 = AI.make_ai({'ai': True, 'ai_model': free}, d)
assert c6.models == free and c6.batch == 30 and c6.min_interval == 3.5
c7 = AI.make_ai({'ai': True, 'ai_model': 'anthropic/claude-haiku-5.5'}, d)
assert c7.batch == 20 and c7.min_interval == 0
os.environ['CRAWLER_NO_AI'] = '1'
# quota error inside a scan -> album still saved without AI, like a refused key
fq = FakeAI({}, fail=AI.QuotaError('OpenRouter: hết lượt AI miễn phí hôm nay'))
rq = run(HOST + '/albums/801?uid=1', fai, fq)
assert [p.product_id for p in rq[0].products] == P801 and [c[0] for c in fq.calls] == ['group']
# 7) AI answer checked against the photos (zuji9777 265083335: AI gave the 2 photos of 1 shoe 2 colours)
import io
from PIL import Image
def shoe_png(rgb, box):
    im = Image.new('RGB', (96, 96), 'white')
    im.paste(Image.new('RGB', (box[2] - box[0], box[3] - box[1]), rgb), box[:2])
    b = io.BytesIO(); im.save(b, 'PNG'); return b.getvalue()
RED, BLUE, GREEN, YEL, PUR, BLK = (200, 30, 30), (30, 60, 200), (40, 160, 60), (230, 210, 40), (120, 40, 160), (20, 20, 20)
K = {k: f'wsxc17733255{n}4617' for n, k in enumerate('ABCDE')}
photos7 = [(10, f'wsxc{K["A"]}_1.jpg', RED), (11, f'wsxc{K["A"]}_0.jpg', RED),
           (12, f'wsxc{K["B"]}_1.jpg', GREEN), (13, f'wsxc{K["B"]}_0.jpg', GREEN),
           (14, f'wsxc{K["C"]}_1.jpg', YEL), (15, f'wsxc{K["C"]}_0.jpg', YEL),
           (16, f'wsxc{K["D"]}_1.jpg', PUR), (17, f'wsxc{K["D"]}_0.jpg', PUR),
           (18, f'wsxc{K["E"]}_1.jpg', BLK), (19, f'wsxc{K["E"]}_0.jpg', BLK),
           (30, '-1红', RED), (31, '-2蓝', BLUE)]                 # the shop's captioned photos come last
for pid, _, rgb in photos7:
    FAKE_IMGS[f'https://photo.yupoo.com/z/{pid}/small.png'] = shoe_png(rgb, (10, 30, 86, 70) if pid % 2 else (20, 20, 76, 80))
f7 = FakeFetcher({'/albums/804?uid=1&page=1': cap_album('Y 40-46', [(p, c) for p, c, _ in photos7])})
fake7 = FakeAI({'10': '红', '11': '红',        # agree + look like 红 -> into 红
                '12': '红', '13': '蓝',        # 1 shoe split into 2 colours -> refused, own row
                '14': '红', '15': '红',        # yellow shoe does not look like 红 -> refused, own row
                '16': '紫', '17': '紫',        # new AI colour -> its own row
                '18': '紫', '19': '紫'})       # black shoe given the same new name as the purple one -> refused
logs.clear()
p7 = run(HOST + '/albums/804?uid=1', f7, fake7)[0].products
got7 = [(p.product_id, int(p.view_note.split()[0]), p.url.split('/')[-1]) for p in p7]
assert got7 == [('YPA-804-' + hashlib.md5(YupooAdapter.photo_caption('-1红').encode()).hexdigest()[:8], 3, '30?uid=1'),   # shop photo = PRODUCT URL
                ('YPA-804-' + hashlib.md5(YupooAdapter.photo_caption('-2蓝').encode()).hexdigest()[:8], 1, '31?uid=1'),
                ('YPA-804-P16', 2, '16?uid=1'),
                ('YPA-804-P12', 2, '12?uid=1'), ('YPA-804-P14', 2, '14?uid=1'), ('YPA-804-P18', 2, '18?uid=1')], got7
assert p7[0].image == 'https://photo.yupoo.com/z/30/o.png' and 'màu do AI chia' in p7[2].view_note
assert 'cùng đôi theo tên file' in p7[3].view_note
assert any('AI: bỏ 3 lần chia không khớp ảnh' in l for l in logs), logs
assert sum(int(p.view_note.split()[0]) for p in p7) == len(photos7)          # every photo in exactly 1 row

print('YUPOO AI TESTS OK')
