import sys,os,shutil
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from crawler.ali1688 import *
from crawler.adapters import Ctx,iter_pages
from crawler.worker import site_cfg
from crawler.model import view_row,product_row
from playwright.sync_api import sync_playwright
from types import SimpleNamespace
from urllib.parse import parse_qs
url='https://s.1688.com/selloffer/offer_search.htm?keywords=american%2Bdesigned+clothings%2Bstreetwear%2Bstyle%2BY2K%2Bunisex%2Bno%2Bbrand%2Bbig%2Bsize+&spm=a2615.2177701.searchbox.0'
shop='https://abc.1688.com/'
assert 'keywords=american%2Bdesigned+clothings' in listing_url(url,2)
assert listing_url(shop,3).endswith('/page/offerlist.htm?pageNum=3')
bands='<div class="price-list"><li>¥20.50 2-9件</li><li>¥18 ≥10件</li></div>'
assert tiers(bands)=='2-9件 → ¥20.50\n≥10件 → ¥18',tiers(bands)
assert not tiers('<li>¥20-35 1件起批</li>')
with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path=shutil.which('chromium'))
    ctx=b.new_context()
    def fixture(route):
        u=urlsplit(route.request.url)
        args=parse_qs(u.query)
        n=int(args.get('beginPage',args.get('pageNum',['1']))[0])
        html='<h1>Áo</h1>'+bands if u.hostname=='detail.1688.com' else ''.join(f'<li><a href="https://detail.1688.com/offer/{n}{i}.html"><img alt="Áo">¥18</a><a href="{shop}">ABC</a></li>' for i in (1,2,1))+f'<div class="pagination">{n}/2</div>'
        route.fulfill(content_type='text/html; charset=utf-8',body=html)
    ctx.route('**/*',fixture)
    d=ctx.new_page()
    f=SimpleNamespace(page=ctx.new_page(),tab=lambda k:d,wait=lambda:None,_launch=lambda x:None)
    for target,spec,expected in [(url,'p1:',[1,2]),(shop,'p2:2',[2])]:
        cfg=site_cfg(target,{})
        cfg['page_range']=spec
        pages=list(iter_pages(target,Ctx(f,cfg,'1688',lambda:False)))
        assert [r.page_no for r in pages]==expected
        for r in pages:
            assert len(r.products)==2
            for p in r.products:
                assert p.tiers==tiers(bands) and p.shop_name=='ABC'
                assert view_row(p,'','','','')[0][17]==product_row(p,'','','','')[29]==p.tiers
    b.close()
print('1688 OK')
