"""V5.8: SIHI, cột DANH MỤC, dừng giữa trang + QUÉT TIẾP, worker không sập. Không gọi mạng, không gọi AI."""
import os, sys, types
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
os.environ['CRAWLER_NO_AI'] = '1'
import test_continue as C                      # worker + Google Sheets giả (các assert của nó cũng chạy)
from crawler import worker as W, sheets as S, sihi, album53, chrome52
from crawler.adapters import Ctx
from crawler.fetcher import LoginRequiredError

wk, book, Q = C.wk, C.book, C.Q
sihi.time = types.SimpleNamespace(sleep=lambda s: None, monotonic=lambda: 0.0)
applied = []
album53.apply = lambda w, entries: applied.extend(entries)      # phần ghi ảnh cần API Sheets thật
KEY = {h: i for i, h in enumerate(S.QUEUE_HDR)}


# ---------------------------------------------------------------- SIHI giả, cùng cấu trúc API thật
def detail(pid):
    img = f'https://cbu01.alicdn.com/img/ibank/{pid}'
    return {'offerId': pid, 'subjectTrans': 'Shoe ' + pid, 'productImage': {'images': [img + '.jpg']},
            'productSkuInfos': [{'skuId': pid + str(k), 'amountOnSale': 5, 'usdPrice': '3.5', 'skuAttributes': [
                {'attributeId': '1', 'attributeNameTrans': 'Color', 'valueTrans': c, 'value': c, 'skuImageUrl': f'{img}{c}.jpg'},
                {'attributeId': '2', 'attributeNameTrans': 'Size', 'valueTrans': '42', 'value': '42'}]}
                for k, c in enumerate(('red', 'blue'))]}


class Sihi:
    """session.post của website. PAGES: trang -> danh sách ID."""
    PAGES = {1: ['11', '12', '13', '14'], 2: ['14', '21', '22', '23']}     # 14 lặp lại như API thật
    def __init__(self): self.details, self.words, self.bad, self.stop_at, self.code = [], [], set(), '', '200'
    def post(self, url, json, timeout, headers):
        if url.endswith('keywordQuery'):
            self.words.append(json['keyword'])
            data = {'total': 96, 'rows': [{'offerId': i, 'subjectTrans': 'Shoe ' + i, 'priceInfo': {'usdPrice': '3.5'}}
                                          for i in self.PAGES[json['pageNo']]]}
        else:
            pid = json['offerId']
            self.details.append(pid)
            if pid == self.stop_at:
                Q.data[-1][5] = 'STOP_REQUESTED'
            if pid in self.bad:
                raise ConnectionError('reset')
            data = detail(pid)
        return types.SimpleNamespace(status_code=200, raise_for_status=lambda: None,
                                     json=lambda: {'code': self.code, 'data': data})


def use(site):
    wk.fetcher = types.SimpleNamespace(session=site, wait=lambda *a: None, _headed=False, close=lambda: None,
                                       page_timeout=60, http_timeout=60)
    return site


def job(url, pages='', mode=''):
    Q.data.append([f'V{len(Q.data)}', f'VB{len(Q.data)}', 'X', url, '2', 'QUEUED', 'now', '', '', '', '', mode, pages])
    wk.run_job(book.claim_next('t'))
    return dict(zip(S.QUEUE_HDR, Q.data[-1]))


def saved(keyword):
    return sorted(r[2] for r in book.ws[S.MEMBERS].data if r[0] == 'SIHI' and r[1].endswith('keyword=' + keyword))


