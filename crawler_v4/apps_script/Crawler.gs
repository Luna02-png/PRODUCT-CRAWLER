/** PRODUCT CRAWLER V5 — Google Sheets menu (thay thế toàn bộ 2 file cũ: code crawler + menu).
 * Sheet chỉ là bảng điều khiển: đưa link vào PYTHON QUEUE và gửi lệnh DỪNG.
 * Việc quét do worker Python trên Windows làm (chạy ngầm: start_worker.bat / tools/install_autostart.bat),
 * worker tự nhận link mới trong ~10 giây, ghi kết quả về sheet sau MỖI trang.
 */
const CW = Object.freeze({
  TZ: 'Asia/Ho_Chi_Minh',
  CONTROL: 'CRAWLER CONTROL', QUEUE: 'PYTHON QUEUE', VIEW: 'PRODUCT VIEW',
  CHANGES: 'PRODUCT CHANGES', LOG: 'CRAWLER LOG', KEEP_DAYS: 30,
  CONTROL_HDR: ['RUN','SOURCE','COLLECTION URL','NORMALIZED URL','STATUS','TOTAL PRODUCTS','LAST SUCCESSFUL SCAN',
                'LAST ATTEMPT','ERROR MESSAGE','SCAN ID','SCHEDULE','HOUR (VN)','DAILY SYNC','MẬT KHẨU','START PAGE','END PAGE','DANH MỤC'],
  QUEUE_HDR: ['JOB ID','BATCH ID','SOURCE','COLLECTION URL','CONTROL ROW','STATUS','CREATED AT','STARTED AT',
              'FINISHED AT','PRODUCT COUNT','ERROR MESSAGE','MODE','PAGE RANGE'],
  VIEW_HDR: ['SOURCE','COLLECTION URL','PRODUCT NAME','PRODUCT URL','PRODUCT ID','STYLE CODE','DISPLAY PRICE',
             'CURRENCY','SIZE','VARIANT SKU','IMAGE URL','DATA STATUS','SCAN ID','LAST VERIFIED','SALES TEXT','SHOP NAME','SHOP URL','PRICE TIERS','TIER STATUS'],
  ST: 6, // STATUS column in PYTHON QUEUE
  HEARTBEAT: 'N1' // worker Python ghi 'WORKER ONLINE | thời gian | trạng thái' vào ô này của PYTHON QUEUE
});

function onOpen() {
  SpreadsheetApp.getUi().createMenu('PRODUCT CRAWLER')
    .addItem('SETUP / REPAIR SHEETS', 'cw_setup')
    .addItem('NÂNG CẤP CỘT (trang, DANH MỤC)', 'cw_upgradeTB')
    .addSeparator()
    .addItem('▶ QUÉT LINK ĐÃ TÍCH (cột RUN)', 'cw_queueSelected')
    .addItem('⏩ QUÉT TIẾP (lấy thêm, bỏ qua phần đã có): link đã tích / dòng đang chọn', 'cw_continueSelected')
    .addSeparator()
    .addItem('⏹ DỪNG LINK ĐANG QUÉT (giữ dữ liệu, sang link sau)', 'cw_stopCurrent')
    .addItem('⏹ DỪNG TẤT CẢ (giữ dữ liệu, huỷ link chờ)', 'cw_stopAll')
    .addSeparator()
    .addItem('XEM TRẠNG THÁI', 'cw_showStatus')
    .addItem('KIỂM TRA WORKER (máy Windows)', 'cw_checkWorker')
    .addItem('XEM HÀNG ĐỢI', 'cw_showQueue')
    .addItem('XEM PRODUCT VIEW', 'cw_showView')
    .addItem('DỌN HÀNG ĐỢI ĐÃ XONG', 'cw_cleanQueue')
    .addItem('DỌN LOG / CHANGES CŨ (30 ngày)', 'cw_prune')
    .addSeparator()
    .addItem('BẬT LỊCH QUÉT TỰ ĐỘNG (cột K, L, M)', 'cw_enableDailySync')
    .addItem('TẮT LỊCH QUÉT TỰ ĐỘNG', 'cw_disableDailySync')
    .addToUi();
}

