"""QUÉT TIẾP (CONTINUE) end to end: worker + fake sheets + TangmaAdapter, and the html page checkpoint."""
import os, sys, types, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import test_tangma as T                     # builders + fake pages of the real tangma layout (its own asserts run too)
from crawler import worker as W, sheets as S
from crawler.adapters import HtmlAdapter, Ctx, PageResult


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
        m = re.match(r'([A-Z]+)(\d+)', a1)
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


class FakeBook(S.Book):
    def __init__(self):
        self.ws = {n: FakeWS(h) for n, h in S.SCHEMAS.items()}
        self.control = FakeWS(['RUN', 'SOURCE', 'COLLECTION URL', 'NORMALIZED URL', 'STATUS', 'TOTAL PRODUCTS',
                               'LAST SUCCESSFUL SCAN', 'LAST ATTEMPT', 'ERROR MESSAGE', 'SCAN ID'])
        self.control.data.append(['TRUE', '', T.CAT, ''])
        self._stop_cache = (0.0, '')
    def stop_requested(self, n, every=0):
        return super().stop_requested(n, every=0)


book = FakeBook()
Q = book.ws[S.QUEUE]


class StopAfter(T.FakeFetcher):
    """Simulates the menu STOP once the first group (2 pages) has been read."""
    page_timeout = http_timeout = 60
    _headed = False
    stop_on = ''
    def http_get(self, url, **kw):
        pg = super().http_get(url, **kw)
        if self.stop_on and url.endswith(self.stop_on):
            Q.data[-1][5] = 'STOP_REQUESTED'
        return pg
    def close(self): pass
    def close_browser(self): pass


wk = W.Worker.__new__(W.Worker)
wk.args = types.SimpleNamespace(one_row_per_size=False, keep_view=False, watch=False, headed=False, poll=10)
wk.log_file = os.path.join(tempfile.gettempdir(), 'crawler_test_continue.log')
wk.sites = W.load_sites(os.path.join(os.path.dirname(HERE), 'sites.json'))
wk.state_dir = tempfile.mkdtemp(prefix='crawler_state_')
wk.book = book

# ---- run 1: normal scan, STOP after group 1
wk.fetcher = StopAfter(T.pages)
wk.fetcher.stop_on = 'product_436258_1.html?path=x'
Q.data.append(['J1', 'B1', 'TANGMA', T.CAT, '2', 'QUEUED', 'now', '', '', '', '', ''])
wk.run_job(book.claim_next('t'))
assert Q.data[1][5] == 'STOPPED (ĐÃ LƯU)', Q.data[1]
view = book.ws[S.VIEW].data[1:]
assert [r[4] for r in view] == ['TM-436258'], view
assert len(view[0][10].split('\n')) == 3

# ---- run 2: QUÉT TIẾP -> group 1 not opened again, the 2 others added, VIEW kept
wk.fetcher = StopAfter(T.pages)
Q.data.append(['J2', 'B2', 'TANGMA', T.CAT, '2', 'QUEUED', 'now', '', '', '', '', 'CONTINUE'])
wk.run_job(book.claim_next('t'))
calls = wk.fetcher.calls
assert not any('product_436258_' in c for c in calls), calls
q2 = Q.data[2]
assert q2[5] == 'COMPLETE | QUÉT TIẾP +2 SP MỚI', q2
assert q2[9] == '3', q2                                      # 1 old + 2 new
view = book.ws[S.VIEW].data[1:]
assert [r[4] for r in view] == ['TM-436258', 'TM-433615', 'TM-402'], [r[4] for r in view]
# group 433615 also had photo (1)_11 of group 1 -> not repeated even though group 1 was not re-read this time
assert view[1][10].split('\n') == ['https://tangma2088.com/upfile/product/202607/Amiri%20M-XXL%20sft730%20(1)_21.jpg'], view[1][10]
assert not any('REMOVED' in ' '.join(r) for r in book.ws[S.CHANGES].data[1:]), 'continue must not mark REMOVED'
assert book.control.data[1][4].startswith('COMPLETE | QUÉT TIẾP'), book.control.data[1]

# ---- run 3: QUÉT TIẾP again, nothing new
wk.fetcher = StopAfter(T.pages)
Q.data.append(['J3', 'B3', 'TANGMA', T.CAT, '2', 'QUEUED', 'now', '', '', '', '', 'CONTINUE'])
wk.run_job(book.claim_next('t'))
assert Q.data[3][5] == 'COMPLETE | QUÉT TIẾP +0 SP MỚI' and Q.data[3][9] == '3', Q.data[3]
assert len(book.ws[S.VIEW].data) == 4

# ---- html adapter: checkpoint 'next' -> continue from the page after
def html_page(n, nxt):
    links = ''.join(f'<a href="/products/p{n}-{i}">Shoe {n}-{i} $1{i}0</a>' for i in range(3))
    return f'<html><body>{links}' + (f'<a rel="next" href="/shop?page={nxt}">Next</a>' if nxt else '') + '</body></html>'

class F:
    def __init__(self): self.calls = []
    def http_get(self, url, **kw):
        self.calls.append(url)
        n = int(url.split('page=')[1]) if 'page=' in url else 1
        return types.SimpleNamespace(status=200, text=html_page(n, n + 1 if n < 4 else 0), final_url=url)

f = F()
cfg = {'type': 'html', 'product_link_regex': r'/products/'}
res = list(HtmlAdapter(Ctx(f, cfg, 'X', lambda: False, lambda m: None,
                           resume={'page': 2, 'next': 'https://x.com/shop?page=3'})).pages('https://x.com/shop'))
assert [r.page_no for r in res] == [3, 4] and f.calls[0].endswith('page=3'), (f.calls, [r.page_no for r in res])
assert res[0].next_url.endswith('page=4') and res[-1].next_url == ''

# ---- heartbeat cell
book.heartbeat('ĐANG CHỜ LINK', force=True)
assert Q.data[0][13].startswith('WORKER ONLINE | ') and Q.data[0][13].endswith('| ĐANG CHỜ LINK'), Q.data[0]
assert Q.data[0][:13] == S.QUEUE_HDR and Q.data[0][12] == "PAGE RANGE", Q.data[0]

print('CONTINUE TESTS OK')