HOME = 'https://product.sihidropshipping.com/'
sheets_before = set(book.ws)
# 1. DANH MỤC: link trang chủ + từ khoá -> tự tìm; SP lặp giữa 2 trang chỉ đọc 1 lần
s = use(Sihi())
r = job(HOME + '#danhmuc=running%20shoes', 'p1:2')
assert r['STATUS'] == 'COMPLETE' and r['PRODUCT COUNT'] == '7', r
assert set(s.words) == {'running shoes'} and s.details.count('14') == 1, (s.words, s.details)
assert saved('running+shoes') == ['11', '12', '13', '14', '21', '22', '23']
row = next(x for x in book.ws[S.VIEW].data if x[0] == 'SIHI' and x[4] == '11')
assert row[6] == '3.5' and row[7] == 'USD' and '42' in row[8] and row[10].endswith('/11.jpg'), row
assert applied and 'TRANG' not in str(applied)
# tiến độ nằm ở sheet cũ, không sinh sheet mới
assert set(book.ws) == sheets_before and 'trang 1/2' in wk.progress.text() or 'trang 2' in wk.progress.text()
assert wk.progress.state().startswith('ĐANG QUÉT ')

# 2. DỪNG giữa trang: phần đã đọc được lưu; QUÉT TIẾP chỉ đọc phần còn thiếu của đúng trang đó
s = use(Sihi()); s.stop_at = '12'
r = job(HOME + 'searchResult?keyword=boots', 'p1:2')
assert r['STATUS'].startswith('STOPPED') and saved('boots') == ['11', '12'], (r, saved('boots'))
s = use(Sihi())
r = job(HOME + 'searchResult?keyword=boots', 'p1:2', 'CONTINUE')
assert r['STATUS'].startswith('COMPLETE') and s.details == ['13', '14', '21', '22', '23'], (r, s.details)
assert len(saved('boots')) == 7

# 3. 1 SP lỗi không làm mất cả trang
s = use(Sihi()); s.bad = {'12'}
r = job(HOME + 'searchResult?keyword=sandals', 'p1:1')
assert r['STATUS'].startswith('PARTIAL') and '12' in r['ERROR MESSAGE'] and saved('sandals') == ['11', '13', '14'], r
# SIHI đòi đăng nhập -> báo đúng trạng thái
s = use(Sihi()); s.code = '401'
assert job(HOME + 'searchResult?keyword=x', 'p1:1')['STATUS'].startswith('LOGIN REQUIRED')

# 3b. lưu sau mỗi 10 SP; STATUS ghi trang, SP thứ mấy, đã lưu bao nhiêu
big = {1: [str(i) for i in range(100, 125)], 2: [str(i) for i in range(200, 212)], 3: [str(i) for i in range(300, 312)]}
class Big(Sihi):
    PAGES = big
    def post(self, url, json, timeout, headers):
        r = super().post(url, json, timeout, headers)
        if url.endswith('keywordQuery'):
            r.json()['data']['total'] = 48 * 3
        return r
sizes, real_save = [], wk.save_page
wk.save_page = lambda j, ps, h: (sizes.append(len(ps)), real_save(j, ps, h))[1]
shown, real_ctrl = [], book.control_update
book.control_update = lambda row, **f: (shown.append(f['status']) if 'status' in f else None, real_ctrl(row, **f))[1]
s = use(Big()); wk.progress_every = 0
from crawler import progress as P
P.Progress.EVERY = 0
r = job(HOME + '#danhmuc=many', 'p2:3')                      # O=2, P=3: chỉ trang 2 và 3
assert r['STATUS'] == 'COMPLETE' and r['PRODUCT COUNT'] == '24' and sizes == [10, 2, 10, 2], (r, sizes)
assert saved('many') == sorted(big[2] + big[3])
assert any('trang 2/3 | SP 12/12 | đã lưu 10 sản phẩm' in x for x in shown), shown[:20]
assert any('trang 3/3' in x and 'đã lưu 22 sản phẩm' in x for x in shown), shown[-5:]

# 3c. mất kết nối Google Sheet / sập giữa trang: các đợt 10 SP trước đó vẫn còn; QUÉT TIẾP không đọc lại, không trùng dòng
s = use(Big()); n = {'v': 0}
def broken(j, ps, h):
    n['v'] += 1
    if n['v'] == 3:
        raise ConnectionError('mất mạng')
    return real_save(j, ps, h)
