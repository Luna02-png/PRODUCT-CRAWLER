"""Google Sheets I/O with gspread. Tables are loaded once per job and written in batches
after every page (so a stop never loses scanned pages)."""
from __future__ import annotations

import re
import time

from .model import (PRODUCTS_HDR, VARIANTS_HDR, MEMBERS_HDR, CHANGES_HDR, LOG_HDR, VIEW_HDR, QUEUE_HDR)

CONTROL = 'CRAWLER CONTROL'
DB, VAR, MEMBERS, CHANGES, LOG, VIEW, QUEUE = ('PRODUCT DATABASE', 'PRODUCT VARIANTS', 'COLLECTION MEMBERS',
                                               'PRODUCT CHANGES', 'CRAWLER LOG', 'PRODUCT VIEW', 'PYTHON QUEUE')
SCHEMAS = {DB: PRODUCTS_HDR, VAR: VARIANTS_HDR, MEMBERS: MEMBERS_HDR, CHANGES: CHANGES_HDR, LOG: LOG_HDR,
           VIEW: VIEW_HDR, QUEUE: QUEUE_HDR}

# CRAWLER CONTROL columns (1-based)
CTRL = {'source': 2, 'normal': 4, 'status': 5, 'count': 6, 'success': 7, 'attempt': 8, 'error': 9, 'scan': 10}
# PYTHON QUEUE columns (1-based)
Q = {h: i + 1 for i, h in enumerate(QUEUE_HDR)}

HEARTBEAT_CELL = 'N1'
STOP_STATUSES = {'STOP_REQUESTED', 'STOP', 'CANCELLED'}


def col_letter(n: int) -> str:
    s = ''
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def norm(h) -> str:
    return re.sub(r'\s+', ' ', str(h or '')).strip().upper()


def cell(v):
    if v is None:
        return ''
    if isinstance(v, bool):
        return 'TRUE' if v else 'FALSE'
    return v


class SchemaError(Exception):
    pass


def ensure_ws(book, name, header):
    try:
        ws = book.worksheet(name)
    except Exception:
        ws = book.add_worksheet(name, rows=1000, cols=max(len(header), 26))
        ws.update(range_name='A1', values=[header], value_input_option='RAW')
        ws.freeze(rows=1)
        return ws
    # Only the V4 prefix has fixed positions. Never claim user columns.
    base = {DB:26, VIEW:14}.get(name)
    extensions = header[base:] if base else []
    if base:
        header = header[:base]
    if ws.col_count < len(header):
        ws.add_cols(len(header) - ws.col_count)
    first = ws.row_values(1)
    extra = {DB:26, VIEW:14, QUEUE:12}.get(name)
    if extra is not None:
        for i in range(extra, len(header)):
            if not (first[i] if i < len(first) else '') and any(ws.col_values(i+1)[1:]):
                raise SchemaError(f'{name}: cột {col_letter(i+1)} có dữ liệu, dừng nâng cấp')
    if not any(first):
        first = []
    bad = [f'{col_letter(i + 1)}: "{first[i] if i < len(first) else ""}" != "{h}"'
           for i, h in enumerate(header) if i < len(first) and first[i] and norm(first[i]) != norm(h)]
    if bad:
        raise SchemaError(f'Sai tiêu đề sheet {name} (không ghi đè):\n' + '\n'.join(bad))
    for i, h in enumerate(header):
        if i >= len(first) or not first[i]:
            ws.update(range_name=f'{col_letter(i+1)}1', values=[[h]], value_input_option='RAW')
    if extensions:
        missing = [h for h in extensions if h not in first[base:]]
        if missing:
            # Even a blank-looking formula/checkbox column must be left alone.
            start = ws.col_count + 1
            ws.add_cols(len(missing))
            ws.update(range_name=f'{col_letter(start)}1', values=[missing], value_input_option='RAW')
    return ws


