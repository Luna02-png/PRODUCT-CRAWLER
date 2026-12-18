"""Loopback-only bridge. Only one pending request per Windows worker."""
import json, secrets, time, threading, re
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import urlsplit
from bs4 import BeautifulSoup
from . import ali1688 as ali, taobao as tb
from .adapters import PageResult
from .fetcher import LoginRequiredError,beep


VERIFY_S = 1800          # chờ người dùng đăng nhập / xác minh / cấp quyền trong Chrome


def allowed_page(url):
    """Web bất kỳ (kind='page'): chỉ https công khai. Tiện ích còn đòi người dùng cấp quyền cho từng web."""
    from .worker import bad_url
    u=urlsplit(url)
    return u.scheme=='https' and u.netloc.lower()==u.hostname and '\\' not in url and not bad_url(url)


def allowed(url):
    u=urlsplit(url)
    if u.scheme!='https' or u.netloc!=u.hostname or '\\' in url or '%' in u.path or '..' in u.path:
        return False
    if u.hostname in ('item.taobao.com','detail.tmall.com','detail.tmall.hk'):
        return u.path=='/item.htm' and bool(re.fullmatch(r'id=\d+',u.query))
    if u.hostname=='s.taobao.com':
        return u.path.rstrip('/')=='/search'
    if u.hostname=='s.1688.com':
        return u.path=='/selloffer/offer_search.htm'
    if u.hostname=='detail.1688.com':
        return bool(re.fullmatch(r'/offer/\d+\.html',u.path))
    return bool(re.fullmatch(r'[a-z0-9-]+\.1688\.com',u.hostname or '') and
                re.fullmatch(r'/page/offerlist[\w.-]*\.htm[l]?/?',u.path))


