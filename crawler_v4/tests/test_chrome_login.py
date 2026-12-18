"""Tiện ích Chrome52 THẬT chạy trong Chromium + cầu nối thật, với web giả cần đăng nhập (https://shop.test).
Dùng bản sao tiện ích, cổng riêng và khoá riêng: không đụng worker đang chạy.
Cú bấm cấp quyền của Chrome không tự động hoá được: web shop.test được cấp sẵn trong bản sao manifest,
còn other.test không cấp để kiểm tra tiện ích có dừng lại chờ bấm hay không."""
import json, os, shutil, sys, tempfile, threading, time, types
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from playwright.sync_api import sync_playwright
from crawler import chrome52
from crawler.adapters import Ctx, HtmlAdapter
from crawler.fetcher import Page

PORT = 18977
chrome52.beep = lambda: None
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
tmp = tempfile.mkdtemp(prefix='crawler_ext_')
ext = os.path.join(tmp, 'ext')
os.makedirs(ext)
js = open(os.path.join(root, 'Chrome52', 'worker.js'), encoding='utf-8').read()
assert js.count('18752') == 1
open(os.path.join(ext, 'worker.js'), 'w', encoding='utf-8').write(js.replace('18752', str(PORT)))
man = json.load(open(os.path.join(root, 'Chrome52', 'manifest.json'), encoding='utf-8'))
assert man['optional_host_permissions'] == ['https://*/*'] and 'https://*/*' not in man['host_permissions']
man['host_permissions'].append('https://shop.test/*')
json.dump(man, open(os.path.join(ext, 'manifest.json'), 'w', encoding='utf-8'), ensure_ascii=False)
bridge = chrome52.Bridge(ext, PORT)

state = {'in': False}
LOGIN = '<html><title>Login</title><body><form><input name=u><input type=password value="secret-pw"></form></body></html>'


def listing(n):
    cards = ''.join(f'<div class="card"><a href="/products/shoe-{n}{i}"><img src="/i/{n}{i}.jpg"><h3>Nike Shoe {n}{i}</h3></a>'
                    f'<span class="price">$1{n}{i}</span></div>' for i in range(4))
    nxt = '<a rel="next" href="/list?page=2">Next</a>' if n == 1 else ''
    return f'<html><title>Shop</title><body>{cards}{nxt}<input name="token" value="secret-token"><script>var t="secret-js"</script></body></html>'


def serve(route):
    u = route.request.url
    if u.endswith('.jpg') or 'favicon' in u:
        return route.fulfill(status=404, body='')
    path = u.split('shop.test', 1)[-1]
    if path.startswith('/list'):
        body = listing(2 if 'page=2' in path else 1) if state['in'] else '<script>location.href="/login"</script>'
    else:
        body = LOGIN if path.startswith('/login') else '<html><body><h1>Home</h1></body></html>'
    route.fulfill(status=200, content_type='text/html; charset=utf-8', body=body)


logs, out, sent = [], {}, []
fetcher = types.SimpleNamespace(wait=lambda *a: None,
                                http_get=lambda url, **k: Page(url, 200, LOGIN, 'https://shop.test/login'))
real_request = bridge.request
def spy(*a):
    data = real_request(*a)
    sent.append(data)
    return data
bridge.request = spy


def scan(url, stop=lambda: False):
    ctx = Ctx(fetcher, {'type': 'html'}, 'SHOP', stop, logs.append, chrome=bridge)
    try:
        out['pages'] = list(HtmlAdapter(ctx).pages(url))
    except Exception as e:
        out['err'] = e


def drive(page, thread, until, limit=60):
    end = time.time() + limit
    while not until() and time.time() < end:
        page.wait_for_timeout(200)          # giữ Playwright xử lý route trong lúc chờ
    assert until(), (logs, out)


with sync_playwright() as pw:
    c = pw.chromium.launch_persistent_context(os.path.join(tmp, 'profile'), channel='chromium', headless=True,
                                              args=[f'--disable-extensions-except={ext}', f'--load-extension={ext}'])
    try:
        c.route('https://shop.test/**', serve)
        p0 = c.pages[0]
        # 1. chưa đăng nhập -> chờ người dùng -> đăng nhập xong web về trang chủ -> tự quay lại link -> đọc đủ 2 trang
        t = threading.Thread(target=scan, args=('https://shop.test/list',), daemon=True)
        t.start()
        drive(p0, t, lambda: any('đăng nhập / xác minh' in m for m in logs))
        tab = next(p for p in c.pages if p.url.endswith('/login'))
        state['in'] = True
        tab.goto('https://shop.test/')
        drive(p0, t, lambda: not t.is_alive())
        assert 'err' not in out, out
        names = [[p.name for p in r.products] for r in out['pages']]
        assert [len(x) for x in names] == [4, 4] and 'Nike Shoe 10' in names[0] and 'Nike Shoe 20' in names[1], names
        assert out['pages'][0].products[0].price in (110, 110.0), out['pages'][0].products[0]
        assert sent and not any('secret' in d['html'] for d in sent)      # mật khẩu / token / script không rời Chrome
        drive(p0, t, lambda: not any('shop.test' in p.url for p in c.pages), 10)      # tab tự đóng

        # 2. web chưa được cấp quyền: không mở tab, chờ bấm; DỪNG thì thoát
        logs.clear(); out.clear()
        halt = {'v': False}
        t = threading.Thread(target=scan, args=('https://other.test/list', lambda: halt['v']), daemon=True)
        t.start()
        drive(p0, t, lambda: any('cho phép đọc other.test' in m for m in logs))
        assert not any('other.test' in p.url for p in c.pages)
        halt['v'] = True
        drive(p0, t, lambda: not t.is_alive(), 15)
        assert out.get('pages') == [], out
    finally:
        c.close()
bridge.server.shutdown()
shutil.rmtree(tmp, ignore_errors=True)
print('CHROME LOGIN OK')