class Table:
    """In-memory copy of a sheet keyed by some columns; upserts are flushed in batches."""

    def __init__(self, ws, header, key_cols):
        self.ws, self.header, self.key_cols = ws, header, key_cols
        self.width = len(header)
        self.load()

    def key_of(self, row):
        return '|'.join(str(row[i]).strip() for i in self.key_cols)

    def load(self):
        values = self.ws.get_all_values()
        base = 14 if self.header == VIEW_HDR else 26 if self.header == PRODUCTS_HDR else self.width
        cols = list(range(base))
        for h in self.header[base:]:
            matches = [i for i,v in enumerate(values[0]) if i >= base and v == h]
            if len(matches) != 1:
                raise SchemaError(f'Thiếu hoặc trùng tiêu đề {h}. Chạy nâng cấp V5.1.1.')
            cols.append(matches[0])
        self.blocks = []
        for j,i in enumerate(cols):
            if not j or i != cols[j-1]+1:
                self.blocks.append([j,j+1,i])
            else:
                self.blocks[-1][1] += 1
        self.rows = [[r[i] if i < len(r) else '' for i in cols] for r in values[1:]]
        # drop trailing empty rows so appends go right after the data
        while self.rows and not any(str(x).strip() for x in self.rows[-1]):
            self.rows.pop()
        self.index = {}
        for i, r in enumerate(self.rows):
            if any(str(x).strip() for x in r):
                self.index.setdefault(self.key_of(r), i)
        self.dirty, self.new_from = set(), len(self.rows)

    def get(self, key):
        i = self.index.get(key)
        return None if i is None else self.rows[i]

    def upsert(self, row, merge=True):
        row = [cell(v) for v in (list(row) + [''] * self.width)[:self.width]]
        key = self.key_of(row)
        i = self.index.get(key)
        if i is None:
            self.index[key] = len(self.rows)
            self.rows.append(row)
            return 'new'
        old = self.rows[i]
        if merge:
            row = [old[c] if (v == '' and old[c] != '') else v for c, v in enumerate(row)]
        if [str(x) for x in row] != [str(x) for x in old]:
            self.rows[i] = row
            if i < self.new_from:
                self.dirty.add(i)
            return 'updated'
        return 'same'

    def set_cell(self, key, col_idx, value):
        i = self.index.get(key)
        if i is None:
            return
        self.rows[i][col_idx] = value
        if i < self.new_from:
            self.dirty.add(i)

    def flush(self):
        data = []
        def write(start, end):
            for left,right,pos in getattr(self,'blocks',[(0,self.width,0)]):
                first,last = col_letter(pos+1),col_letter(pos+right-left)
                data.append({'range': f'{first}{start+2}:{last}{end+1}',
                             'values': [row[left:right] for row in self.rows[start:end]]})
        block = []
        for i in sorted(self.dirty):
            if block and i != block[-1]+1:
                write(block[0],block[-1]+1)
                block = []
            block.append(i)
        if block:
            write(block[0],block[-1]+1)
        if len(self.rows) > self.new_from:
            need = len(self.rows)+1
            if self.ws.row_count < need:
                self.ws.add_rows(need-self.ws.row_count+200)
            write(self.new_from,len(self.rows))
        if data:
            retry(lambda: self.ws.batch_update(fresh(data), value_input_option='RAW'))
        self.dirty, self.new_from = set(), len(self.rows)

    def clear(self):
        ranges = [f'{col_letter(pos+1)}2:{col_letter(pos+right-left)}{max(2,self.ws.row_count)}'
                  for left,right,pos in self.blocks]
        retry(lambda: self.ws.batch_clear(ranges))
        self.rows, self.index, self.dirty, self.new_from = [], {}, set(), 0


def fresh(data):
    """gspread rewrites data[i]['range'] in place ('A2' -> "'SHEET'!A2"); a retry with the same list would send
    "'SHEET'!'SHEET'!A2" -> HTTP 400. Give every attempt its own copy."""
    return [dict(d) for d in data]


def retry(fn, tries=5):
    for i in range(tries):
        try:
            return fn()
        except Exception as e:  # gspread APIError 429/5xx
            msg = str(e)
            if i == tries - 1 or not re.search(r'429|500|502|503|Quota|RATE_LIMIT|timed out|Connection', msg, re.I):
                raise
            time.sleep(min(60, 5 * (2 ** i)))


