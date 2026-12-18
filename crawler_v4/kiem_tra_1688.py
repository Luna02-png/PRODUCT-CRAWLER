from pathlib import Path
from datetime import datetime
import json
from crawler.fetcher import Fetcher
from crawler.adapters import Ctx,iter_pages
from crawler.worker import site_cfg
base=Path(__file__).resolve().parent
url=input('Dán link shop hoặc tìm kiếm 1688, nhấn Enter để thử mẫu có sẵn: ').strip() or 'https://s.1688.com/selloffer/offer_search.htm?keywords=american%2Bdesigned+clothings%2Bstreetwear%2Bstyle%2BY2K%2Bunisex%2Bno%2Bbrand%2Bbig%2Bsize+&spm=a2615.2177701.searchbox.0'
cfg=site_cfg(url,{})
if not url.startswith('https://') or cfg['type']!='ali1688':
    raise ValueError('Cần link https tìm kiếm hoặc shop 1688')
cfg.update(page_range='p1:1',sample_limit=3)
f=Fetcher(str(base/'browser_profile'),headed=True)
try:
    page=next(iter_pages(url,Ctx(f,cfg,'1688',lambda:False)))
    data=[{k:getattr(p,k) for k in ('product_id','name','url','image','price','sales_text','shop_name','shop_url','tiers','tier_status')} for p in page.products]
    path=base/('1688_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'.json')
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    print(path)
    for p in data:
        print(p['url'],p['tier_status'],p['tiers'])
finally:
    f.close()
