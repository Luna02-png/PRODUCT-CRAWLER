"""Queue worker: takes links from PYTHON QUEUE, scans page by page, saves after every page,
stops when the menu sets STATUS = STOP_REQUESTED (keeps everything already saved)."""
from __future__ import annotations

import json
import os
import time
import traceback
import uuid
from datetime import datetime
from urllib.parse import urlsplit, unquote, parse_qs, parse_qsl, urlencode
from zoneinfo import ZoneInfo

from .adapters import Ctx, iter_pages, clean_url, host_of
from .fetcher import Fetcher, BlockedError, LoginRequiredError
from .model import (product_row, variant_rows, view_row, completeness, PRODUCTS_HDR, VARIANTS_HDR,
                    MEMBERS_HDR, VIEW_HDR)
from .sheets import Book, Table, DB, VAR, MEMBERS, CHANGES, LOG, VIEW

TZ = ZoneInfo('Asia/Ho_Chi_Minh')


def now():
    return datetime.now(TZ).strftime('%Y-%m-%d %H:%M:%S')


def bad_url(url):
    """Same rule as the old Apps Script: public https hosts only."""
    import ipaddress
    s = urlsplit(url.strip())
    if s.scheme != 'https' or not s.hostname:
        return 'Chỉ nhận link https'
    h = s.hostname.lower()
    if h == 'localhost' or h.endswith(('.local', '.internal', '.lan')) or '.' not in h:
        return 'Không nhận localhost / mạng nội bộ'
    try:
        ipaddress.ip_address(h)
        return 'Không nhận địa chỉ IP'
    except ValueError:
        return ''


def load_sites(path):
    with open(path, encoding='utf-8') as f:
        data = json.load(f)
    return {k.lower(): v for k, v in data.items() if not k.startswith('//')}


def site_cfg(url, sites):
    host = host_of(url)
    if host == 'product.sihidropshipping.com':
        return {'type':'sihi','source':'SIHI'}
    if host.endswith('.1688.com') and host != 'detail.1688.com':
        return {'type':'ali1688','source':'1688','browser':True}
    if host == 's.taobao.com' and urlsplit(url).path.rstrip('/') == '/search':
        return {'type': 'taobao', 'source': 'TAOBAO', 'browser': True}
    for key, cfg in sites.items():
        if key.startswith('_'):
            continue
        if host == key or host.endswith('.' + key):
            c = dict(sites.get('_default', {}))
            c.update(cfg)
            return c
    c = dict(sites.get('_default', {}))
    c.setdefault('source', host.split('.')[-2].upper() if host.count('.') >= 1 else host.upper())
    return c


CATEGORY = 'danhmuc'      # Crawler.gs gắn cột DANH MỤC vào link: https://web/...#danhmuc=<từ khoá>
SEARCH_PARAMS = ('keyword', 'keywords', 'q', 'query', 'search', 'searchtext', 'search_query', 'wd', 'k', 's')
SEARCH_URLS = {'product.sihidropshipping.com': 'https://product.sihidropshipping.com/searchResult?keyword={q}',
               'taobao.com': 'https://s.taobao.com/search?q={q}'}


def category_url(url, sites):
    """Cột DANH MỤC -> link tìm kiếm của web đó. Thứ tự: search_url trong sites.json, link cột C vốn là link tìm kiếm
    (thay từ khoá), mẫu có sẵn. Không đoán: web chưa biết cách tìm thì báo lỗi rõ."""
    s = urlsplit(url.strip())
    word = parse_qs(s.fragment).get(CATEGORY, [''])[0].strip()
    if not word:
        return url
    host = host_of(url)

    def hit(d):
        return next((v for k, v in d.items() if host == k or host.endswith('.' + k)), None)
    cfg = hit({k: v for k, v in sites.items() if not k.startswith('_') and isinstance(v, dict)}) or {}
    q = urlencode({'q': word})[2:]
    if cfg.get('search_url'):
        return cfg['search_url'].replace('{q}', q)
    pairs = parse_qsl(s.query, keep_blank_values=True)
    key = next((p for p in SEARCH_PARAMS for k, _ in pairs if k.lower() == p), None)
    if key:
        skip = ('page', 'beginpage', 'pagenum', 'pageno', 'currentpage')
        return s._replace(query=urlencode([(k, word if k.lower() == key else v) for k, v in pairs
                                           if k.lower() not in skip]), fragment='').geturl()
    if hit(SEARCH_URLS):
        return hit(SEARCH_URLS).replace('{q}', q)
    raise ValueError(f'Chưa biết cách tìm "{word[:60]}" trên {host}. Mở web đó, tìm thử 1 từ bất kỳ rồi dán link trang '
                     'kết quả vào cột C (giữ nguyên DANH MỤC), worker sẽ tự thay từ khoá.')


