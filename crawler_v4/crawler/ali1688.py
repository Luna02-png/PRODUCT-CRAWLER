"""1688 desktop search and supplier catalogue. Read visible price bands."""
import re
import time
from urllib.parse import urlsplit,urljoin
from bs4 import BeautifulSoup
from .adapters import PageResult
from .model import Product
from .taobao import pagespec
from .fetcher import LoginRequiredError,beep


def listing_url(url,n):
    u=urlsplit(url)
    search=u.hostname=='s.1688.com'
    path=u.path
    if not search and path.rstrip('/') in ('','/page/index.htm'):
        path='/page/offerlist.htm'
    params=[v for v in u.query.split('&') if v and v.split('=')[0] not in
            ('beginPage','pageNum','page','currentPage','spm')]
    if n:
        params.append(('beginPage' if search else 'pageNum')+'='+str(n))
    return u._replace(path=path,query='&'.join(params),fragment='').geturl()


def offers(html,url):
    soup=BeautifulSoup(html,'html.parser')
    out={}
    for a in soup.select('a[href*="/offer/"],[data-offer-id],[data-offerid]'):
        href=urljoin(url,a.get('href',''))
        m=re.fullmatch(r'/offer/(\d+)\.html?',urlsplit(href).path)
        pid=m[1] if m and urlsplit(href).hostname=='detail.1688.com' else a.get('data-offer-id') or a.get('data-offerid','')
        if not pid.isdigit():
            continue
        box=a
        for parent in list(a.parents)[:5]:
            if parent.name in ('body','html','[document]'):
                break
            if any(x!=pid for x in re.findall(r'/offer/(\d+)\.htm',str(parent))):
                break
            box=parent
            if parent.name=='li' or parent.has_attr('data-offer-id'):
                break
        def field(css):
            el=box.select_one(css)
            return el.get_text(' ',strip=True) if el else ''
        img=box.select_one('img') or {}
        p=out.setdefault(pid,Product('1688',pid,'',f'https://detail.1688.com/offer/{pid}.html',method='1688'))
        p.name=p.name or field('[class*="title" i],h2,h3') or a.get('title') or img.get('alt') or a.get_text(' ',strip=True)
        src=img.get('data-src') or img.get('data-lazyload-src') or img.get('src')
        if src and urljoin(url,src).startswith(('https://','http://')):
            p.image=p.image or urljoin(url,src)
        p.sales_text=p.sales_text or field('[class*="sales" i],[class*="deal" i],[class*="sold" i]')
        p.shop_name=p.shop_name or field('[class*="company" i],[class*="shopName" i]')
        for shop in box.select('a[href]'):
            shopurl=urljoin(url,shop['href'])
            if supplier(shopurl):
                p.shop_url=shopurl
                p.shop_name=p.shop_name or shop.get_text(' ',strip=True)
                break
        if supplier(url):
            p.shop_url=urlsplit(url)._replace(path='/',query='',fragment='').geturl()
        price=re.search(r'[¥￥]\s*(\d+(?:\.\d+)?)',box.get_text(' ',strip=True))
        if price:
            p.price=float(price[1])
            p.currency='CNY'
    return out


def supplier(url):
    u=urlsplit(url)
    return u.scheme=='https' and (u.hostname or '').endswith('.1688.com') and u.hostname.split('.')[0] not in ('www','detail','s','login','offer','cbu')


MONEY=re.compile(r'[¥￥]\s*(\d+(?:\.\d+)?)')
QTY=re.compile(r'(?:≥|>=|>)?\s*\d+(?:\.\d+)?(?:\s*[-~至–—]\s*\d+(?:\.\d+)?)?\s*(?:件|套|个|双|条|包|米|公斤|千克|箱|盒|只|码|张|克|斤|袋|台|顶|批|件起批)(?:起批|以上)?')


def tiers(html):
    soup=BeautifulSoup(html,'html.parser')
    rows=[]
    for el in soup.select('li,tr,table,[class*="price" i],[class*="range" i],[class*="ladder" i],[class*="tier" i],[class*="step" i]'):
        t=el.get_text(' ',strip=True)
        if len(t)>1200:
            continue
        money=MONEY.findall(t)
        qty=QTY.findall(MONEY.sub(' ',t))
        if not money or len(money)!=len(qty) or re.search(r'[¥￥]\s*\d+(?:\.\d+)?\s*[-~至]\s*\d',t):
            continue
        for q,v in zip(qty,money):
            line=q.strip()+' → ¥'+v
            if line not in rows:
                rows.append(line)
    return '\n'.join(rows)


GATE="""() => /punish|captcha|login\\.|passport\\.|\\/login/i.test(location.hostname+location.pathname)
 || [...document.querySelectorAll('input[type=password],iframe[src*="login"],iframe[src*="punish"],#nocaptcha,.nc-container')].some(e=>e.getClientRects().length)
 || /请拖动滑块|滑动验证|请登录后|扫码登录|访问受限/.test(document.body?.innerText||'')"""
