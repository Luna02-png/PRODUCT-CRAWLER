"""SIHI data API used by its public product pages. Never use loading placeholders."""
import math,re,time
from urllib.parse import urlsplit,parse_qs,urlencode,urlunsplit
from bs4 import BeautifulSoup
from .model import Product,Variant
from .adapters import PageResult
from .taobao import pagespec
from .fetcher import LoginRequiredError
BASE='https://product.sihidropshipping.com'
API=BASE+'/prod-api/vip/aliProduct/v2/kbvwby/'

SAVE_EVERY=10     # lưu vào Sheet sau mỗi bấy nhiêu sản phẩm, không chờ hết trang

class Stopped(Exception):
    pass

def image(value):
    if not isinstance(value,str):
        return ''
    s=urlsplit(value if not value.startswith('//') else 'https:'+value)
    if s.scheme not in ('http','https') or not s.hostname or s.username or s.password or s.port:
        return ''
    if re.search(r'img[_-]?default|placeholder|loading|no[_-]?image|favicon|/logo[/.]',s.path,re.I):
        return ''
    if not (s.hostname.endswith('.alicdn.com') or s.hostname=='product.sihidropshipping.com'):
        return ''
    return urlunsplit(('https',s.netloc,s.path,s.query,''))

def number(value):
    if isinstance(value,bool):return ''
    try:
        v=float(value)
        return v if math.isfinite(v) and v>=0 else ''
    except (TypeError,ValueError):
        return ''

def money(data):
    for key in ('usdPrice','usdConsignPrice','usdJxhyPrice','usdPfJxhyPrice','usdPromotionPrice'):
        if data.get(key) is not None and number(data[key])!='':
            return number(data[key]),'USD'
    for key in ('price','consignPrice','promotionPrice'):
        if data.get(key) is not None and number(data[key])!='':
            return number(data[key]),'CNY'
    return '',''

def gallery(data):
    main=list(dict.fromkeys(u for x in (data.get('productImage') or {}).get('images',[]) if (u:=image(x))))
    options={}
    for i,sku in enumerate(data.get('productSkuInfos') or []):
        attrs=sku.get('skuAttributes') or []
        pictures=[(a,image(a.get('skuImageUrl'))) for a in attrs if image(a.get('skuImageUrl'))]
        for a,u in pictures:
            key=str(a.get('attributeId',''))+'|'+str(a.get('value',''))
            label=str(a.get('valueTrans') or a.get('value') or i+1)
            option=options.setdefault(key,{'key':key,'label':label,'album':[],'status':'Ảnh lựa chọn từ API SIHI'})
            if u not in option['album']:option['album'].append(u)
    for a in data.get('attributeList') or []:
        for v in a.get('attributeValueList') or []:
            u=image(v.get('skuImageUrl'))
            if not u:continue
            # Suppress the alternative schema if that exact choice image is already known.
            if any(u in x['album'] for x in options.values()):continue
            key=str(a.get('id',''))+'|'+str(v.get('value',v.get('id','')))
            options[key]={'key':key,'label':str(v.get('valueTrans') or v.get('value') or key),
                          'album':[u],'status':'Ảnh lựa chọn từ API SIHI'}
    allimages=list(dict.fromkeys(main+[u for x in options.values() for u in x['album']]))
    return {'album':allimages,'sharedAlbum':main,'skuAlbums':list(options.values()),
            'coverage':{'found':len(options),'read':len(options)}}

