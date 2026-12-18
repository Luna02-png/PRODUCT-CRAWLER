# Run as independent script to isolate the V4 mocks.
from test_continue import wk,book,Q,S
from crawler.taobao import TaobaoAdapter,product
url='https://s.taobao.com/search?page=1&q=shirt'
old=[r[:] for r in book.ws[S.VIEW].data]
normal='https://s.taobao.com/search?q=shirt'
book.ws[S.MEMBERS].data.append(['TAOBAO',normal,'100','Old','','','ACTIVE','old'])
def fixture(self,u,n):
    assert n==2
    return {str(i):product(i,'https://item.taobao.com/item.htm?id='+str(i),'Áo','12','//img.alicdn.com/a','100+人付款','Shop','//shop123.taobao.com/') for i in [101,102]},dict(total=5,next=True)
TaobaoAdapter.read=fixture
Q.data.append(['TB1','B99','TAOBAO',url,'2','QUEUED','now','','','','','','p2:2'])
wk.run_job(book.claim_next('t'))
assert Q.data[-1][5]=='COMPLETE',Q.data[-1]
assert book.ws[S.VIEW].data[:len(old)]==old
assert book.ws[S.MEMBERS].data[-3][6]=='ACTIVE'
assert len(book.ws[S.VIEW].data)==len(old)+2
assert book.ws[S.DB].data[-1][26:]==['100+人付款','Shop','https://shop123.taobao.com/','','']
print('Worker mixed sources OK')