wk.save_page = broken
r = job(HOME + '#danhmuc=cut', 'p1:2')
assert r['STATUS'].startswith('PARTIAL') and len(saved('cut')) == 20, (r, len(saved('cut')))
wk.save_page = real_save
s = use(Big())
r = job(HOME + '#danhmuc=cut', 'p1:2', 'CONTINUE')
assert r['STATUS'].startswith('COMPLETE') and not set(s.details) & set(big[1][:20]) and len(s.details) == 17, (r, s.details)
keys = [tuple(x[i] for i in (0, 4)) for x in book.ws[S.VIEW].data if x[1].endswith('keyword=cut')]
assert len(keys) == len(set(keys)) == 37 == len(saved('cut')), len(keys)

# 3d. SP lỗi ở trang 1 rồi bị dừng ở trang 2: QUÉT TIẾP vẫn quay lại lấy SP lỗi
s = use(Big()); s.bad = {'103'}; s.stop_at = '205'
r = job(HOME + '#danhmuc=back', 'p1:2')
assert r['STATUS'].startswith('STOPPED') and len(saved('back')) == 24 + 6, (r, len(saved('back')))
s = use(Big())
r = job(HOME + '#danhmuc=back', 'p1:2', 'CONTINUE')
assert s.details[0] == '103' and len(saved('back')) == 37 and r['STATUS'].startswith('COMPLETE'), (r, s.details)
book.control_update = real_ctrl

# 4. đổi DANH MỤC thành link tìm kiếm
sites = {'_default': {}, 'abc.com': {'search_url': 'https://abc.com/find/{q}'}}
cu = lambda u: W.category_url(u, sites)
assert cu('https://abc.com/#danhmuc=a%20b') == 'https://abc.com/find/a+b'
assert cu('https://s.taobao.com/search?page=2&q=cu&tab=all#danhmuc=%E9%9E%8B') == 'https://s.taobao.com/search?q=%E9%9E%8B&tab=all'
assert cu('https://www.taobao.com/#danhmuc=ao') == 'https://s.taobao.com/search?q=ao'
assert cu('https://la.com/tim?query=old&page=3#danhmuc=new') == 'https://la.com/tim?query=new'
assert cu('https://la.com/a#top') == 'https://la.com/a#top'
r = job('https://la.com/#danhmuc=ao')
assert r['STATUS'] == 'FAILED' and 'cột C' in r['ERROR MESSAGE'], r

# 5. lỗi bất ngờ trong 1 link: link đó FAILED, worker chạy tiếp link sau (trước đây sập lặp vô hạn)
W.time = types.SimpleNamespace(sleep=lambda s: None, time=W.time.time)
real, calls = wk.run_job, []
def boom(j):
    calls.append(j['url'])
    if 'one' in j['url']:
        raise ModuleNotFoundError('thiếu file')
    book.queue_update(j['row'], STATUS='COMPLETE')
wk.run_job = boom
use(Sihi())
for name in ('one', 'two'):
    Q.data.append([name, 'b', 'X', f'https://{name}.com/', '2', 'QUEUED', 'now', '', '', '', '', '', ''])
assert wk.run() == 0 and calls == ['https://one.com/', 'https://two.com/'], calls
assert [x[5] for x in Q.data[-2:]] == ['FAILED', 'COMPLETE'] and 'thiếu file' in Q.data[-2][10]
wk.run_job = real

# 6. bấm HUỶ đúng lúc worker nhận link: không bị ghi đè thành RUNNING
Q.data.append(['race', 'b', 'X', 'https://race.com/', '2', 'QUEUED', 'now', '', '', '', '', '', ''])
real_rows = book.queue_rows
def rows_then_cancel():
    out = real_rows(); Q.data[-1][5] = 'CANCELLED'; return out
book.queue_rows = rows_then_cancel
assert book.claim_next('t') is None and Q.data[-1][5] == 'CANCELLED'
book.queue_rows = real_rows

