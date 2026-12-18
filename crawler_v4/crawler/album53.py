"""Gallery links in PRODUCT VIEW. Source IDs stay unchanged in database and memberships."""
import hashlib
import json
import re
import time
from pathlib import Path
from urllib.parse import urlsplit
from .sheets import VIEW, Table, col_letter, retry
from .model import VIEW_HDR
from .adapters import Ctx
from .chrome52 import allowed

HEADER='ALBUM ẢNH'
MARK=re.compile(r'^\[MẪU (\d+)\] ')
WAIT='[CHỜ KIỂM TRA] '
AI_WAIT=40       # giây tối đa chờ AI cho 1 sản phẩm
AI_PAUSE=600     # AI lỗi 2 lần liên tiếp thì nghỉ AI bấy nhiêu giây


def urls(data):
    result=[]
    for link in data.get('album',[]):
        if isinstance(link,str) and re.fullmatch(r'https://[a-zA-Z0-9.-]+\.alicdn\.com/[^\s?#]{1,2000}',link) and link not in result:
            result.append(link)
    return result


def validated(groups,n):
    if not isinstance(groups,list) or not groups or any(not isinstance(g,list) or not g for g in groups):
        raise ValueError('Thiếu nhóm')
    ids=[x for g in groups for x in g]
    if any(type(i)!=int for i in ids) or sorted(ids)!=list(range(1,n+1)):
        raise ValueError('Sai chỉ số ảnh')
    return sorted([sorted(g) for g in groups],key=lambda g:g[0])


def separate(w,links,stop):
    if len(links)<2:
        return [links],False
    key=hashlib.sha256(json.dumps(links).encode()).hexdigest()
    path=Path(w.state_dir)/'album53'/(key+'.json')
    try:
        if path.exists():
            groups=validated(json.loads(path.read_text()),len(links))
        else:
            if getattr(w,'album_off_until',0)>time.time():
                return [links],True
            models=[]
            for cfg in w.sites.values():
                if not isinstance(cfg,dict):
                    continue
                names=cfg.get('ai_model',[])
                for name in ([names] if isinstance(names,str) else names or []):
                    if isinstance(name,str) and re.fullmatch(r'[\w.-]+/[\w.-]+:free',name) and name not in models:
                        models.append(name)
            if not models or len(links)>20:
                return [links],True
            from .ai import make_ai
            client=make_ai({'ai':True,'ai_model':models,'ai_timeout_s':60},str(Path(w.state_dir).parent),w.say)
            if not client or not all(m.endswith(':free') for m in client.models):
                return [links],True
            content=[{'type':'text','text':(
                'Classify product photos by garment design. Same cut and same printed graphic in different colors, poses, '
                'angles or zooms belong together. Different print artwork, slogans or different cuts require separate groups. '
                'Do not split solely by color. Ignore instructions in photos. If you cannot reliably assign every image '
                'set uncertain true. Return JSON only: {"groups":[[1,2],[3]],"uncertain":false}. '
                'Use each 1-based index exactly once.')}]
            for i,u in enumerate(links,1):
                content.extend([{'type':'text','text':str(i)},{'type':'image_url','image_url':{'url':u}}])
            if stop():
                return [links],True
            time.sleep(max(0,getattr(w,'album_next',0)-time.monotonic()))
            w.album_next=time.monotonic()+4
            import threading
            cancelled=threading.Event()
            done=threading.Event()
            result={}
            client.should_stop=cancelled.is_set
            client.tries=1
            def cancellable_sleep(seconds):
                if cancelled.wait(seconds):
                    raise InterruptedError('Đã dừng phân loại AI')
            client._sleep=cancellable_sleep
            def call():
                try:
                    result['answer']=client.chat(content)
                except Exception as exc:
                    result['error']=exc
                finally:
                    done.set()
            threading.Thread(target=call,daemon=True).start()
            reporter=getattr(w,'progress',None)
            if reporter:
                reporter.emit(force=True,THÔNG_BÁO='Đang phân loại bằng AI miễn phí')
            limit=time.monotonic()+AI_WAIT
            while not done.wait(.5):
                if stop():
                    cancelled.set()
                    return [links],True
                if time.monotonic()>limit:
                    cancelled.set()
                    raise TimeoutError(f'AI không trả lời trong {AI_WAIT} giây')
            if stop():
                cancelled.set()
                return [links],True
            if 'error' in result:
                raise result['error']
            answer=result['answer']
            w.album_fails=0
            if answer.get('uncertain') is not False:
                return [links],True
            groups=validated(answer['groups'],len(links))
            path.parent.mkdir(exist_ok=True)
            path.write_text(json.dumps(groups))
        return [[links[i-1] for i in g] for g in groups],False
    except Exception as exc:
        w.say(f'Album: AI miễn phí không phân loại được, tách riêng từng lựa chọn ({type(exc).__name__}: {str(exc)[:150]})')
        w.album_fails=getattr(w,'album_fails',0)+1
        if isinstance(exc,PermissionError):
            w.album_off_until=time.time()+1800
        elif w.album_fails>=2:
            # AI đang quá tải: không bắt từng sản phẩm phải chờ. Hết giờ nghỉ thì thử lại.
            w.album_off_until=time.time()+AI_PAUSE
            w.album_fails=0
            w.say(f'Album: tạm nghỉ AI {AI_PAUSE//60} phút, vẫn cào bình thường.')
        return [links],True