// ------------------------------------------------------------------ setup
function cw_setup() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const c = cw_ensure_(ss, CW.CONTROL, CW.CONTROL_HDR, true);
  const n = Math.max(1, c.getMaxRows() - 1);
  c.getRange(2, 1, n, 1).insertCheckboxes();                       // A: RUN
  c.getRange(2, 13, n, 1).insertCheckboxes();                      // M: DAILY SYNC
  c.getRange(2, 11, n, 1).setDataValidation(SpreadsheetApp.newDataValidation()
    .requireValueInList(['DAILY', 'WEEKLY', 'OFF'], true).build()); // K: SCHEDULE
  c.getRange(2, 12, n, 1).setDataValidation(SpreadsheetApp.newDataValidation()
    .requireNumberBetween(0, 23).build());                         // L: HOUR (VN)
  c.getRange('N1').setNote('Không dùng để đăng nhập tự động. Đăng nhập web nhà cung cấp bằng tools/login_browser.bat. ' +
    'Cột ẩn KHÔNG bí mật với người có quyền xem sheet.');
  cw_ensure_(ss, CW.QUEUE, CW.QUEUE_HDR, false);
  cw_ensure_(ss, CW.VIEW, CW.VIEW_HDR.slice(0,14), false);
  cw_upgradeTB();
  // Xoá trigger của bản cũ (pc_resume, pc_scheduledTick) để không báo lỗi hàm không tồn tại.
  ScriptApp.getProjectTriggers().filter(t => /^pc_/.test(t.getHandlerFunction()))
    .forEach(t => ScriptApp.deleteTrigger(t));
  const props = PropertiesService.getDocumentProperties();
  ['pc_active_job_v1', 'pc_stop_v1'].forEach(k => props.deleteProperty(k));
  cw_toast_('Xong. Dán link vào CRAWLER CONTROL cột C, tích cột RUN, rồi chọn ▶ QUÉT.');
}

function cw_ensure_(ss, name, hdr, isControl) {
  let s = ss.getSheetByName(name);
  if (!s) s = ss.insertSheet(name);
  if (s.getMaxColumns() < hdr.length) s.insertColumnsAfter(s.getMaxColumns(), hdr.length - s.getMaxColumns());
  const cur = s.getRange(1, 1, 1, hdr.length).getDisplayValues()[0];
  const norm = x => String(x || '').trim().replace(/\s+/g, ' ').toUpperCase();
  const bad = [];
  hdr.forEach((h, i) => {
    if (isControl && i === 13) return; // cột N tuỳ ý
    if (cur[i] && norm(cur[i]) !== norm(h)) bad.push(String.fromCharCode(65 + i) + ': "' + cur[i] + '" ≠ "' + h + '"');
  });
  if (bad.length) throw new Error('Sai tiêu đề ' + name + ' (không ghi đè):\n' + bad.join('\n'));
  const out = hdr.slice();
  if (isControl && cur[13]) out[13] = cur[13];
  s.getRange(1, 1, 1, hdr.length).setValues([out]).setFontWeight('bold').setBackground('#e8f0fe');
  s.setFrozenRows(1);
  return s;
}

// ------------------------------------------------------------------ queue
// Chỉ đưa vào hàng đợi các dòng có tích ở cột A (RUN).
function cw_queueSelected() {
  const ticked = r => r[0] === true || String(r[0]).toUpperCase() === 'TRUE';
  const res = cw_enqueue_(ticked, 'Dòng chọn tay');
  if (!res.add && !res.skipped.length) { SpreadsheetApp.getUi().alert('Chưa tích link nào ở cột A (RUN).'); return; }
  SpreadsheetApp.getUi().alert('Đã đưa ' + res.add + ' link vào hàng đợi.' +
    (res.skipped.length ? '\nBỏ qua:\n' + res.skipped.join('\n') : '') +
    (res.add ? '\n\n' + cw_workerState_().hint : ''));
}