# 7. Chrome (Taobao): lỗi giữa trang vẫn trả phần đã đọc, rồi mới báo lỗi
card = lambda i: (f'<li class="doubleCardWrapper"><a href="https://item.taobao.com/item.htm?id={i}"><img src="https://img.alicdn.com/{i}.jpg">'
                  f'<span class="title">Áo {i}</span><span class="price">¥12</span></a></li>')
class FakeBridge:
    def __init__(self, bad): self.bad, self.seen = bad, []
    def request(self, ctx, url, kind, n):
        if kind == 'tb':
            return {'html': ''.join(card(i) for i in (101, 102, 103)), 'pager': [1, 1, False]}
        self.seen.append(url[-3:])
        if url.endswith(self.bad):
            raise LoginRequiredError('hết giờ')
        return {'html': '<div></div>', 'album': []}
def chrome_ctx(**k):
    return Ctx(types.SimpleNamespace(wait=lambda: None), {'type': 'taobao', 'page_range': 'p1:1'}, 'TAOBAO', lambda: False, lambda m: None, **k)
got, err = [], None
b = FakeBridge('103')
try:
    for res in chrome52.pages(b, 'https://s.taobao.com/search?q=a', chrome_ctx()):
        got.append(res)
except LoginRequiredError as e:
    err = e
assert err and len(got) == 1 and got[0].partial and [p.product_id for p in got[0].products] == ['101', '102'], (got, err)
b = FakeBridge('none')
got = list(chrome52.pages(b, 'https://s.taobao.com/search?q=a', chrome_ctx(
    resume={'page': 0, 'next': 'x', 'partial': True}, done_ids={'101', '102'})))
assert b.seen == ['103'] and not got[0].partial, b.seen

# 8. cầu nối chỉ nhận web https công khai
ok = chrome52.allowed_page
assert ok('https://shop.com/a?b=1')
assert not any(ok(u) for u in ('http://shop.com/', 'https://localhost/', 'https://10.0.0.1/', 'https://u:p@shop.com/',
                               'https://shop.com:8443/', 'file:///c:/x', 'https://nas.local/'))

# 9. AI miễn phí quá tải: chỉ thử 1 lần, 2 sản phẩm lỗi thì nghỉ AI, việc cào không phải chờ
import tempfile
from crawler import ai as AI
slept, posts = [], []
cli = AI.OpenRouterAI('k', ['a/b:free'], sleep=slept.append)
cli.session = types.SimpleNamespace(post=lambda *a, **k: posts.append(1) or types.SimpleNamespace(
    status_code=429, json=lambda: {'error': {'message': 'busy'}}))
says = []
aw = types.SimpleNamespace(state_dir=tempfile.mkdtemp(), sites={'x': {'ai_model': ['a/b:free']}}, say=says.append)
real_make, AI.make_ai = AI.make_ai, lambda *a, **k: cli
real_time, album53.time = album53.time, types.SimpleNamespace(sleep=lambda s: None, time=__import__('time').time, monotonic=__import__('time').monotonic)
for n in range(6):
    info = {'album': [], 'skuAlbums': [{'key': f'{n}{c}', 'label': c, 'album': [f'https://cbu01.alicdn.com/{n}{c}.jpg']} for c in 'ab']}
    groups, waiting = album53.prepare(aw, info, lambda: False)
    assert len(groups) == 2 and not waiting, groups        # vẫn ra đủ từng lựa chọn
assert len(posts) == 2 and not slept, (posts, slept)
assert any('busy' in m for m in says) and any('tạm nghỉ AI' in m for m in says), says
# AI treo không trả lời: quá giờ thì bỏ
hang = __import__('threading').Event()
cli.chat = lambda content: hang.wait(20) or {}
album53.AI_WAIT, aw.album_off_until = 1, 0
assert album53.separate(aw, ['https://cbu01.alicdn.com/h1.jpg', 'https://cbu01.alicdn.com/h2.jpg'], lambda: False)[1] is True
assert any('TimeoutError' in m for m in says), says
hang.set()
AI.make_ai, album53.time = real_make, real_time
print('V5.8 OK')
