import os,sys
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from crawler.taobao import *
from crawler.adapters import Ctx,iter_pages
from crawler.worker import site_cfg,normalize_job_url
from crawler.model import product_row,view_row
from playwright.sync_api import sync_playwright
from types import SimpleNamespace
import shutil

url=ROOT+'?page=9&q=美式嘻哈印花短袖&tab=all&spm=xx'
cfg=site_cfg(url,{})
assert 'spm' not in normalize_job_url(url,cfg)
assert pagespec('')==(1,None)
for spec in ('p0:2','p4:3','p3.5:4'):
    try: pagespec(spec)
    except ValueError: continue
    raise AssertionError(spec)

def html(n):
    blocks = ''
    for i,host in enumerate(HOSTS[:2]):
        blocks+=f'''<div class="doubleCardWrapper--xyz">
        <a href="//{host}/item.htm?id={n}{i}&amp;spm=ads"><img src="//img.alicdn.com/{i}.jpg">
        <div class="title--abc">Áo {n}{i}</div><span class="price--x">¥<b>36</b>.45</span>
        <span class="realSales--x">1000+人付款</span></a>
        <a href="//shop123.taobao.com/"><span class="shopName">同店</span></a></div>'''
    return blocks+f'<div class="pagination">{n}/3</div>'
items=cards(html(1))
assert len(items)==2
p=items['11']
assert p.shop_url=='https://shop123.taobao.com/' and p.name=='Áo 11' and p.price==36.45 and 'tmall' in p.url
assert p.image=='https://img.alicdn.com/1.jpg'
assert product_row(p,'','','','')[26:]==view_row(p,'','','','')[0][14:]==['1000+人付款','同店',p.shop_url]
assert listing_data('cb({"data":{"itemsArray":[{"nid":"10","auctionURL":"//item.taobao.com/item.htm?id=10","shopName":"同店"}]}})')['10'].shop_name=='同店'
ctx=Ctx(None,cfg,'TAOBAO',lambda:False)
def fake(self,url,n):
    return cards(html(n)),dict(total=3,next=None)
class Mock(TaobaoAdapter):
    read=fake
def numbers():
    return [r.page_no for r in Mock(ctx).pages(url)]
assert numbers()==[1,2,3]
cfg['page_range']='p2:3'
assert numbers()==[2,3]
ctx.resume={'page':2,'next':'url'}
assert numbers()==[3]
ctx.resume=None
ctx.should_stop=lambda:True
assert numbers()==[]
ctx.should_stop=lambda:False
cfg['page_range']='p1:2'
with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path=shutil.which('chromium'),headless=True)
    tab=b.new_page()
    def route(r):
        n=int(parse_qs(urlsplit(r.request.url).query).get('page',['1'])[0])
        r.fulfill(content_type='text/html; charset=utf-8',body=html(n) if r.request.resource_type=='document' else '')
    tab.route('**/*',route)
    ctx.fetcher=SimpleNamespace(page=tab,wait=lambda:None,_launch=lambda visible:None)
    results=list(iter_pages(url,ctx))
    assert [list(p.product_id for p in r.products) for r in results]==[['10','11'],['20','21']]
    assert results[0].next_url and not results[1].next_url
    b.close()
print('TAOBAO OK')