def parse_product(row,detail):
    pid=str(detail.get('offerId') or row.get('offerId') or '')
    if not re.fullmatch(r'\d+',pid):raise ValueError('SIHI thiếu ID sản phẩm')
    if row.get('offerId') and str(row['offerId'])!=pid:raise ValueError('SIHI trả sai ID chi tiết')
    info=gallery(detail)
    p=Product('SIHI',pid,str(detail.get('subjectTrans') or row.get('subjectTrans') or detail.get('subject') or row.get('subject') or ''),
              BASE+'/productDetail?id='+pid,method='sihi-api')
    price,currency=money(row.get('priceInfo') or {})
    bands=(detail.get('productSaleInfo') or {}).get('priceRangeList') or []
    if price=='' and bands:price,currency=money(bands[0])
    p.price,p.currency=price,currency
    p.images=info['album']
    main=(detail.get('productImage') or {}).get('images',[])
    p.image=next((u for x in main if (u:=image(x))),image(row.get('imageUrl')) or next(iter(p.images),''))
    if p.image and p.image not in p.images:p.images.insert(0,p.image)
    p.style_code=str(detail.get('productCargoNumber') or '')
    p.description=BeautifulSoup(detail.get('description') or '','html.parser').get_text(' ',strip=True)
    p.status=str(detail.get('status') or '')
    if row.get('monthSold') is not None:p.sales_text=str(row['monthSold'])+' sold/month'
    elif detail.get('soldOut') is not None:p.sales_text='soldOut: '+str(detail['soldOut'])
    p.tags='MIN ORDER: '+str(detail.get('minOrderQuantity',''))+' | CATEGORY: '+str(detail.get('categoryId',''))
    tier=[]
    for i,b in enumerate(bands):
        amount=b.get('startQuantity')
        amount_next=bands[i+1].get('startQuantity') if i+1<len(bands) else None
        price,cur=money(b)
        if price=='' or amount is None:continue
        label=f'{amount}–{int(amount_next)-1}' if amount_next is not None and str(amount_next).isdigit() else f'≥{amount}'
        tier.append(f'{label} → {price:g} {cur}')
    p.tiers='\n'.join(tier)
    p.tier_status='SIHI priceRangeList' if tier else 'Không có bậc giá trong API'
    for sku in detail.get('productSkuInfos') or []:
        attrs=sku.get('skuAttributes') or []
        def attr(pattern):
            return next((str(a.get('valueTrans') or a.get('value') or '') for a in attrs
                         if re.search(pattern,str(a.get('attributeNameTrans',''))+' '+str(a.get('attributeName','')),re.I)),'')
        price,cur=money(sku)
        p.variants.append(Variant(variant_id=str(sku.get('skuId') or ''),sku=str(sku.get('skuId') or ''),
                                 size=attr(r'size|尺码'),color=attr(r'color|colour|颜色'),
                                 price=price,currency=cur,inventory=sku.get('amountOnSale',''),
                                 available=number(sku.get('amountOnSale'))>0 if number(sku.get('amountOnSale'))!='' else None,
                                 url=p.url))
    if not p.image:p.view_note='CHƯA CÓ ẢNH THẬT — đã bỏ ảnh mặc định'
    if not p.name:raise ValueError('SIHI thiếu tên sản phẩm')
    return p,info

def normal(url):
    u=urlsplit(url);q=parse_qs(u.query)
    if u.scheme!='https' or u.hostname!='product.sihidropshipping.com':raise ValueError('Sai miền SIHI')
    if u.path=='/productDetail' and re.fullmatch(r'\d+',q.get('id',[''])[0]):
        return BASE+'/productDetail?id='+q['id'][0]
    if u.path=='/searchResult' and q.get('keyword',[''])[0].strip():
        return BASE+'/searchResult?'+urlencode({'keyword':q['keyword'][0]})
    raise ValueError('SIHI hỗ trợ /searchResult?keyword=... hoặc /productDetail?id=...')

