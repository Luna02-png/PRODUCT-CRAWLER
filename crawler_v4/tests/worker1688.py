from taobao_worker import *
from crawler.ali1688 import Adapter
from crawler.model import Product
from crawler.adapters import PageResult
old=[r[:] for r in book.ws[S.VIEW].data]
def fixture(self,url):
    assert self.ctx.cfg['page_range']=='p2:2'
    yield PageResult(2,url,[Product('1688','101','Item','https://detail.1688.com/offer/101.html',tiers='≥5件 → ¥15',tier_status='Đã đọc 1 mức'),Product('1688','102','Item2','https://detail.1688.com/offer/102.html',tier_status='Chưa ghép được giá và số lượng')])
Adapter.pages=fixture
Q.data.append(['A1','B100','1688','https://abc.1688.com/','2','QUEUED','now','','','','','','p2:2'])
wk.run_job(book.claim_next('t'))
assert Q.data[-1][5].startswith('PARTIAL')
assert book.ws[S.VIEW].data[:len(old)]==old
assert book.ws[S.DB].data[-2][29]==book.ws[S.VIEW].data[-2][17]=='≥5件 → ¥15'
print('1688 worker OK')