// QUÉT TIẾP: lấy thêm dữ liệu cho link đã quét. Worker bỏ qua SP / nhóm đã có, tiếp tục từ trang dừng lần trước,
// PRODUCT VIEW giữ nguyên và thêm SP mới vào dưới. Chọn link: tích cột RUN, hoặc (không tích dòng nào) bôi chọn
// các dòng trong CRAWLER CONTROL rồi bấm menu.
function cw_continueSelected() {
  const ss = SpreadsheetApp.getActiveSpreadsheet(), ui = SpreadsheetApp.getUi();
  const c = ss.getSheetByName(CW.CONTROL);
  if (!c) { ui.alert('Chạy SETUP / REPAIR SHEETS trước.'); return; }
  const ticked = r => r[0] === true || String(r[0]).toUpperCase() === 'TRUE';
  const anyTicked = c.getLastRow() > 1 && c.getRange(2, 1, c.getLastRow() - 1, 1).getValues().some(ticked);
  let pick = ticked, how = 'link đã tích';
  if (!anyTicked) {
    const sh = ss.getActiveSheet(), rows = new Set();
    if (sh.getName() === CW.CONTROL) {
      sh.getActiveRangeList().getRanges().forEach(rg => {
        for (let i = rg.getRow(); i <= rg.getLastRow(); i++) if (i >= 2) rows.add(i);
      });
    }
    if (!rows.size) {
      ui.alert('Tích cột RUN ở các link muốn quét tiếp, hoặc bôi chọn các dòng đó trong CRAWLER CONTROL rồi bấm lại menu.');
      return;
    }
    pick = (r, n) => rows.has(n);
    how = 'dòng đang chọn';
  }
  const res = cw_enqueue_(pick, 'Quét tiếp (' + how + ')', 'CONTINUE');
  if (!res.add && !res.skipped.length) { ui.alert('Các dòng đã chọn không có link (cột C).'); return; }
  ui.alert('QUÉT TIẾP ' + res.add + ' link (' + how + ').' +
    (res.skipped.length ? '\nBỏ qua:\n' + res.skipped.join('\n') : '') +
    (res.add ? '\n\nWorker bỏ qua phần đã có, chỉ lấy thêm. PRODUCT VIEW giữ nguyên, SP mới thêm vào dưới.\n\n' +
               cw_workerState_().hint : ''));
}

// ------------------------------------------------------------------ worker trên máy Windows
/** Đọc ô nhịp tim do worker Python ghi. Worker ghi ~1 phút / lần khi chờ và trong lúc quét. */
function cw_workerState_() {
  const q = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(CW.QUEUE);
  const raw = q ? String(q.getRange(CW.HEARTBEAT).getDisplayValue() || '') : '';
  const m = raw.match(/^WORKER (ONLINE|OFFLINE) \| (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) \| ?(.*)$/);
  const off = 'Chưa nhận tín hiệu mới từ worker. Link vẫn trong hàng đợi. Nếu đã bật, kiểm tra logs/worker_service.log.\n' +
    'Trên máy Windows chạy start_worker.bat (1 lần). Muốn tự bật mỗi khi mở máy thì chạy tools/install_autostart.bat.';
  if (!m) return {online: false, text: 'Chưa thấy worker nào báo về.', hint: off};
  const age = (Date.now() - Utilities.parseDate(m[2], CW.TZ, 'yyyy-MM-dd HH:mm:ss').getTime()) / 1000;
  const busy = /^ĐANG QUÉT/.test(m[3]);
  const online = m[1] === 'ONLINE' && age < (busy ? 20 * 60 : 3 * 60);  // quét trang chậm thì nhịp tim thưa hơn
  const ago = age < 90 ? Math.round(age) + ' giây trước' : Math.round(age / 60) + ' phút trước';
  const text = (online ? 'ĐANG CHẠY' : 'KHÔNG CHẠY') + ' | báo lần cuối ' + m[2] + ' (' + ago + ') | ' + m[3];
  return {online, text, hint: online
    ? (busy ? 'Worker đang quét link khác, xong sẽ tự quét link này.' : 'Worker đang chạy, sẽ tự bắt đầu trong khoảng 10 giây.')
    : off};
}

