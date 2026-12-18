"""Taobao search results. Use the visible browser and the listing's own data."""
import json
import re
import time
from urllib.parse import urlsplit, urljoin, parse_qs, parse_qsl, urlencode
from bs4 import BeautifulSoup
from .model import Product
from .fetcher import LoginRequiredError, BlockedError, beep
from .adapters import PageResult

ROOT = 'https://s.taobao.com/search'
HOSTS = ('item.taobao.com','detail.tmall.com','detail.tmall.hk','item.taobao.com.cn')
SALES = re.compile(r'(?:已售|销量)?\s*[\d,.]+(?:万|千)?\+?\s*(?:人付款|人收货|人已付款|人购买|件已售|件成交)|(?:已售|销量)\s*[\d,.]+(?:万|千)?\+?件?')


def pagespec(spec):
    m = re.fullmatch(r'p(\d+):(\d*)', spec or 'p1:')
    if not m:
        raise ValueError('PAGE RANGE sai định dạng')
    a, b = int(m[1]), int(m[2]) if m[2] else None
    if a < 1 or (b is not None and b < a):
        raise ValueError('Khoảng trang không hợp lệ')
    return a, b


def page_url(url, n):
    pairs = [(k,v) for k,v in parse_qsl(urlsplit(url).query,keep_blank_values=True) if k != 'page']
    return ROOT + '?' + urlencode([('page',n)] + pairs)


def link(value, shop=False):
    if not value:
        return ''
    u = urlsplit(urljoin(ROOT,str(value)))
    if u.scheme not in ('http','https') or not u.hostname:
        return ''
    if shop and not u.hostname.endswith(('.taobao.com','.tmall.com','.tmall.hk')):
        return ''
    return u._replace(scheme='https',fragment='').geturl()


def product(pid, href, title, price, image, sold, shop, shop_url):
    if not str(pid).isdigit():
        return
    host = urlsplit(link(href)).hostname
    if host not in HOSTS:
        return
    price = str(price or '').replace(',','').strip().lstrip('¥￥').strip()
    value = float(price) if re.fullmatch(r'\d+(?:\.\d+)?',price) else ''
    name = re.sub('<[^>]+>', '', str(title or '')).strip()
    return Product('TAOBAO',str(pid),name,f'https://{host}/item.htm?id={pid}',
                   price=value,currency='CNY' if value != '' else '',image=link(image),
                   sales_text=str(sold or '').strip(),shop_name=str(shop or '').strip(),
                   shop_url=link(shop_url,True),method='taobao-search')


def add(out,p):
    if not p:
        return
    prev = out.setdefault(p.product_id,p)
    for key in ('name','image','price','currency','sales_text','shop_name','shop_url'):
        if getattr(prev,key) == '':
            setattr(prev,key,getattr(p,key))


def listing_data(body):
    # Search responses may be JSON or JSONP. Never execute script content.
    data = json.loads(body[body.index('{'):body.rindex('}')+1]).get('data',{})
    out = {}
    for item in data.get('itemsArray') or []:
        if not isinstance(item,dict):
            continue
        p = product(item.get('item_id') or item.get('nid') or item.get('itemId'),
                    item.get('auctionURL') or item.get('detail_url') or item.get('url'),
                    item.get('title') or item.get('raw_title'),item.get('price') or item.get('view_price'),
                    item.get('pic_path') or item.get('pic_url') or item.get('picUrl'),
                    item.get('realSales') or item.get('view_sales') or item.get('sold'),
                    item.get('shopName') or item.get('nick'),item.get('shopLink') or item.get('shopUrl'))
        add(out,p)
    return out


