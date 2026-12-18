"""PRODUCT CRAWLER V4 — Windows worker.

  python run.py run   --sheet-id ID --credentials service-account.json [--watch] [--headed]
  python run.py login URL          # open a visible browser to log in once (e.g. supplier site)
  python run.py probe URL          # write a structure report for a new website
  python run.py enqueue --sheet-id ID --credentials FILE URL [URL ...]   # add links without the menu
"""
import argparse
import os
import sys
import uuid
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)


_LOCK = None


def single_instance(path):
    """Only 1 worker per PC (2 workers would scan the same link twice). The OS frees the lock if it crashes."""
    global _LOCK
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT)
    try:
        if os.name == 'nt':
            import msvcrt
            if os.fstat(fd).st_size == 0:
                os.write(fd, b'L')
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    f = fd
    with open(os.path.join(os.path.dirname(path), 'worker.pid'), 'w') as pf:
        pf.write(str(os.getpid()))
    _LOCK = f
    return f


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    r = sub.add_parser('run')
    r.add_argument('--sheet-id', required=True)
    r.add_argument('--credentials', required=True)
    r.add_argument('--sites', default='')
    r.add_argument('--watch', action='store_true', help='keep waiting for new queue items')
    r.add_argument('--headed', action='store_true', help='always show the browser')
    r.add_argument('--delay', type=float, default=1.0, help='seconds between requests')
    r.add_argument('--verify-timeout', type=int, default=300, help='seconds to wait for you to pass a bot check')
    r.add_argument('--one-row-per-size', action='store_true', help='PRODUCT VIEW: one row per size')
    r.add_argument('--keep-view', action='store_true', help='do not clear PRODUCT VIEW for a new batch')
    r.add_argument('--poll', type=int, default=10, help='--watch: seconds between queue checks')

    lg = sub.add_parser('login')
    lg.add_argument('url')
    pr = sub.add_parser('probe')
    pr.add_argument('url')
    pr.add_argument('--sites', default='')
    eq = sub.add_parser('enqueue')
    eq.add_argument('--sheet-id', required=True)
    eq.add_argument('--credentials', required=True)
    eq.add_argument('--continue', dest='cont', action='store_true', help='QUÉT TIẾP: skip what is already saved')
    eq.add_argument('urls', nargs='+')
    args = ap.parse_args()

    from crawler.fetcher import Fetcher
    os.makedirs(os.path.join(ROOT, 'logs'), exist_ok=True)
    log_file = os.path.join(ROOT, 'logs', datetime.now().strftime('crawler_%Y%m%d.log'))
    profile = os.path.join(ROOT, 'browser_profile')

    if args.cmd == 'run':
        from crawler.worker import Worker
        lock = single_instance(os.path.join(ROOT, 'state', 'worker.lock'))
        if lock is None:
            print('Worker đã đang chạy trên máy này (chạy ngầm hoặc ở cửa sổ khác). Không mở thêm.')
            return 3
        return Worker(args, log_file).run()

    if args.cmd == 'login':
        f = Fetcher(profile, headed=True)
        try:
            f.tab('main').goto(args.url)
            input('\nĐăng nhập trong cửa sổ Chrome vừa mở, xong thì quay lại đây bấm Enter để lưu phiên... ')
        finally:
            f.close()
        print('Đã lưu phiên đăng nhập vào thư mục browser_profile (chỉ trên máy này).')
        return 0

    if args.cmd == 'probe':
        from crawler.adapters import Ctx, probe, host_of
        from crawler.worker import load_sites, site_cfg
        sites = load_sites(args.sites or os.path.join(ROOT, 'sites.json'))
        cfg = site_cfg(args.url, sites)
        f = Fetcher(profile)
        try:
            report = probe(args.url, Ctx(f, cfg, cfg.get('source', ''), lambda: False))
        finally:
            f.close()
        out = os.path.join(ROOT, 'logs', f'probe_{host_of(args.url)}.txt')
        with open(out, 'w', encoding='utf-8') as fh:
            fh.write(report)
        print(report)
        print(f'\nĐã lưu báo cáo: {out}')
        return 0

    if args.cmd == 'enqueue':
        from crawler.sheets import Book, QUEUE
        from crawler.worker import now
        b = Book(args.sheet_id, args.credentials)
        batch = str(uuid.uuid4())
        mode = 'CONTINUE' if args.cont else ''
        b.append(QUEUE, [[str(uuid.uuid4()), batch, 'AUTO', u, '', 'QUEUED', now(), '', '', '', '', mode]
                         for u in args.urls])
        print(f'Đã thêm {len(args.urls)} link vào PYTHON QUEUE' + (' (QUÉT TIẾP).' if mode else '.'))
        return 0


if __name__ == '__main__':
    sys.exit(main() or 0)