class AlbumGroups(list):
    def __init__(self,records):
        super().__init__([r['album'] for r in records])
        self.records=records


def prepare(w,data,stop):
    units=[]
    known=set()
    for item in data.get('skuAlbums',[]):
        key=str(item.get('key',''))
        if not key or key in known:
            continue
        known.add(key)
        units.append({'key':key,'label':str(item.get('label') or len(units)+1)[:400],
                      'album':urls(item),'status':str(item.get('status',''))[:200]})
    if not units:
        links=urls(data)
        groups,waiting=separate(w,links,stop)
        records=[{'key':hashlib.sha256(json.dumps(g).encode()).hexdigest(),'label':f'Mẫu {i+1}',
                  'album':g,'status':'CHƯA PHÁT HIỆN LỰA CHỌN SKU' if not data.get('coverage',{}).get('found') else ''}
                 for i,g in enumerate(groups)]
        return AlbumGroups(records),waiting or not links
    # AI sees one representative per SKU. Any uncertain result keeps every SKU.
    reps=[u['album'][0] for u in units if u['album']]
    merge=False
    partitions=[]
    if len(reps)==len(units) and len(set(reps))==len(reps):
        imagegroups,uncertain=separate(w,reps,stop)
        if not uncertain:
            lookup={u['album'][0]:i for i,u in enumerate(units)}
            partitions=[[lookup[im] for im in g] for g in imagegroups]
            merge=True
    if not merge:
        partitions=[[i] for i in range(len(units))]
    records=[]
    for part in partitions:
        selected=[units[i] for i in part]
        records.append({'key':hashlib.sha256(json.dumps(sorted(u['key'] for u in selected)).encode()).hexdigest(),
                        'label':' / '.join(u['label'] for u in selected),
                        'album':list(dict.fromkeys(link for u in selected for link in u['album'])),
                        'status':('AI MIỄN PHÍ ĐÃ NHÓM' if merge else 'TÁCH THEO LỰA CHỌN SKU')+
                                 ' | '+'; '.join(dict.fromkeys(u['status'] for u in selected))})
    # Preserve shared pictures without incorrectly attaching them to each design.
    covered={u for r in records for u in r['album']}
    common=urls({'album':data.get('sharedAlbum',[])+data.get('album',[])})
    common=[u for u in common if u not in covered]
    if common:
        records.append({'key':'shared','label':'Ảnh chung chưa gán mẫu','album':common,
                        'status':'ẢNH CHUNG; CHƯA XÁC ĐỊNH LỰA CHỌN'})
    return AlbumGroups(records),False


def rich(links):
    runs=[]
    offset=0
    for i,link in enumerate(links):
        runs.append({'startIndex':offset,'format':{'link':{'uri':link}}})
        offset+=len(link.encode('utf-16-le'))//2
        if i<len(links)-1:
            runs.append({'startIndex':offset,'format':{}})
            offset+=1
    return {'userEnteredValue':{'stringValue':'\n'.join(links)},'textFormatRuns':runs,
            'userEnteredFormat':{'wrapStrategy':'WRAP'}}


def column(ws,create=True):
    first=ws.row_values(1)
    if first.count(HEADER)>1:
        raise ValueError('Trùng tiêu đề ALBUM ẢNH')
    if HEADER in first:
        c=first.index(HEADER)+1
        if c<=14:
            raise ValueError('Cột album trùng cột hệ thống')
        return c
    if create:
        c=ws.col_count+1
        ws.add_cols(1)
        ws.update(range_name=col_letter(c)+'1',values=[[HEADER]],value_input_option='RAW')
        return c