class Book:
    def __init__(self, sheet_id, credentials):
        import gspread
        gc = gspread.service_account(filename=credentials)
        self.book = gc.open_by_key(sheet_id)
        self.ws = {}
        for name, hdr in SCHEMAS.items():
            self.ws[name] = ensure_ws(self.book, name, hdr)
        self.control = self.book.worksheet(CONTROL)
        self._stop_cache = (0.0, '')

    # ------------------------------------------------------------- queue
    def queue_rows(self):
        vals = retry(lambda: self.ws[QUEUE].get_all_values())
        return [(i + 2, (r + [''] * len(QUEUE_HDR))[:len(QUEUE_HDR)]) for i, r in enumerate(vals[1:])]

    def claim_next(self, when):
        """Pick the oldest job: RUNNING (left over after a crash) first, then QUEUED."""
        rows = self.queue_rows()
        for wanted in ('RUNNING', 'QUEUED'):
            for n, r in rows:
                if r[Q['STATUS'] - 1].strip().upper() == wanted and r[Q['COLLECTION URL'] - 1].strip():
                    # đọc lại ngay trước khi nhận: bấm DỪNG / HUỶ đúng lúc này không bị ghi đè thành RUNNING
                    if str(retry(lambda: self.ws[QUEUE].cell(n, Q['STATUS']).value) or '').strip().upper() != wanted:
                        continue
                    self.queue_update(n, STATUS='RUNNING', **({'STARTED AT': when} if wanted == 'QUEUED' else {}))
                    return {'row': n, 'job_id': r[0], 'batch_id': r[1], 'source': r[2], 'url': r[3].strip(),
                            'control_row': r[4], 'resumed': wanted == 'RUNNING',
                            'page_range': r[12], 'mode': r[Q['MODE'] - 1].strip().upper()}
        return None

    def queue_update(self, n, **fields):
        data = [{'range': f'{col_letter(Q[k.replace("_", " ")])}{n}', 'values': [[cell(v)]]}
                for k, v in fields.items()]
        retry(lambda: self.ws[QUEUE].batch_update(fresh(data), value_input_option='RAW'))

    def stop_requested(self, n, every=4.0) -> bool:
        t, val = self._stop_cache
        if time.time() - t < every:
            return val in STOP_STATUSES
        try:
            val = retry(lambda: self.ws[QUEUE].cell(n, Q['STATUS']).value or '').strip().upper()
        except Exception:
            val = ''
        self._stop_cache = (time.time(), val)
        return val in STOP_STATUSES

    def heartbeat(self, state, every=60.0, force=False, online=True):
        """PYTHON QUEUE!N1 = 'WORKER ONLINE | time | state'. The sheet menu reads it to tell you
        whether the worker on the Windows PC is running."""
        t = time.time()
        if not force and t - getattr(self, '_hb', 0.0) < every:
            return
        self._hb = t
        from .worker import now
        try:
            self.ws[QUEUE].update(range_name=HEARTBEAT_CELL, values=[[f"WORKER {'ONLINE' if online else 'OFFLINE'} | {now()} | {state}"]],
                                  value_input_option='RAW')
        except Exception:
            pass

    def reset_stop_cache(self):
        self._stop_cache = (0.0, '')

    # ------------------------------------------------------------- control
    def control_update(self, row, **fields):
        try:
            row = int(row)
        except (TypeError, ValueError):
            return
        if row < 2:
            return
        data = [{'range': f'{col_letter(CTRL[k])}{row}', 'values': [[cell(v)]]} for k, v in fields.items() if k in CTRL]
        if data:
            retry(lambda: self.control.batch_update(fresh(data), value_input_option='RAW'))

    # ------------------------------------------------------------- append-only
    def append(self, name, rows):
        if not rows:
            return
        rows = [[cell(v) for v in r] for r in rows]
        retry(lambda: self.ws[name].append_rows(rows, value_input_option='RAW', insert_data_option='INSERT_ROWS',
                                                table_range='A1'))