class Adapter:
    def __init__(self,ctx):self.ctx=ctx
    def post(self,endpoint,payload):
        ctx=self.ctx
        for attempt in range(3):
            if ctx.should_stop():raise Stopped()
            ctx.fetcher.wait()
            try:
                r=ctx.fetcher.session.post(API+endpoint,json={**payload,'language':'en'},timeout=(10,45),headers={'lang':'en','Referer':BASE+'/'})
                if r.status_code in (401,403):raise LoginRequiredError('SIHI yêu cầu quyền truy cập/đăng nhập API. Kiểm tra website trước khi chạy lại.')
                r.raise_for_status()
                body=r.json()
                if str(body.get('code'))=='401':raise LoginRequiredError('SIHI yêu cầu đăng nhập để đọc dữ liệu.')
                if str(body.get('code'))!='200':raise RuntimeError('SIHI API: '+str(body.get('msg') or body.get('code'))[:150])
                data=body.get('data')
                if not isinstance(data,dict):raise ValueError('SIHI trả dữ liệu không đúng cấu trúc')
                return data
            except LoginRequiredError:raise
            except Exception:
                if attempt==2:raise
                for _ in range((attempt+1)*4):
                    if ctx.should_stop():raise Stopped()
                    time.sleep(.25)
    def product(self,row):
        pid=str(row['offerId'])
        data=self.post('queryProductDetail',{'offerId':pid,'accountManager':''})
        p,info=parse_product(row,data)
        if not p.image:
            # Retry delayed metadata before leaving the image blank.
            for _ in range(2):
                for _ in range(8):
                    if self.ctx.should_stop():raise Stopped()
                    time.sleep(.25)
                data=self.post('queryProductDetail',{'offerId':pid,'accountManager':''})
                p,info=parse_product(row,data)
                if p.image:break
        if hasattr(self.ctx,'worker'):
            from .album53 import prepare
            p.gallery53=prepare(self.ctx.worker,info,self.ctx.should_stop)
        return p
    def pages(self,url):
        ctx=self.ctx
        target=normal(url);q=parse_qs(urlsplit(target).query)
        if '/productDetail?' in target:
            try:yield PageResult(1,target,[self.product({'offerId':q['id'][0]})])
            except Stopped:return
            return
        start,end=pagespec(ctx.cfg.get('page_range'))
        # QUÉT TIẾP: đọc lại danh sách từ trang đầu (1 lần gọi / trang), bỏ qua mọi SP đã lưu của link này.
        # Không nhảy trang: SP lỗi ở trang trước, hoặc bị SIHI đổi sang trang khác, vẫn được lấy.
        n=start;seen=set();done=set(ctx.done_ids);failed=[];streak=0
        try:
            while not ctx.should_stop():
                data=self.post('keywordQuery',{'keyword':q['keyword'][0],'pageNo':n,'pageSize':48})
                rows=data.get('rows');total=data.get('total')
                if not isinstance(rows,list) or not isinstance(total,(int,float)) or total<0:raise ValueError('SIHI thiếu rows/total')
                maxpage=max(1,math.ceil(total/48))
                if not rows:
                    raise RuntimeError(f'SIHI trang {n} trống (total={total}), chưa xác nhận được kết quả')
                ids=frozenset(str(r.get('offerId','')) for r in rows)
                if '' in ids or ids in seen:raise RuntimeError('SIHI trả trang lặp hoặc thiếu ID')
                seen.add(ids)
                products=[];count=0;began=time.monotonic()
                part=lambda:PageResult(n,target+'&pageNo='+str(n),products,partial=True,note='SIHI API — lưu từng đợt trong trang')
                reporter=getattr(getattr(ctx,'worker',None),'progress',None)
                for i,row in enumerate(rows,1):
                    pid=str(row['offerId'])
                    if pid in done:continue      # đã lưu, hoặc SIHI lặp lại SP giữa các trang
                    if ctx.should_stop():
                        if products:yield part()
                        return
                    if reporter:reporter.emit(TRANG=f'{n}/{min(end or maxpage,maxpage)}',SẢN_PHẨM=f'{i}/{len(rows)}',THÔNG_BÁO='SIHI: đọc chi tiết và ảnh thật từ API')
                    try:
                        products.append(self.product(row));done.add(pid);count+=1;streak=0
                    except Stopped:
                        if products:yield part()
                        return
                    except Exception as exc:
                        # 1 SP lỗi: bỏ qua và báo cuối lần quét. Lỗi liên tiếp hoặc cần đăng nhập: lưu rồi dừng.
                        failed.append(pid);streak+=1
                        ctx.log(f'  SIHI: bỏ qua SP {pid} ({type(exc).__name__}: {str(exc)[:120]})')
                        if streak>=5 or isinstance(exc,LoginRequiredError):
                            if products:yield part()
                            raise
                    if len(products)>=SAVE_EVERY:
                        yield part()
                        products=[]
                last=n>=min(end or maxpage,maxpage)
                yield PageResult(n,target+'&pageNo='+str(n),products,next_url='' if last else target+'&pageNo='+str(n+1),
                                 note=f'SIHI API — trang có {len(rows)} SP, đọc mới {count}, total={total}')
                ctx.log(f'  Trang {n} xong: đọc {count}/{len(rows)} SP (còn lại đã có sẵn hoặc lỗi), {time.monotonic()-began:.0f} giây.')
                if last:
                    if failed:raise RuntimeError(f"{len(failed)} SP SIHI chưa đọc được, chạy lại link để lấy: {', '.join(failed[:10])}")
                    return
                n+=1
        except Stopped:return