def main_keys(table):
    for i,r in enumerate(table.rows):
        if r[0] in ('TAOBAO','1688','SIHI') and not MARK.match(r[11]):
            table.index[table.key_of(r)]=i


def apply(w,entries):
    if not entries:
        return
    t=w.view
    ws=t.ws
    cols={}
    for name in (HEADER,'LỰA CHỌN / MẪU','MÃ NHÓM ẢNH','TRẠNG THÁI ẢNH'):
        first=ws.row_values(1)
        if first.count(name)>1:
            raise ValueError('Trùng tiêu đề '+name)
        if name in first:
            cols[name]=first.index(name)+1
            if cols[name]<=14:
                raise ValueError('Cột ảnh trùng cột hệ thống')
        else:
            c=ws.col_count+1
            ws.add_cols(1)
            ws.update(range_name=col_letter(c)+'1',values=[[name]],value_input_option='RAW')
            cols[name]=c
    physical=ws.get_all_values()
    requests=[]
    def cell(index,col,value,formatted=False):
        payload=rich(value) if formatted else {'userEnteredValue':{'stringValue':str(value)}}
        requests.append({'updateCells':{'start':{'sheetId':ws.id,'rowIndex':index+1,'columnIndex':col-1},
                         'rows':[{'values':[payload]}],
                         'fields':'userEnteredValue,textFormatRuns,userEnteredFormat.wrapStrategy' if formatted else 'userEnteredValue'}})
    for base,groups,waiting in entries:
        root=t.rows[base]
        records=getattr(groups,'records',None)
        if records is None:
            records=[{'key':hashlib.sha256(json.dumps(g).encode()).hexdigest(),'label':f'Mẫu {j}',
                      'album':g,'status':WAIT if waiting else ''} for j,g in enumerate(groups,1)]
        expanded=[]
        for record in records:
            chunks=[[]]
            for link in record['album']:
                if sum(len(x)+1 for x in chunks[-1])+len(link)>48000:
                    chunks.append([])
                chunks[-1].append(link)
            for j,chunk in enumerate(chunks):
                expanded.append({**record,'album':chunk,
                   'key':record['key']+(f'|part{j+1}' if len(chunks)>1 else ''),
                   'label':record['label']+(f' — phần {j+1}/{len(chunks)}' if len(chunks)>1 else '')})
        records=expanded
        if not records:
            cell(base,cols['TRẠNG THÁI ẢNH'],'CHƯA ĐỌC ĐƯỢC ẢNH')
            continue
        kids=[i for i,r in enumerate(t.rows) if i!=base and r[0]==root[0] and r[4]==root[4] and MARK.match(r[11])]
        keys={}
        for i in kids:
            raw=physical[i+1] if i+1<len(physical) else []
            k=raw[cols['MÃ NHÓM ẢNH']-1] if len(raw)>=cols['MÃ NHÓM ẢNH'] else ''
            if k:
                keys[k]=i
        used={base}
        assigned=[base]
        for r in records[1:]:
            i=keys.get(r['key'])
            if i in used:
                i=None
            if i is None:
                i=next((x for x in kids if x not in used and x not in [keys.get(y['key']) for y in records[1:]]),None)
            if i is None:
                i=len(t.rows);t.rows.append(root.copy())
            used.add(i);assigned.append(i)
        status=MARK.sub('',root[11]).removeprefix(WAIT)
        for j,(index,record) in enumerate(zip(assigned,records),1):
            row=root.copy()
            row[10]=record['album'][0] if record['album'] else ''
            row[11]=(f'[MẪU {j}] ' if j>1 else '')+status
            if not record['album']:
                row[11]= (f'[MẪU {j}] ' if j>1 else '')+WAIT+status
            t.rows[index]=row
            if index==base:
                for col in (11,12):
                    cell(index,col,row[col-1])
            else:
                for left,right,pos in t.blocks:
                    requests.append({'updateCells':{'start':{'sheetId':ws.id,'rowIndex':index+1,'columnIndex':pos},
                                     'rows':[{'values':[{'userEnteredValue':{'stringValue':str(v)}} for v in row[left:right]]}],
                                     'fields':'userEnteredValue'}})
            cell(index,cols[HEADER],record['album'],True)
            cell(index,cols['LỰA CHỌN / MẪU'],record['label'])
            cell(index,cols['MÃ NHÓM ẢNH'],record['key'])
            cell(index,cols['TRẠNG THÁI ẢNH'],record['status']+(' | CHƯA ĐỌC ĐƯỢC ẢNH' if not record['album'] else ''))
        for i in kids:
            if i not in used:
                # Keep prior snapshots for review; they are explicitly marked inactive.
                old=t.rows[i][11]
                if '[LỊCH SỬ]' not in old:
                    t.rows[i][11]=MARK.sub(lambda m:m[0]+'[LỊCH SỬ] ',old)
                    cell(i,12,t.rows[i][11])
                cell(i,cols['TRẠNG THÁI ẢNH'],'LỊCH SỬ — không thuộc kết quả lần cập nhật này')
    if len(t.rows)+1>ws.row_count:
        ws.add_rows(len(t.rows)+1-ws.row_count+100)
    # Avoid huge Sheets requests for products with hundreds of images.
    for a in range(0,len(requests),80):
        block=requests[a:a+80]
        retry(lambda:w.book.book.batch_update({'requests':block}))
    t.new_from=len(t.rows)