function cw_checkWorker() {
  const w = cw_workerState_();
  SpreadsheetApp.getUi().alert('WORKER (máy Windows): ' + w.text + (w.online ? '' : '\n\n' + w.hint));
}

/** Đưa vào PYTHON QUEUE các dòng CRAWLER CONTROL thoả pick(row, rowNumber). */
function cw_enqueue_(pick, reason, mode) {
  mode = mode || '';
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const c = ss.getSheetByName(CW.CONTROL), q = ss.getSheetByName(CW.QUEUE);
  if (!c || !q) throw new Error('Chạy SETUP / REPAIR SHEETS trước.');
  if (c.getRange('O1').getValue() !== 'START PAGE' || c.getRange('P1').getValue() !== 'END PAGE' ||
      q.getRange('M1').getValue() !== 'PAGE RANGE') throw new Error('Chạy menu NÂNG CẤP CỘT trước.');
  const hasCat = c.getRange('Q1').getValue() === 'DANH MỤC';
  const lock = LockService.getDocumentLock();
  if (!lock.tryLock(10000)) throw new Error('Sheet đang bận, thử lại sau vài giây.');
  try {
    const rows = c.getLastRow() > 1 ? c.getRange(2, 1, c.getLastRow() - 1, hasCat ? 17 : 16).getValues() : [];
    const active = new Set(cw_queueRows_(q).filter(r => ['QUEUED', 'RUNNING', 'STOP_REQUESTED'].includes(r.status))
      .map(r => cw_key_(r.url)));
    const batch = Utilities.getUuid(), when = cw_now_(), add = [], skipped = [];
    rows.forEach((r, i) => {
      let url = String(r[2] || '').trim();
      if (!url || !pick(r, i + 2)) return;
      const cat = hasCat ? String(r[16] || '').trim() : '';
      // Worker đọc phần #danhmuc= rồi tự đổi thành link tìm kiếm của web đó.
      if (cat) url = url.replace(/#.*$/, '') + '#danhmuc=' + encodeURIComponent(cat);
      const bad = cw_badUrl_(url);
      if (bad) { skipped.push('Dòng ' + (i + 2) + ': ' + bad); c.getRange(i + 2, 5, 1, 5)
        .setValues([['UNSUPPORTED URL', '', '', when, bad]]); return; }
      let pages = '';
      if (/^https:\/\/product\.sihidropshipping\.com\/?(searchResult\?|.*#danhmuc=)/i.test(url) || (cat && /^https:\/\/([a-z0-9-]+\.)*taobao\.com([\/#]|$)/i.test(url)) || /^https:\/\/[a-z0-9.-]+\.1688\.com\//i.test(url) || /^https:\/\/s\.taobao\.com\/search\/?\?/i.test(url)) {
        const a = String(r[14] ?? '').trim() || '1', b = String(r[15] ?? '').trim();
        if (!/^\d+$/.test(a) || +a < 1 || (b && (!/^\d+$/.test(b) || +b < +a))) {
          const msg = 'Trang phải là số nguyên dương, cuối ≥ đầu';
          skipped.push('Dòng ' + (i+2) + ': ' + msg);
          c.getRange(i+2,9).setValue(msg);
          return;
        }
        pages = 'p' + a + ':' + b;
      }
      const k = cw_key_(url);
      if (active.has(k)) { skipped.push('Dòng ' + (i + 2) + ': đã có trong hàng đợi'); return; }
      active.add(k);
      add.push([Utilities.getUuid(), batch, cw_sourceLabel_(url), url, i + 2, 'QUEUED', when, '', '', '', '', mode, pages]);
      c.getRange(i + 2, 5).setValue(mode === 'CONTINUE' ? 'QUEUED (QUÉT TIẾP)' : 'QUEUED');
      c.getRange(i + 2, 9).setValue('');
    });
    if (add.length) q.getRange(q.getLastRow() + 1, 1, add.length, CW.QUEUE_HDR.length).setValues(add);
    if (add.length) cw_log_('QUEUE', 'ENQUEUE', 'QUEUED', add.length, reason + ': ' + add.length + ' link');
    return {add: add.length, skipped};
  } finally { lock.releaseLock(); }
}

/** Như bản cũ: chỉ nhận link https công khai, không nhận localhost / IP / mạng nội bộ. */
function cw_badUrl_(url) {
  const m = String(url).match(/^https:\/\/([^\/?#:]+)/i);
  if (!m) return 'không phải link https';
  const host = m[1].toLowerCase();
  if (host === 'localhost' || /\.(local|internal|lan)$/.test(host) || /^\d+\.\d+\.\d+\.\d+$/.test(host) ||
      host.indexOf('.') < 0) return 'không nhận localhost / IP / mạng nội bộ';
  return '';
}

// ------------------------------------------------------------------ lịch tự động (giống bản cũ)
// Cột K = DAILY / WEEKLY (thứ Hai) / OFF, cột L = giờ VN (0-23), cột M = tích để bật.
// Apps Script chỉ đưa link vào hàng đợi đúng giờ; máy Windows phải đang chạy worker (start_worker.bat).
function cw_enableDailySync() {
  cw_deleteTriggers_('cw_scheduledTick');
  ScriptApp.newTrigger('cw_scheduledTick').timeBased().everyHours(1).create();
  cw_toast_('Đã bật. Mỗi giờ kiểm tra cột K/L/M. Nhớ để worker chạy trên máy Windows (start_worker.bat).');
}
function cw_disableDailySync() {
  cw_deleteTriggers_('cw_scheduledTick');
  cw_toast_('Đã tắt lịch quét tự động.');
}
function cw_scheduledTick() {
  const now = new Date(), props = PropertiesService.getDocumentProperties();
  const date = Utilities.formatDate(now, CW.TZ, 'yyyy-MM-dd');
  const hour = Number(Utilities.formatDate(now, CW.TZ, 'H')), dow = Number(Utilities.formatDate(now, CW.TZ, 'u'));
  const due = [];
  cw_enqueue_((r, n) => {
    const freq = String(r[10] || 'OFF').toUpperCase(), on = r[12] === true || String(r[12]).toUpperCase() === 'TRUE';
    if (!on || r[11] === '' || Number(r[11]) !== hour || !['DAILY', 'WEEKLY'].includes(freq)) return false;
    if (freq === 'WEEKLY' && dow !== 1) return false;
    if (props.getProperty('cw_sync_' + n) === date) return false;   // tối đa 1 lần / ngày
    due.push(n);
    return true;
  }, 'Lịch tự động');
  due.forEach(n => props.setProperty('cw_sync_' + n, date));
}
function cw_deleteTriggers_(fn) {
  ScriptApp.getProjectTriggers().filter(t => t.getHandlerFunction() === fn).forEach(t => ScriptApp.deleteTrigger(t));
}

// ------------------------------------------------------------------ trạng thái
function cw_showStatus() {
  const q = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(CW.QUEUE);
  if (!q) { SpreadsheetApp.getUi().alert('Chưa có hàng đợi. Chạy SETUP trước.'); return; }
  const rows = q.getLastRow() > 1 ? q.getRange(2, 1, q.getLastRow() - 1, CW.QUEUE_HDR.length).getValues() : [];
  const count = {}; let running = [];
  rows.forEach(r => {
    const st = String(r[CW.ST - 1]).trim().toUpperCase() || '(TRỐNG)';
    count[st] = (count[st] || 0) + 1;
    if (st === 'RUNNING' || st === 'STOP_REQUESTED') running.push(r[3] + '\n   ' + st + ' | ' + (r[9] || 0) + ' SP | bắt đầu ' + r[7]);
  });
  const sync = ScriptApp.getProjectTriggers().some(t => t.getHandlerFunction() === 'cw_scheduledTick');
  SpreadsheetApp.getUi().alert(
    'ĐANG QUÉT:\n' + (running.length ? running.join('\n') : '(không có)') +
    '\n\nHÀNG ĐỢI:\n' + Object.keys(count).map(k => k + ': ' + count[k]).join('\n') +
    '\n\nLịch tự động: ' + (sync ? 'BẬT' : 'TẮT') +
    '\n\nWORKER (máy Windows): ' + cw_workerState_().text);
}

function cw_log_(module, action, status, count, msg) {
  const s = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(CW.LOG);
  if (!s) return;
  s.appendRow([cw_now_(), '', '', '', module, action, status, '', '', count, '', msg]);
}

// ------------------------------------------------------------------ stop
function cw_stopCurrent() {
  const n = cw_setStatus_(['RUNNING'], 'STOP_REQUESTED');
  cw_toast_(n ? 'Đã gửi lệnh dừng. Worker lưu trang đang quét rồi chuyển sang link tiếp theo (vài giây).'
              : 'Không có link nào đang quét.');
}

function cw_stopAll() {
  const n = cw_setStatus_(['RUNNING'], 'STOP_REQUESTED');
  const m = cw_setStatus_(['QUEUED'], 'CANCELLED');
  cw_toast_('Đã dừng ' + n + ' link đang quét (dữ liệu giữ nguyên) và huỷ ' + m + ' link đang chờ.');
}

function cw_setStatus_(from, to) {
  const ss = SpreadsheetApp.getActiveSpreadsheet(), q = ss.getSheetByName(CW.QUEUE), c = ss.getSheetByName(CW.CONTROL);
  if (!q) return 0;
  let n = 0;
  cw_queueRows_(q).forEach(r => {
    if (!from.includes(r.status)) return;
    q.getRange(r.row, CW.ST).setValue(to);
    if (to === 'CANCELLED') {
      q.getRange(r.row, 9).setValue(cw_now_());
      const cr = Number(r.controlRow);
      if (c && cr >= 2) c.getRange(cr, 5).setValue('CANCELLED');
    }
    n++;
  });
  return n;
}

// ------------------------------------------------------------------ views
function cw_showQueue() { cw_activate_(CW.QUEUE); }
function cw_showView() { cw_activate_(CW.VIEW); }
function cw_activate_(name) {
  const s = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(name);
  if (!s) { SpreadsheetApp.getUi().alert('Chưa có sheet ' + name + '. Chạy SETUP trước.'); return; }
  SpreadsheetApp.setActiveSheet(s);
}

function cw_cleanQueue() {
  const q = SpreadsheetApp.getActiveSpreadsheet().getSheetByName(CW.QUEUE);
  if (!q || q.getLastRow() < 2) return;
  // Worker ghi kết quả theo số dòng: dọn lúc đang quét sẽ làm lệch dòng.
  if (cw_queueRows_(q).some(r => ['RUNNING', 'STOP_REQUESTED'].includes(r.status))) {
    cw_toast_('Đang có link chạy. Dừng hoặc chờ xong rồi dọn hàng đợi.');
    return;
  }
  const keep = q.getRange(2, 1, q.getLastRow() - 1, CW.QUEUE_HDR.length).getValues()
    .filter(r => ['QUEUED', 'RUNNING', 'STOP_REQUESTED'].includes(String(r[CW.ST - 1]).toUpperCase()));
  q.getRange(2, 1, q.getLastRow() - 1, CW.QUEUE_HDR.length).clearContent();
  if (keep.length) q.getRange(2, 1, keep.length, CW.QUEUE_HDR.length).setValues(cw_asText_(keep));
  cw_toast_('Đã dọn hàng đợi, giữ ' + keep.length + ' link chưa xong.');
}

function cw_prune() {
  const ss = SpreadsheetApp.getActiveSpreadsheet(), cut = Date.now() - CW.KEEP_DAYS * 86400000;
  [[CW.CHANGES, 7], [CW.LOG, 0]].forEach(([name, col]) => {
    const s = ss.getSheetByName(name);
    if (!s || s.getLastRow() < 2) return;
    const w = s.getLastColumn(), rows = s.getRange(2, 1, s.getLastRow() - 1, w).getValues();
    const keep = rows.filter(r => { const d = new Date(String(r[col]).replace(' ', 'T')); return isNaN(d) || d.getTime() >= cut; });
    s.getRange(2, 1, rows.length, w).clearContent();
    if (keep.length) s.getRange(2, 1, keep.length, w).setValues(cw_asText_(keep));
  });
  cw_toast_('Đã giữ log/changes ' + CW.KEEP_DAYS + ' ngày gần nhất.');
}

// ------------------------------------------------------------------ helpers
/** Dữ liệu đọc từ sheet (tên SP cào từ web...) ghi lại ĐÚNG NGUYÊN CHỮ, giống RAW bên Python:
 *  chuỗi bắt đầu bằng = + - @ KHÔNG bị biến thành công thức (vd =IMPORTDATA gửi dữ liệu ra ngoài),
 *  '00123' không bị đổi thành số 123. Dấu ' ở đầu chỉ đánh dấu "chữ", không hiện trong ô. */
function cw_asText_(rows) {
  return rows.map(r => r.map(v => (typeof v === 'string' && v !== '') ? "'" + v : v));
}

function cw_queueRows_(q) {
  if (q.getLastRow() < 2) return [];
  return q.getRange(2, 1, q.getLastRow() - 1, CW.QUEUE_HDR.length).getValues().map((r, i) => ({
    row: i + 2, url: String(r[3]), controlRow: r[4], status: String(r[CW.ST - 1]).trim().toUpperCase()
  }));
}
function cw_key_(url) {
  return String(url).trim().toLowerCase().replace(/^https:\/\/www\./, 'https://').replace(/[?&](utm_[^=&#]+|page)=[^&#]*/g, '')
    .replace(/[?&]$/, '').replace(/\/$/, '');
}
function cw_sourceLabel_(url) {
  const m = String(url).match(/^https:\/\/([^\/?#]+)/i);
  if (!m) return 'UNKNOWN';
  const parts = m[1].toLowerCase().replace(/^www\./, '').split('.');
  return (parts.length > 1 ? parts[parts.length - 2] : parts[0]).toUpperCase();
}
function cw_now_() { return Utilities.formatDate(new Date(), CW.TZ, 'yyyy-MM-dd HH:mm:ss'); }
function cw_toast_(m) { SpreadsheetApp.getActiveSpreadsheet().toast(m, 'PRODUCT CRAWLER', 8); }

// Add only new headers. Preserve checkbox values, triggers and existing cells.
function cw_upgradeTB() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const changes = [];
  for (const [name, start, hdr] of [[CW.CONTROL,15,CW.CONTROL_HDR.slice(14)],
      [CW.QUEUE,13,['PAGE RANGE']], [CW.VIEW,15,CW.VIEW_HDR.slice(14)],
      ['PRODUCT DATABASE',27,CW.VIEW_HDR.slice(14)]]) {
    const s = ss.getSheetByName(name);
    if (!s) {
      if (name === 'PRODUCT DATABASE') continue;
      throw new Error('Thiếu sheet ' + name);
    }
    if (name === CW.VIEW || name === 'PRODUCT DATABASE') {
      const last = s.getLastColumn();
      const existing = s.getRange(1,1,1,Math.max(1,last)).getValues()[0].slice(start-1);
      const missing = hdr.filter(h => !existing.includes(h));
      if (missing.length) {
        const col = Math.max(start,last+1);
        const more = col + missing.length - 1 - s.getMaxColumns();
        if (more > 0) s.insertColumnsAfter(s.getMaxColumns(),more);
        missing.forEach((h,i) => changes.push([s.getRange(1,col+i),h]));
      }
      continue;
    }
    const need = start + hdr.length - 1 - s.getMaxColumns();
    if (need > 0) s.insertColumnsAfter(s.getMaxColumns(), need);
    hdr.forEach((h,i) => {
      const cell = s.getRange(1,start+i);
      if (cell.getValue() === h) return;
      if (!s.getRange(1,start+i,Math.max(1,s.getLastRow()),1).isBlank())
        throw new Error(name + ' ' + cell.getA1Notation() + ' đã có dữ liệu. Dừng nâng cấp.');
      changes.push([cell,h]);
    });
  }
  changes.forEach(([cell,h]) => cell.setValue(h).setFontWeight('bold').setBackground('#e8f0fe'));
  cw_toast_('Đã đủ cột. O / P: khoảng trang (trống = quét hết). Q DANH MỤC: gõ từ khoá, worker tự tìm trên web ở cột C.');
}
