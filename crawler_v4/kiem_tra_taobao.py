"""Local smoke test. Never connect to Google Sheets."""
from pathlib import Path
import json
from crawler.fetcher import Fetcher
from crawler.adapters import Ctx,iter_pages
from crawler.taobao import ROOT
from crawler.worker import site_cfg

base=Path(__file__).resolve().parent
url=ROOT+'?page=1&q=美式嘻哈印花短袖&spm=pc_detail.30350276.top_search.search_in_taobao_paste&tab=all'
cfg=site_cfg(url,{})
cfg['page_range']='p1:1'
f=Fetcher(str(base/'browser_profile'),headed=True)
try:
    page=next(iter_pages(url,Ctx(f,cfg,'TAOBAO',lambda:False)))
    rows=[{k:getattr(p,k) for k in ('product_id','url','name','image','price','sales_text','shop_name','shop_url')} for p in page.products]
    from datetime import datetime
    target=base/('taobao_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'.json')
    target.write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
    print(len(rows),'sản phẩm. Đã lưu',target)
    for key in rows[0]:
        print(key, sum(r[key]!='' for r in rows),'/',len(rows))
finally:
    f.close()