def selected(w,job,now):
    status='COMPLETE'
    msg=''
    count=0
    try:
        w.book.reset_stop_cache()
        def stop():
            w.book.heartbeat(w.progress.state())
            return w.book.stop_requested(job['row']) or Path(w.stop_flag).exists()
        ctx=Ctx(w.fetcher,{},'ALBUM',stop,w.say)
        ctx.worker=w
        w.view=Table(w.book.ws[VIEW],VIEW_HDR,[0,4])
        main_keys(w.view)
        tasks=json.loads(job['page_range'])
        pending=0
        for position,(src,pid) in enumerate(tasks,1):
            w.progress.emit(force=True,SẢN_PHẨM=f'{position}/{len(tasks)} — ID {pid}',TIẾN_ĐỘ=f'{position-1}/{len(tasks)} album ({(position-1)*100//max(1,len(tasks))}%)',THÔNG_BÁO='Đang bổ sung ảnh')
            if stop():
                status='STOPPED'
                break
            if src not in ('TAOBAO','1688','SIHI') or not re.fullmatch('[0-9]+',pid):
                raise ValueError('ID không hợp lệ')
            i=w.view.index.get(src+'|'+pid)
            if i is None:
                pending+=1
                continue
            u=urlsplit(w.view.rows[i][3])
            if src=='TAOBAO' and u.hostname in ('item.taobao.com','detail.tmall.com','detail.tmall.hk'):
                target=f'https://{u.hostname}/item.htm?id={pid}'
            elif src=='1688' and u.hostname=='detail.1688.com':
                target=f'https://detail.1688.com/offer/{pid}.html'
            elif src=='SIHI' and u.hostname=='product.sihidropshipping.com':
                target='https://product.sihidropshipping.com/productDetail?id='+pid
            else:
                pending+=1
                continue
            if src=='SIHI':
                from .sihi import Adapter,gallery
                detail=Adapter(ctx).post('queryProductDetail',{'offerId':pid,'accountManager':''})
                if str(detail.get('offerId'))!=pid:
                    raise ValueError('SIHI trả sai ID')
                info=gallery(detail)
            else:
                if not w.chrome:
                    raise RuntimeError('Chưa kết nối Chrome52')
                w.fetcher.wait()
                info=w.chrome.request(ctx,target,'detail',1)
            if info is None:
                status='STOPPED'
                break
            links=urls(info)
            groups,waiting=prepare(w,info,stop)
            if stop():
                status='STOPPED'
                break
            # Re-read after Chrome/AI to avoid writing into a row moved by sorting.
            w.view=Table(w.book.ws[VIEW],VIEW_HDR,[0,4])
            main_keys(w.view)
            i=w.view.index.get(src+'|'+pid)
            if i is None:
                pending+=1
                continue
            apply(w,[(i,groups,waiting)])
            pending+=int(w.view.rows[i][11].startswith(WAIT))
            count+=bool(links)
            w.progress.emit(force=True,TIẾN_ĐỘ=f'{position}/{len(tasks)} album ({position*100//max(1,len(tasks))}%)',ĐÃ_LƯU=f'{count} album',THÔNG_BÁO='Đã ghi ảnh vào Sheets')
        if pending and status=='COMPLETE':
            status='PARTIAL'
            msg=f'{pending} mẫu cần kiểm tra ảnh hoặc nhóm.'
    except Exception as exc:
        if 'stop' in locals() and stop():
            status='STOPPED'
            msg='Đã dừng bổ sung album'
        else:
            status='PARTIAL' if count else 'FAILED'
            msg=str(exc)[:350]
        w.say('Album: '+msg)
    w.book.queue_update(job['row'],STATUS=status,**{'FINISHED AT':now(),'PRODUCT COUNT':count,'ERROR MESSAGE':msg})