def normalize_job_url(url, cfg):
    if cfg.get('type') == 'sihi':
        from .sihi import normal
        try:
            return normal(url)
        except ValueError:
            return clean_url(url)
    if cfg.get('type') == 'ali1688':
        from .ali1688 import listing_url
        return listing_url(url,None)
    if cfg.get('type') == 'taobao':
        return clean_url(url, drop=('page','spm'))
    keep = tuple(cfg.get('keep_params', []))
    s = urlsplit(url.strip())
    if cfg.get('type') in ('shopify', 'auto') and '/collections/' in s.path:
        return clean_url(url)          # drop ?page=, utm_*
    drop = tuple(p for p in ('page',) if p not in keep)
    return clean_url(url, drop=drop)


class Worker:
    def __init__(self, args, log_file):
        self.args = args
        self.log_file = log_file
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.sites = load_sites(args.sites or os.path.join(root, 'sites.json'))
        self.state_dir = os.path.join(root, 'state')
        os.makedirs(self.state_dir, exist_ok=True)
        if os.path.exists(self.stop_flag):        # left over from an earlier stop_worker.bat
            os.remove(self.stop_flag)
        self.book = Book(args.sheet_id, args.credentials)
        self.chrome = None
        try:
            from .chrome52 import Bridge
            self.chrome = Bridge(os.path.join(root,'Chrome52'))
        except Exception as exc:
            self.say(f'Chrome52 chưa sẵn sàng: {exc}')
        self.fetcher = Fetcher(os.path.join(root, 'browser_profile'), delay=args.delay,
                               verify_timeout=args.verify_timeout, log=self.say, headed=args.headed)

    # ------------------------------------------------------------ logging
    def say(self, msg):
        line = f'[{now()}] {msg}'
        print(line, flush=True)
        with open(self.log_file, 'a', encoding='utf-8') as f:
            f.write(line + '\n')

    def sheet_log(self, job, module, action, status, http='', page='', count='', ms='', message=''):
        try:
            self.book.append(LOG, [[now(), job.get('job_id', ''), job.get('source', ''), job.get('url', ''), module,
                                    action, status, http, page, count, ms, str(message)[:1000]]])
        except Exception as e:
            self.say(f'(không ghi được CRAWLER LOG: {e})')

    # ------------------------------------------------------------ main loop
    def run(self):
        poll = max(3, int(getattr(self.args, 'poll', 10) or 10))
        if self.args.watch:
            self.say(f'Worker chạy liên tục: kiểm tra hàng đợi mỗi {poll} giây. Bấm menu trên Google Sheet là tự quét.')
        try:
            while True:
                if os.path.exists(self.stop_flag):
                    os.remove(self.stop_flag)
                    self.say('Nhận lệnh tắt worker (stop_worker.bat).')
                    return 4
                try:
                    job = self.book.claim_next(now())
                except Exception as e:
                    if not self.args.watch:
                        raise
                    self.say(f'Lỗi đọc hàng đợi ({type(e).__name__}: {e}), thử lại sau {poll} giây.')
                    time.sleep(poll)
                    continue
                if not job:
                    if self.args.watch:
                        self.book.heartbeat('ĐANG CHỜ LINK')
                        time.sleep(poll)
                        continue
                    self.say('Hàng đợi trống. Kết thúc.')
                    return 0
                self.book.heartbeat('ĐANG QUÉT ' + job['url'][:120], force=True)
                try:
                    self.run_job(job)
                except Exception as e:
                    # 1 link lỗi không được làm sập worker: trước đây link RUNNING bị nhận lại và sập lặp vô hạn.
                    self.say(traceback.format_exc())
                    self.fail_job(job, f'{type(e).__name__}: {e}')
                    time.sleep(poll)
                self.book.heartbeat('ĐANG CHỜ LINK', force=True)
        finally:
            self.book.heartbeat('ĐÃ TẮT', force=True, online=False)
            self.fetcher.close()

    def fail_job(self, job, err):
        try:
            self.book.queue_update(job['row'], STATUS='FAILED', **{'FINISHED AT': now(), 'ERROR MESSAGE': err[:500]})
            self.book.control_update(job['control_row'], status='FAILED', error=err[:500], attempt=now())
        except Exception as e:
            self.say(f'Không ghi được lỗi vào Sheet ({type(e).__name__}). Sẽ thử lại link này.')

    # ------------------------------------------------------------ QUÉT TIẾP checkpoint
    @property
    def stop_flag(self):
        return os.path.join(self.state_dir, 'stop_worker.flag')

    @property
    def resume_file(self):
        return os.path.join(self.state_dir, 'resume.json')

    def _resume_all(self):
        try:
            with open(self.resume_file, encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            return {}

    def resume_get(self, source, normal):
        return self._resume_all().get(f'{source}|{normal}')

    def resume_set(self, source, normal, data):
        allr = self._resume_all()
        allr[f'{source}|{normal}'] = data
        tmp = self.resume_file + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(allr, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.resume_file)

    def run_job(self, job):
        from .progress import Progress
        self.progress = Progress(self, job)
        return self._run_job(job)

    def _run_job(self, job):
        if job.get('mode')=='ALBUM53':
            from .album53 import selected
            return selected(self,job,now)
        url = job['url']
        bad = bad_url(url)
        if bad:
            self.book.queue_update(job['row'], STATUS='FAILED', **{'FINISHED AT': now(), 'ERROR MESSAGE': bad})
            self.book.control_update(job['control_row'], status='UNSUPPORTED URL', error=bad, attempt=now())
            self.say(f'Bỏ qua {url}: {bad}')
            return
        try:
            url = job['url'] = category_url(url, self.sites)
        except ValueError as e:
            self.say(str(e))
            self.fail_job(job, str(e))
            return
        cfg = site_cfg(url, self.sites)
        tb = cfg.get('type') in ('taobao','ali1688','sihi')
        if tb:
            cfg['page_range'] = job.get('page_range', '') or 'p1:'
        source = cfg.get('source') or job['source'] or host_of(url).upper()
        if cfg.get('source_from_subdomain'):
            source = f"{cfg.get('source') or 'SHOP'}_{host_of(url).split('.')[0].upper()}"
        job['source'] = source
        normal = normalize_job_url(url, cfg)
        job['normal'] = normal
        job['job_id'] = job['job_id'] or str(uuid.uuid4())
        cont = job.get('mode') == 'CONTINUE'
        self.book.reset_stop_cache()
        self.say(f'=== BẮT ĐẦU {source} | {normal}' + (' [QUÉT TIẾP]' if cont else '')
                 + (' (tiếp tục sau khi bị ngắt)' if job['resumed'] else ''))
        self.book.control_update(job['control_row'], source=source, normal=normal, status='RUNNING',
                                 attempt=now(), error='', scan=job['job_id'])

        # fresh copies of the tables (user may have edited between jobs)
        self.db = Table(self.book.ws[DB], PRODUCTS_HDR, [0, 1])
        self.var = Table(self.book.ws[VAR], VARIANTS_HDR, [0, 1, 2])
        self.mem = Table(self.book.ws[MEMBERS], MEMBERS_HDR, [0, 1, 2])
        view_keys = [0, 4, 8] if self.args.one_row_per_size else [0, 4]
        self.view = Table(self.book.ws[VIEW], VIEW_HDR, view_keys)
        from .album53 import main_keys
        main_keys(self.view)
        if tb and job.get('batch_id'):
            # The next non-Taobao job in this same batch must keep these rows.
            with open(os.path.join(self.state_dir,'view_batch.txt'),'w',encoding='utf-8') as fp:
                fp.write(job['batch_id'])
        if not cont and not tb:          # QUÉT TIẾP: PRODUCT VIEW keeps what is there, new products are added below
            self.prepare_view(job)
        self.mem_index = {}
        for r in self.mem.rows:
            if r[6] == 'ACTIVE':
                self.mem_index.setdefault(f'{r[0]}|{r[2]}', set()).add(r[1])
        had_members = any(r[0] == source and r[1] == normal and r[6] == 'ACTIVE' for r in self.mem.rows)
        seen_ids, total, pages, final, err = set(), 0, 0, 'COMPLETE', ''
        page_nos = set()
        missing_tiers = set()
        n_dups = 0
        done_ids, done_images, resume = set(), set(), None
        if cont:
            done_ids = {r[2] for r in self.mem.rows if r[0] == source and r[1] == normal and r[6] == 'ACTIVE'}
            for pid in done_ids:
                row = self.db.get(f'{source}|{pid}')
                if row:
                    done_images.update(unquote(u).strip().lower() for u in [row[18]] + str(row[19]).split('\n')
                                       if u.strip())
            resume = self.resume_get(source, normal)
            if tb and resume and resume.get('range') != cfg['page_range']:
                resume = None
            msg = f'  QUÉT TIẾP: link này đã có {len(done_ids)} SP.'
            if cfg.get('type') == 'sihi':
                msg += ' Đọc lại danh sách từng trang, bỏ qua SP đã có.'
                resume = None
            elif cfg.get('type') != 'tangma':
                if resume and resume.get('next'):
                    msg += f" Lần trước dừng ở trang {resume.get('page')} -> quét tiếp từ trang sau."
                else:
                    msg += ' Lần trước đã quét tới trang cuối (hoặc web không chia trang) -> quét lại từ đầu, chỉ thêm / cập nhật.'
                    resume = None
            self.say(msg)
            total = len(done_ids)         # nothing new is not a failure
        stop = lambda: (self.book.heartbeat(self.progress.state()),
                        self.book.stop_requested(job['row']) or os.path.exists(self.stop_flag))[1]
        to = int(cfg.get('timeout_s', 60))
        self.fetcher.page_timeout, self.fetcher.http_timeout = to, max(30, to)
        ctx = Ctx(self.fetcher, cfg, source, stop, self.say, resume=resume, done_ids=done_ids,
                  done_images=done_images)
        ctx.worker=self
        ctx.chrome=getattr(self,'chrome',None)
        t0 = time.time()
        self.progress.emit(force=True, ĐÃ_LƯU=f'{total} sản phẩm', THÔNG_BÁO='Đang mở link')
        try:
            if cfg.get('type') in ('taobao','ali1688') and hasattr(self,'chrome'):
                from .chrome52 import pages as chrome_pages
                if not self.chrome:
                    raise RuntimeError('Kiểm tra thư mục Chrome52 và cổng 18752. Xem logs.')
                ctx.worker=self
                results = chrome_pages(self.chrome,url,ctx)
            else:
                results = iter_pages(url,ctx)
            for res in results:
                t = time.time()
                new_ids = [p for p in res.products if p.product_id not in seen_ids]
                # save every product of the page (upsert): Yupoo groups seen again get their new album count
                self.save_page(job, res.products, had_members)
                if source == '1688':
                    missing_tiers.update(p.product_id for p in res.products if not p.tiers)
                if getattr(res, 'dups', None):
                    self.save_dups(job, res.dups)
                    n_dups += len(res.dups)
                seen_ids.update(p.product_id for p in res.products)
                page_nos.add(res.page_no)
                total, pages = len(seen_ids | done_ids), (len(page_nos) if tb else res.page_no)
                if res.partial:      # trang dở: QUÉT TIẾP làm lại đúng trang này, bỏ qua SP đã lưu
                    point = {'page': res.page_no - 1, 'next': res.url, 'partial': True}
                else:
                    point = {'page': res.page_no, 'next': res.next_url}
                self.resume_set(source, normal, {'range': cfg.get('page_range',''), 'url': res.url, 'when': now(), **point})
                ms = int((time.time() - t) * 1000)
                self.say(f'  Trang {res.page_no}: {len(res.products)} SP ({len(new_ids)} mới) | tổng {total} | đã lưu' + (' (chưa hết trang)' if res.partial else ''))
                self.sheet_log(job, 'COLLECTION', 'PAGE', 'SAVED', res.http, res.page_no, len(res.products), ms,
                               res.note or res.url)
                self.book.queue_update(job['row'], **{'PRODUCT COUNT': total})
                self.book.control_update(job['control_row'], count=total)
                where = str(self.progress.fields.get('TRANG', ''))      # giữ '2/3' do bộ đọc ghi
                self.progress.emit(force=True,TRANG=where if where.startswith(f'{res.page_no}/') else res.page_no,ĐÃ_LƯU=f'{total} sản phẩm',THÔNG_BÁO='Vừa lưu vào Sheet')
                if stop():
                    final = 'STOPPED'
                    break
            else:
                if stop():
                    final = 'STOPPED'
        except BlockedError as e:
            final, err = 'BLOCKED', str(e)
        except LoginRequiredError as e:
            final, err = 'LOGIN REQUIRED', str(e)
        except Exception as e:
            final, err = ('PARTIAL' if total else 'FAILED'), f'{type(e).__name__}: {e}'
            self.say(traceback.format_exc())

        if final == 'COMPLETE' and (total or n_dups) and not cont and not tb:   # QUÉT TIẾP did not see every page -> no REMOVED
            self.mark_removed(job, seen_ids)
        elif final == 'COMPLETE' and not total:
            final, err = 'FAILED', 'Không đọc được sản phẩm nào'
        if missing_tiers and final == 'COMPLETE':
            final,err='PARTIAL',f'{len(missing_tiers)} sản phẩm chưa xác định được giá theo số lượng. Xem TIER STATUS.'
        label = {'STOPPED': 'STOPPED (ĐÃ LƯU)', 'BLOCKED': 'BLOCKED (ĐÃ LƯU PHẦN QUÉT ĐƯỢC)',
                 'PARTIAL': 'PARTIAL (ĐÃ LƯU PHẦN QUÉT ĐƯỢC)'}.get(final, final)
        if cont:
            label += f' | QUÉT TIẾP +{len(seen_ids - done_ids)} SP MỚI'
        if n_dups:
            label += f' | {n_dups} ĐÔI TRÙNG ALBUM KHÁC (KHÔNG TẠO DÒNG)'
        self.book.queue_update(job['row'], STATUS=label, **{'FINISHED AT': now(), 'PRODUCT COUNT': total,
                                                            'ERROR MESSAGE': err[:500]})
        ctrl = dict(status=label, count=total, error=err[:500])
        if final in ('COMPLETE', 'STOPPED') and total:
            ctrl['success'] = now()
        self.book.control_update(job['control_row'], **ctrl)
        self.sheet_log(job, 'JOB', 'FINISH', label, '', pages, total, int((time.time() - t0) * 1000), err or 'OK')
        self.say(f'=== KẾT THÚC {label}: {total} SP, {pages} trang. {err}')
        if self.fetcher._headed and not self.args.headed:
            self.fetcher.close_browser()   # back to hidden mode for the next link

    # ------------------------------------------------------------ view
    def prepare_view(self, job):
        """PRODUCT VIEW shows the current batch only (all links queued together)."""
        path = os.path.join(self.state_dir, 'view_batch.txt')
        last = open(path, encoding='utf-8').read().strip() if os.path.exists(path) else ''
        batch = job['batch_id'] or job['job_id']
        if batch != last and not self.args.keep_view:
            if hasattr(self.view.ws,'col_count'):
                from .album53 import column
                from .sheets import col_letter
                ac=column(self.view.ws,False)
                if ac:
                    letter=col_letter(ac)
                    self.view.ws.batch_clear([f'{letter}2:{letter}{self.view.ws.row_count}'])
            self.view.clear()
            with open(path, 'w', encoding='utf-8') as f:
                f.write(batch)

    # ------------------------------------------------------------ save
    def save_page(self, job, products, had_members):
        when, src, coll, scan = now(), job['source'], job['normal'], job['job_id']
        changes = []
        for p in products:
            key = f'{src}|{p.product_id}'
            prev = self.db.get(key)
            # membership
            mkey = f'{src}|{coll}|{p.product_id}'
            mprev = self.mem.get(mkey)
            if not mprev and had_members:
                changes.append([src, coll, p.product_id, p.name, '', 'PRESENT', '', when, 'NEW PRODUCT', 'VERIFIED', scan])
            self.mem.upsert([src, coll, p.product_id, p.name, mprev[4] if mprev else when, when, 'ACTIVE', scan],
                            merge=False)
            self.mem_index.setdefault(key, set()).add(coll)
            collections = '\n'.join(sorted(self.mem_index[key]))
            first = prev[22] if prev and prev[22] else when
            if prev and str(prev[14]) not in ('', str(p.price)) and p.price != '':
                changes.append([src, coll, p.product_id, p.name, prev[14], p.price, prev[23], when, 'PRICE CHANGE',
                                'VERIFIED', scan])
            self.db.upsert(product_row(p, collections, first, when, scan))
            for vr in variant_rows(p, when, scan):
                self.var.upsert(vr)
            status = (p.view_note + ' | ' if getattr(p, 'view_note', '') else '') + completeness(p)
            vrows = view_row(p, coll, status, scan, when, self.args.one_row_per_size)
            for r in vrows:
                self.view.upsert(r, merge=(src in ('TAOBAO','1688','SIHI')))
        for t in (self.db, self.var, self.mem, self.view):
            t.flush()
        entries=[]
        for p in products:
            if hasattr(p,'gallery53'):
                key=self.view.key_of(view_row(p,coll,'',scan,when,self.args.one_row_per_size)[0])
                entries.append((self.view.index[key],*p.gallery53))
        if entries:
            from .album53 import apply,WAIT
            apply(self,entries)
            waiting=sum(self.view.rows[i][11].startswith(WAIT) for i,_,_ in entries)
            self.say(f'Album ảnh: {len(entries)} sản phẩm, {waiting} chờ kiểm tra.')
        self.book.append(CHANGES, changes)

    def save_dups(self, job, dups):
        """Yupoo: shoes already kept from another album of the shop -> no new row; the duplicate link is
        added to PRODUCT TAGS of the kept row + 1 line in PRODUCT CHANGES."""
        src, coll, scan, when = job['source'], job['normal'], job['job_id'], now()
        changes = []
        for d in dups:
            key = f"{src}|{d['orig']}"
            row = self.db.get(key)
            line = 'TRÙNG Ở ALBUM KHÁC: ' + d['dup_url']
            if row is not None and line not in str(row[20]):
                self.db.set_cell(key, 20, (str(row[20]) + '\n' if row[20] else '') + line)
            changes.append([src, coll, d['orig'], d.get('orig_name') or d['name'], d['orig_url'], d['dup_url'], '',
                            when, 'DUPLICATE IN OTHER ALBUM', 'VERIFIED', scan])
        self.db.flush()
        self.book.append(CHANGES, changes)
        self.say(f'  {len(dups)} đôi đã có ở album khác -> không tạo dòng mới; link trùng ghi ở PRODUCT TAGS '
                 'của dòng gốc + PRODUCT CHANGES.')

    def mark_removed(self, job, seen_ids):
        """Only after a COMPLETE scan: products no longer listed in this collection."""
        src, coll, scan, when = job['source'], job['normal'], job['job_id'], now()
        changes = []
        for r in self.mem.rows:
            if r[0] == src and r[1] == coll and r[6] == 'ACTIVE' and r[2] not in seen_ids:
                self.mem.set_cell(f'{r[0]}|{r[1]}|{r[2]}', 6, 'REMOVED FROM COLLECTION')
                self.mem.set_cell(f'{r[0]}|{r[1]}|{r[2]}', 7, scan)
                changes.append([src, coll, r[2], r[3], 'PRESENT', 'NOT LISTED', r[5], when, 'REMOVED FROM COLLECTION',
                                'VERIFIED', scan])
        self.mem.flush()
        self.book.append(CHANGES, changes)
        if changes:
            self.say(f'  {len(changes)} SP không còn trong collection (ghi ở PRODUCT CHANGES).')
