import json,os,uuid
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode,urlsplit
from run import single_instance
from crawler.taobao import product,add,ROOT
from crawler.worker import Worker
from crawler.sheets import Book,Table,DB,VIEW,MEMBERS,VAR,SCHEMAS

def parse(paths):
    groups={}
    for path in paths:
        data=json.loads(Path(path).read_text(encoding='utf-8-sig'))
        params={'q':data['q']}
        if data.get('tab'):
            params['tab']=data['tab']
        key=ROOT+'?'+urlencode(params)
        rows=groups.setdefault(key,{})
        for r in data['rows']:
            pid=r['id']
            if not pid.isdigit() or not r['href'].endswith('?id='+pid):
                raise ValueError('ID không hợp lệ')
            img=r['image']
            if not (urlsplit(img).hostname or '').endswith(('.alicdn.com','.taobao.com','.tmall.com')):
                img=''
            p=product(pid,r['href'],r['title'],r['price'],img,r['sold'],r['shop'],r['shop_url'])
            if not p:
                raise ValueError('Sai link sản phẩm')
            add(rows,p)
        if not rows:
            raise ValueError('Không có sản phẩm')
    return groups

def save(book,groups):
    w=Worker.__new__(Worker)
    w.args=SimpleNamespace(one_row_per_size=False)
    w.book=book
    for name,sheet,keys in [('db',DB,[0,1]),('view',VIEW,[0,4]),('mem',MEMBERS,[0,1,2]),('var',VAR,[0,1,2])]:
        setattr(w,name,Table(book.ws[sheet],SCHEMAS[sheet],keys))
    w.mem_index={}
    for r in w.mem.rows:
        if r[6]=='ACTIVE':
            w.mem_index.setdefault(f'{r[0]}|{r[2]}',set()).add(r[1])
    for key,items in groups.items():
        job=dict(source='TAOBAO',normal=key,job_id='CHROME-'+str(uuid.uuid4()))
        had=any(r[0]=='TAOBAO' and r[1]==key and r[6]=='ACTIVE' for r in w.mem.rows)
        w.save_page(job,list(items.values()),had)
        print('Đã nhập',len(items),'sản phẩm.')

def main():
    from tkinter import Tk,filedialog
    root=Tk()
    root.withdraw()
    root.attributes('-topmost',True)
    files=filedialog.askopenfilenames(parent=root,title='Chọn các file TB_Chrome',initialdir=str(Path.home()/'Downloads'),filetypes=[('Taobao','TB_Chrome_*.json'),('JSON','*.json')])
    root.destroy()
    if not files:
        return
    groups=parse(files)
    for key,items in groups.items():
        print(key,len(items),'sản phẩm, có giá',sum(p.price!='' for p in items.values()))
        for p in list(items.values())[:3]:
            print(p.product_id,p.name[:55],p.price,p.shop_name)
    if input('Gõ NHAP để ghi vào Google Sheets hoặc Enter để hủy: ').strip()!='NHAP':
        return
    if single_instance(os.path.join('state','worker.lock')) is None:
        raise RuntimeError('Worker đang chạy, dùng stop_worker.bat rồi thử lại.')
    save(Book(os.environ['SID'],os.environ['CRED']),groups)

if __name__=='__main__':
    main()