def cards(html):
    soup = BeautifulSoup(html,'html.parser')
    out = {}
    for a in soup.select('a[href]'):
        href = link(a['href'])
        u = urlsplit(href)
        if u.hostname not in HOSTS or u.path != '/item.htm':
            continue
        pid = parse_qs(u.query).get('id',[''])[0]
        box = a
        for parent in [a,*list(a.parents)[:5]]:
            if parent.name in ('body','html','[document]') or parent.select_one('a[href*="item.htm"]:nth-of-type(3)'):
                break
            if any(parse_qs(urlsplit(x['href']).query).get('id',[pid])[0] != pid
                   for x in parent.select('a[href*="item.htm"]')):
                break
            box = parent
            if re.search('doubleCardWrapper|itemCardWrapper|Card--|CardWrapper|^item$',' '.join(parent.get('class',[])),re.I):
                break
        def field(selector):
            el = box.select_one(selector)
            return el.get_text('',strip=True) if el else ''
        img = box.select_one('img[class*="mainPic" i], [class*="mainPic" i] img') or box.select_one('img[src*="alicdn.com"],img[data-src],img') or {}
        title = field('[class*="title" i]:not([class*="subTitle" i])') or a.get('title') or img.get('alt')
        content = box.get_text(' ',strip=True)
        price = re.search(r'[¥￥]\s*([\d,]+(?:\.\d+)?)',field('[class*="price" i]') or content)
        whole = field('[class*="priceInt" i]')
        fraction = field('[class*="priceFloat" i]')
        if whole:
            price = re.search(r'([\d,]+(?:\.\d+)?)',whole+fraction)
        if not price:
            price = re.search(r'[¥￥]\s*([\d,]+(?:\.\d+)?)',content)
        sales = field('[class*="realSales" i],[class*="sales" i]')
        match = SALES.search(content)
        seller = box.select_one('a[href*="shop"][href*="taobao.com"],a[href*="tmall.com/shop"],[class*="shop" i] a[href],a[class*="shop" i][href]')
        shop = field('[class*="shopName" i],[class*="shopNick" i]') or (seller.get_text(strip=True) if seller else '')
        add(out,product(pid,href,title,price[1] if price else '',img.get('data-src') or img.get('src'),
                        sales or (match[0] if match else ''),shop,seller.get('href') if seller else ''))
    return out


STATE = r"""() => {
 const visible = e => e && e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden';
 const has = s => [...document.querySelectorAll(s)].some(visible);
 const text = document.body?.innerText || '';
 const pager = [...document.querySelectorAll('[class*="pagin" i], [class*="pager" i], [class*="pageBar" i], [class*="pageNum" i]')].filter(visible);
 const nums = pager.map(e => e.innerText).join(' ').match(/(\d+)\s*\/\s*(\d+)/) || text.match(/(?:^|\n)\s*(\d+)\s*\/\s*(\d+)\s*(?:\n|$)/);
 const total = text.match(/共\s*(\d+)\s*页/);
 const next = [...document.querySelectorAll('button,a,li,[role=button]')].find(e=>visible(e) && /^(下一页|Next)$/i.test((e.title||e.getAttribute('aria-label')||e.innerText).trim()));
 return {current: nums ? +nums[1]:0, total:nums ? +nums[2]:total ? +total[1]:0,
  next:next ? !(next.disabled || next.closest('[disabled],[aria-disabled=true],[class*="disabled" i]')):null,
  gate: /passport|login\.|\/login|punish|captcha/i.test(location.host+location.pathname)
    || has('iframe[src*="login"],iframe[src*="punish"],iframe[src*="captcha"],iframe[src*="baxia"],#baxia-dialog-content,input[type=password],#nocaptcha,.nc-container')
    || /drag the slider to verify|verify to ensure normal access|滑动验证|请拖动滑块|请登录后|扫码登录|登录后查看更多|访问受限/i.test(text),
  items:has('a[href*="item.htm"]'), height:document.documentElement.scrollHeight};
}"""