PAGER=r"""() => {
 const els=[...document.querySelectorAll('[class*="pagin" i],[class*="pager" i],[class*="page-" i],.page')].filter(e=>e.getClientRects().length)
 const t=els.map(e=>e.innerText).join(' ');
 const m=t.match(/(\d+)\s*\/\s*(\d+)/), total=t.match(/共\s*(\d+)\s*页/);
 const cur=els.map(e=>e.querySelector('[aria-current=page],.current,.active,.fui-current,.selected,[class*="current" i]')).find(e=>e&&/^\d+$/.test(e.innerText.trim()));
 const next=[...document.querySelectorAll('button,a,li,span')].find(e=>e.getClientRects().length && /^(下一页|Next)$/i.test((e.title||e.innerText||'').trim()));
 return [m?+m[1]:cur?+cur.innerText:0,m?+m[2]:total?+total[1]:0,next? !next.closest('[disabled],[aria-disabled=true],[class*="disabled" i]'):null]
}"""


class Adapter:
    def __init__(self,ctx):
        self.ctx=ctx

    def ready(self,tab,url,detail=False):
        f=self.ctx.fetcher
        f.wait()
        tab.goto(url,wait_until='domcontentloaded')
        end=time.monotonic()+25
        waiting=False
        while time.monotonic()<end:
            if self.ctx.should_stop():
                return False
            tab.wait_for_timeout(650)
            if tab.evaluate(GATE):
                if not waiting:
                    waiting=True
                    tab.bring_to_front()
                    beep()
                    self.ctx.log('1688 đang chờ đăng nhập / xác minh. Quay lại trang vừa mở sau khi hoàn tất.')
                    end=time.monotonic()+max(600,f.verify_timeout)
                continue
            u=urlsplit(tab.url)
            expected=urlsplit(url)
            if u.hostname!=expected.hostname or (detail and u.path!=expected.path):
                continue
            if detail:
                if tab.locator('h1,[class*="price" i]').count():
                    tab.wait_for_timeout(1200)
                    if not tab.evaluate(GATE):
                        return True
            elif tab.locator('a[href*="/offer/"],[data-offer-id],[data-offerid]').count():
                return True
        if waiting:
            raise LoginRequiredError('1688 chưa xác nhận được phiên đăng nhập')
        raise RuntimeError('Không thấy dữ liệu 1688 tại '+urlsplit(url).path)

    def pages(self,url):
        c=self.ctx
        n,end=pagespec(c.cfg.get('page_range'))
        if c.resume and c.resume.get('next'):
            n=max(n,int(c.resume['page'])+1)
        c.fetcher._launch(True)
        tab=c.fetcher.page
        detail=c.fetcher.tab('1688-detail')
        history=set()
        done=set()
        while not c.should_stop():
            current=listing_url(url,n)
            if not self.ready(tab,current):
                return
            stable=0
            rows={}
            for _ in range(100):
                if c.should_stop():
                    return
                if tab.evaluate(GATE):
                    raise LoginRequiredError('Cần xác minh lại 1688')
                rows.update(offers(tab.content(),current))
                bottom=tab.evaluate('() => {window.scrollBy(0,innerHeight*.85);return scrollY+innerHeight>=document.documentElement.scrollHeight-5}')
                stable=stable+1 if bottom else 0
                if stable>=3:
                    break
                tab.wait_for_timeout(450)
            else:
                raise RuntimeError('Chưa tải hết danh sách 1688')
            pos,total,nxt=tab.evaluate(PAGER)
            if (pos and pos!=n) or (n>1 and not pos and not history):
                raise RuntimeError(f'Không xác nhận được trang {n}. Kiểm tra phân trang 1688.')
            key=frozenset(rows)
            if not key or key in history:
                raise RuntimeError('Trang 1688 trống hoặc lặp lại')
            history.add(key)
            products=[]
            for pid,p in rows.items():
                if pid in done:
                    continue
                if not self.ready(detail,p.url,True):
                    return
                for attempt in range(4):
                    if detail.evaluate(GATE):
                        raise LoginRequiredError('Cần xác minh trang giá 1688')
                    html=detail.evaluate("""() => {const b=document.body.cloneNode(true);
                    b.querySelectorAll('script,style,nav,footer,[hidden],[class*="recommend" i]').forEach(e=>e.remove());
                    return b.innerHTML}""")
                    p.tiers=tiers(html)
                    if p.tiers:
                        break
                    detail.wait_for_timeout(600)
                doc=BeautifulSoup(html,'html.parser')
                for a in doc.select('a[href]'):
                    href=urljoin(p.url,a['href'])
                    if supplier(href):
                        p.shop_url=p.shop_url or href
                        p.shop_name=p.shop_name or a.get_text(' ',strip=True)
                        if p.shop_name:
                            break
                if doc.h1:
                    p.name=doc.h1.get_text(' ',strip=True) or p.name
                p.tier_status='Đã đọc '+str(len(p.tiers.splitlines()))+' mức' if p.tiers else 'Chưa ghép được giá và số lượng'
                if p.tiers and p.price=='':
                    p.price=float(MONEY.search(p.tiers)[1])
                    p.currency='CNY'
                products.append(p)
                done.add(pid)
                if len(products)==c.cfg.get('sample_limit'):
                    break
            last=(end and n>=end) or (total and n>=total) or (not total and nxt is False)
            yield PageResult(n,current,products,next_url='' if last else listing_url(url,n+1))
            if last:
                return
            if not end and not total and nxt is None:
                raise RuntimeError('Không xác định được trang cuối 1688. Kiểm tra phân trang.')
            n+=1
