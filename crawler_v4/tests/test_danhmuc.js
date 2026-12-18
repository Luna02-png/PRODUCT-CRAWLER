// Cột DANH MỤC, chống bấm trùng và menu DỪNG (Crawler.gs + Album53.gs) với Google Sheet giả. Chạy: node tests/test_danhmuc.js
const fs = require('fs'), path = require('path'), vm = require('vm'), assert = require('assert');
const dir = path.join(__dirname, '..', 'apps_script');

class Sheet {
  constructor(name, rows) { this.name = name; this.d = rows; }
  getName() { return this.name; }
  getLastRow() { return this.d.length; }
  getLastColumn() { return Math.max(...this.d.map(r => r.length)); }
  getMaxRows() { return 1000; }
  getRange(r, c, nr = 1, nc = 1) {
    if (typeof r === 'string') { const m = r.match(/([A-Z])(\d+)/); c = m[1].charCodeAt(0) - 64; r = +m[2]; }
    const d = this.d, get = () => Array.from({length: nr}, (_, i) => Array.from({length: nc}, (_, j) => (d[r - 1 + i] || [])[c - 1 + j] ?? ''));
    return {getValue: () => get()[0][0], getDisplayValue: () => String(get()[0][0]), getValues: get,
      getDisplayValues: () => get().map(x => x.map(String)),
      setValue: v => { (d[r - 1] = d[r - 1] || [])[c - 1] = v; },
      setValues: v => v.forEach((row, i) => row.forEach((x, j) => { (d[r - 1 + i] = d[r - 1 + i] || [])[c - 1 + j] = x; }))};
  }
}
const names = [], toasts = [];
let id = 0, sheets = {};
const ss = {getSheetByName: n => sheets[n] || null, insertSheet: n => { names.push(n); throw Error('tạo sheet mới: ' + n); },
  toast: m => toasts.push(m), getActiveSheet: () => sheets['PYTHON QUEUE']};
const ctx = vm.createContext({console, SpreadsheetApp: {getActiveSpreadsheet: () => ss, flush() {}},
  Utilities: {getUuid: () => 'u' + ++id, formatDate: () => '2026-12-18 10:00:00'},
  LockService: {getDocumentLock: () => ({tryLock: () => true, waitLock() {}, releaseLock() {}})},
  PropertiesService: {getDocumentProperties: () => ({getProperties: () => ({})})}});
for (const f of ['Crawler.gs', 'Album53.gs']) vm.runInContext(fs.readFileSync(path.join(dir, f), 'utf8'), ctx);
const H = vm.runInContext('CW', ctx);
const line = (url, o = '', p = '', cat = '') => { const r = Array(17).fill(''); r[0] = true; r[2] = url; r[14] = o; r[15] = p; r[16] = cat; return r; };
const setup = (rows, hdr = H.CONTROL_HDR) => { sheets = {'CRAWLER CONTROL': new Sheet('CRAWLER CONTROL', [[...hdr], ...rows]),
  'PYTHON QUEUE': new Sheet('PYTHON QUEUE', [[...H.QUEUE_HDR]])}; return sheets['PYTHON QUEUE'].d; };
const all = () => true;

let q = setup([line('https://product.sihidropshipping.com/', 1, 1, 'giày nữ'), line('https://product.sihidropshipping.com', 2, 3, 'bags'),
  line('https://s.taobao.com/search?q=cu&page=2', '', 4, '鞋'), line('https://www.taobao.com/', 1, 2, 'ao'),
  line('https://product.sihidropshipping.com/searchResult?keyword=shoes', 1, 1), line('https://abc.com/list', '', '', 'x')]);
ctx.cw_enqueue_(all, 't');
assert.deepStrictEqual(q.slice(1).map(r => [r[3], r[12]]), [
  ['https://product.sihidropshipping.com/#danhmuc=gi%C3%A0y%20n%E1%BB%AF', 'p1:1'],
  ['https://product.sihidropshipping.com#danhmuc=bags', 'p2:3'],
  ['https://s.taobao.com/search?q=cu&page=2#danhmuc=%E9%9E%8B', 'p1:4'],
  ['https://www.taobao.com/#danhmuc=ao', 'p1:2'],
  ['https://product.sihidropshipping.com/searchResult?keyword=shoes', 'p1:1'],
  ['https://abc.com/list#danhmuc=x', '']]);
// bấm lần 2: không thêm gì. Cùng web khác danh mục thì vẫn là 2 việc khác nhau.
const before = q.length, again = ctx.cw_enqueue_(all, 't');
assert(again.add === 0 && again.skipped.length === 6 && q.length === before, JSON.stringify(again));
q = setup([line('https://s.taobao.com/search?page=2', 1, 1, 'a'), line('https://s.taobao.com/search?page=2', 1, 1, 'b'), line('https://s.taobao.com/search?page=2', 1, 1, 'a')]);
assert.strictEqual(ctx.cw_enqueue_(all, 't').add, 2);
// chưa có cột DANH MỤC: cột Q của người dùng không bị hiểu nhầm
q = setup([line('https://abc.com/list', '', '', 'ghi chú')], [...H.CONTROL_HDR.slice(0, 16), 'GHI CHÚ']);
ctx.cw_enqueue_(all, 't');
assert.strictEqual(q[1][3], 'https://abc.com/list');

// DỪNG: chỉ dùng cột STATUS, không tạo sheet CRAWLER COMMANDS / PROGRESS
q = setup([line('https://a.com/'), line('https://b.com/')]);
ctx.cw_enqueue_(all, 't');
q[1][5] = 'RUNNING';
ctx.dungHienTai55();
assert.deepStrictEqual(q.slice(1).map(r => r[5]), ['STOP_REQUESTED', 'QUEUED']);
ctx.dungTatCa55();
assert.deepStrictEqual(q.slice(1).map(r => r[5]), ['STOP_REQUESTED', 'CANCELLED']);
assert.deepStrictEqual(names, []);
console.log('DANH MUC + DUNG OK');