class TaobaoAdapter:
    def __init__(self,ctx):
        self.ctx = ctx

    def state(self,tab):
        from playwright.sync_api import Error
        try:
            state = tab.evaluate(STATE)
            for frame in tab.frames:
                if frame == tab.main_frame or not frame.frame_element().is_visible():
                    continue
                if frame.evaluate(r"""() => /drag the slider to verify|verify to ensure normal access|请拖动滑块|滑动验证/i.test(document.body?.innerText || '')"""):
                    state['gate'] = True
                    break
            return state
        except Error as exc:
            if tab.is_closed() or not any(word in str(exc).lower() for word in
                    ('navigation','context was destroyed','detached','cannot find context')):
                raise
            return None

    def wait_results(self,tab,url,n,interrupted=False):
        ctx = self.ctx
        deadline = time.monotonic()+25
        expected = parse_qs(urlsplit(url).query).get('q')
        waiting = False
        good = 0
        while time.monotonic()<deadline:
            if ctx.should_stop():
                return False
            state = self.state(tab)
            if interrupted or (state and state['gate']):
                interrupted = False
                good = 0
                if not waiting:
                    waiting = True
                    deadline = time.monotonic()+max(600,ctx.fetcher.verify_timeout)
                    tab.bring_to_front()
                    beep()
                    ctx.log(f'Taobao đang chờ xác minh. Sau khi hoàn tất, trở về trang tìm kiếm {n} trong cùng tab. Worker không tự tải lại.')
            elif state and state['items']:
                u = urlsplit(tab.url)
                args = parse_qs(u.query)
                current = str(state['current'] or args.get('page',['1'])[0])
                valid = (u.hostname=='s.taobao.com' and u.path.rstrip('/')=='/search'
                         and args.get('q')==expected and current==str(n))
                good = good+1 if valid else 0
                if good >= (3 if waiting else 1):
                    if waiting:
                        ctx.log('Đã thấy kết quả đúng trang. Tiếp tục trên tab hiện tại.')
                    return True
            else:
                good = 0
            tab.wait_for_timeout(800)
        if waiting:
            raise LoginRequiredError('Hết thời gian chờ xác minh hoặc chưa trở về đúng trang tìm kiếm Taobao.')
        raise BlockedError('Không thấy kết quả Taobao. Kiểm tra trang xác minh hoặc cấu trúc trang.')

    def read(self,url,n):
        ctx = self.ctx
        f = ctx.fetcher
        f.wait()
        f._launch(True)
        tab = f.page
        api = {}
        def response(r):
            if not (urlsplit(r.url).hostname or '').endswith('.taobao.com') or 'search' not in r.url.lower():
                return
            if r.request.resource_type not in ('fetch','xhr','script'):
                return
            try:
                api.update(listing_data(r.text()))
            except Exception:
                pass  # Other responses are unrelated. DOM remains authoritative.
        tab.on('response',response)
        try:
            tab.goto(url,wait_until='domcontentloaded')
            if not self.wait_results(tab,url,n):
                return None
            out = {}
            stable = 0
            for _ in range(80):
                if ctx.should_stop():
                    return None
                tab.wait_for_timeout(400)
                s = self.state(tab)
                if s is None or s['gate']:
                    if not self.wait_results(tab,url,n,True):
                        return None
                    out.clear()
                    stable = 0
                    continue
                for p in cards(tab.content()).values():
                    add(out,p)
                bottom = tab.evaluate('''() => {window.scrollBy(0,innerHeight*0.85);
                    return scrollY+innerHeight >= document.documentElement.scrollHeight-8}''')
                stable = stable+1 if bottom else 0
                if stable >= 3:
                    break
            else:
                raise RuntimeError('Trang chưa tải hết sau 80 lần cuộn')
            actual = urlsplit(tab.url)
            params = parse_qs(actual.query)
            expected = parse_qs(urlsplit(url).query)
            current = s['current'] or int(params.get('page',['1'])[0])
            if actual.hostname != 's.taobao.com' or current != n or params.get('q') != expected.get('q'):
                raise RuntimeError('Taobao trả sai trang yêu cầu')
            for pid in out.keys() & api.keys():
                add(out,api[pid])
            if not out:
                raise RuntimeError('Không xác định được ID sản phẩm')
            return out,s
        finally:
            tab.remove_listener('response',response)

    def pages(self,url):
        ctx = self.ctx
        n,end = pagespec(ctx.cfg.get('page_range'))
        if ctx.resume and ctx.resume.get('next'):
            n = max(n,int(ctx.resume['page'])+1)
        seen = set()
        while not ctx.should_stop():
            current = page_url(url,n)
            result = self.read(current,n)
            if result is None:
                return
            rows,state = result
            ids = frozenset(rows)
            if ids in seen:
                raise RuntimeError('Taobao lặp lại trang cũ. Dừng để tránh bỏ sót dữ liệu.')
            seen.add(ids)
            last = (end is not None and n >= end) or (state['total'] and n >= state['total'])
            if not state['total'] and state['next'] is False:
                last = True
            unknown = not last and not state['total'] and state['next'] is None and end is None
            yield PageResult(n,current,list(rows.values()),next_url='' if last else page_url(url,n+1))
            if last:
                return
            if unknown:
                raise RuntimeError('Chưa đọc được phân trang. Đã lưu trang hiện tại, cần kiểm tra HTML hoặc nhập trang cuối.')
            n += 1