class Bridge:
    def __init__(self,folder,port=18752):
        key=Path(folder)/'pair.js'
        if not key.exists():
            key.write_text('const PAIR="'+secrets.token_hex(32)+'";',encoding='ascii')
        token=key.read_text(encoding='ascii').split('"')[1]
        if not re.fullmatch('[a-f0-9]{64}',token):
            raise ValueError('Khóa ghép nối lỗi')
        self.pending=None
        self.lock=threading.Lock()
        bridge=self
        class Handler(BaseHTTPRequestHandler):
            def setup(self):
                super().setup()
                self.connection.settimeout(6)
            def log_message(self,*args):
                pass
            def do_POST(self):
                if (self.path!='/v52' or self.headers.get('Host')!=f'127.0.0.1:{port}'
                    or not re.fullmatch('chrome-extension://[a-p]{32}',self.headers.get('Origin',''))
                    or not secrets.compare_digest(self.headers.get('X-Pair','').encode(),token.encode())):
                    return self.send_error(403)
                try:
                    length=int(self.headers['Content-Length'])
                    if not 0<length<=8000000:
                        raise ValueError()
                    msg=json.loads(self.rfile.read(length))
                    if not isinstance(msg,dict):
                        raise ValueError()
                except Exception:
                    return self.send_error(400)
                with bridge.lock:
                    task=bridge.pending
                    reply={'ok':True}
                    if task and not task['done'].is_set():
                        if msg.get('id')==task['id']:
                            if 'gate' in msg:
                                task['why']=str(msg.get('why',''))
                                task['gate']=bool(msg['gate'])
                            if 'html' in msg or 'error' in msg:
                                task['result']=msg
                                task['done'].set()
                            reply['active']=True
                        elif not msg.get('id'):
                            reply.update({k:task[k] for k in ('id','url','kind','n','batch','endPage')})
                            task['claimed']=True
                raw=json.dumps(reply).encode()
                self.send_response(200)
                self.send_header('Content-Type','application/json')
                self.send_header('Content-Length',str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
        self.server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
        threading.Thread(target=self.server.serve_forever,daemon=True).start()

    def request(self,ctx,url,kind,n):
        if kind=='page':
            if not allowed_page(url):
                raise ValueError('Chỉ nhận link https công khai.')
        elif not allowed(url):
            raise ValueError('V5.2 chỉ nhận link tìm kiếm hoặc danh sách sản phẩm shop 1688 được hỗ trợ.')
        task=dict(id=secrets.token_hex(16),url=url,kind=kind,n=n,batch=ctx.cfg.get('_batch',''),endPage=ctx.cfg.get('_end'),done=threading.Event(),gate=False,why='',claimed=False)
        budget=1200 if kind=='detail' else 150
        start=time.monotonic()
        end=start+budget
        notified=None
        reporter=getattr(getattr(ctx,'worker',None),'progress',None)
        with self.lock:
            self.pending=task
        try:
            while not task['done'].wait(.6):
                if ctx.should_stop():
                    return None
                if task['gate'] and notified!=task['why']:
                    beep()
                    text=(f'Chrome đang chờ bạn bấm biểu tượng Product Crawler để cho phép đọc {urlsplit(url).hostname}.'
                          if task['why']=='permission' else 'Chrome đang chờ bạn đăng nhập / xác minh trong tab vừa mở.')
                    ctx.log(f'{text} Tối đa {VERIFY_S//60} phút.')
                    if reporter:
                        reporter.emit(force=True,THÔNG_BÁO='⚠ '+text)
                    end=time.monotonic()+VERIFY_S
                    notified=task['why']
                elif not task['gate'] and notified is not None:
                    # xác minh xong: tính lại thời gian đọc trang từ đầu
                    end=time.monotonic()+budget
                    notified=None
                    if reporter:
                        reporter.emit(force=True,THÔNG_BÁO='Đã xác minh, đọc tiếp')
                if not task['claimed'] and time.monotonic()>start+75:
                    raise RuntimeError('Chrome chưa kết nối. Mở Chrome và bấm biểu tượng Product Crawler.')
                if time.monotonic()>end:
                    if task['gate']:
                        raise LoginRequiredError('Hết thời gian chờ xác minh trên Chrome')
                    raise RuntimeError('Chrome chưa trả kết quả. Kiểm tra tab đang quét.')
            data=task['result']
            if data.get('error'):
                raise RuntimeError(str(data['error'])[:220])
            coverage=data.get('coverage')
            if kind=='detail':
                if not coverage or coverage.get('found')!=coverage.get('read'):
                    raise RuntimeError('Tiện ích chưa xác nhận đã đọc hết lựa chọn. Kiểm tra phiên bản tiện ích.')
                ctx.log(f"Album: {coverage['read']}/{coverage['found']} lựa chọn đã xử lý, {coverage.get('withImages','?')} có ảnh, {coverage.get('unconfirmed','?')} chưa xác nhận đổi album, {len(data.get('album',[]))} ảnh tổng.")
            if data.get('error'):
                raise RuntimeError(str(data['error'])[:220])
            return data
        finally:
            with self.lock:
                self.pending=None


def pages(bridge,url,ctx):
    taobao=ctx.cfg['type']=='taobao'
    build=tb.page_url if taobao else ali.listing_url
    n,end=tb.pagespec(ctx.cfg.get('page_range'))
    if ctx.resume and ctx.resume.get('next'):
        n=max(n,int(ctx.resume['page'])+1)
    redo=set(ctx.done_ids) if ctx.resume and ctx.resume.get('partial') else set()
    ctx.cfg['_batch']=secrets.token_hex(12)
    ctx.cfg['_end']=end
    seen=set()
    saved=set()
    while not ctx.should_stop():
        target=build(url,n)
        ctx.log(f'Chrome thường • trang {n}')
        response=bridge.request(ctx,target,'tb' if taobao else 'ali',n)
        if response is None:
            return
        current,total,nxt=response['pager']
        ctx.log(f"Chrome • yêu cầu {n}, nhận {current or '?'}, tổng {total or '?'}, cách chuyển {response.get('via','URL')}")
        if (current and current!=n) or (n>1 and not current):
            raise RuntimeError(f"Yêu cầu trang {n}, Chrome báo {current or 'không rõ'}. Kiểm tra phiên bản tiện ích.")
        rows=tb.cards(response['html']) if taobao else ali.offers(response['html'],target)
        ids=frozenset(rows)
        if not ids or ids in seen:
            raise RuntimeError('Chrome trả trang trống hoặc lặp. Kiểm tra link và phân trang.')
        seen.add(ids)
        products=[]
        part=lambda:PageResult(n,target,products,partial=True,note='Trang dở: đã lưu phần đọc được')
        reporter=getattr(getattr(ctx,'worker',None),'progress',None)
        for i,(pid,p) in enumerate(rows.items(),1):
            if pid in saved or pid in redo:
                continue
            if ctx.should_stop():
                yield part()
                return
            if reporter:
                reporter.emit(TRANG=f"{n}/{end or total or '?'}",SẢN_PHẨM=f'{i}/{len(rows)}',THÔNG_BÁO='Đọc chi tiết trong Chrome')
            ctx.fetcher.wait()
            try:
                detail=bridge.request(ctx,p.url,'detail',n)
            except (RuntimeError,LoginRequiredError) as exc:
                if not taobao or 'Trang chi tiết chưa tải được' not in str(exc):
                    if products:
                        yield part()
                    raise
                detail={'album':[]}
            if detail is None:
                yield part()
                return
            from .album53 import urls,prepare
            p.gallery53=prepare(ctx.worker,detail,ctx.should_stop) if hasattr(ctx,'worker') else ([urls(detail)],False)
            if not taobao:
                html=detail['html']
                p.tiers=ali.tiers(html)
                p.tier_status=f'Đã đọc {len(p.tiers.splitlines())} mức' if p.tiers else 'Chưa ghép được giá và số lượng'
                if p.tiers and p.price=='':
                    p.price=float(ali.MONEY.search(p.tiers)[1])
                    p.currency='CNY'
                doc=BeautifulSoup(html,'html.parser')
                if doc.h1:
                    p.name=doc.h1.get_text(' ',strip=True) or p.name
                for a in doc.select('a[href]'):
                    if ali.supplier(a['href']):
                        p.shop_url=p.shop_url or a['href']
                        p.shop_name=p.shop_name or a.get_text(' ',strip=True)
                        if p.shop_name:
                            break
            products.append(p)
            saved.add(pid)
        redo=set()
        last=(end and n>=end) or (total and n>=total) or (not total and nxt is False)
        yield PageResult(n,target,products,next_url='' if last else build(url,n+1))
        if last:
            return
        if not end and not total and nxt is None:
            raise RuntimeError('Không xác định được trang cuối. Đã lưu trang vừa đọc.')
        n+=1
