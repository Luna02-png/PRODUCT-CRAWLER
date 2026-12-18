// Replace existing Album53.gs. Run caiAlbum53 once after updating.
function caiAlbum53(){
  const ss=SpreadsheetApp.getActiveSpreadsheet(),view=ss.getSheetByName('PRODUCT VIEW');
  if(!view)throw Error('Thiếu PRODUCT VIEW');
  const h=view.getRange(1,1,1,view.getLastColumn()).getDisplayValues()[0];
  if(!h.includes('ALBUM ẢNH')){
    const c=view.getLastColumn()+1;
    if(c>view.getMaxColumns())view.insertColumnAfter(view.getMaxColumns());
    view.getRange(1,c).setValue('ALBUM ẢNH').setFontWeight('bold').setBackground('#e8f0fe');
    view.setColumnWidth(c,420);
  }
  if(!ScriptApp.getProjectTriggers().some(t=>t.getHandlerFunction()==='menuAlbum53'))
    ScriptApp.newTrigger('menuAlbum53').forSpreadsheet(ss).onOpen().create();
  menuAlbum53();
}
function menuAlbum53(){
  const ui=SpreadsheetApp.getUi();
  ui.createMenu('ALBUM ẢNH').addItem('Bổ sung ảnh cho dòng đang chọn','boSungAlbum53')
    .addItem('Xem tiến độ','xemTienDo55').addSeparator()
    .addItem('Dừng công việc đang chạy','dungHienTai55')
    .addItem('Dừng tất cả và hủy hàng chờ','dungTatCa55').addToUi();
  ui.createMenu('TIẾN ĐỘ / DỪNG').addItem('Xem tiến độ','xemTienDo55')
    .addItem('Xem công việc lỗi cần chạy lại','xemLoi56')
    .addItem('Chạy lại lỗi đã chọn','chayLaiLoiChon56')
    .addItem('Chạy lại tất cả lỗi hiện tại','chayLaiTatCaLoi56')
    .addItem('Xem hàng đợi','xemHangDoi55').addSeparator()
    .addItem('Dừng công việc đang chạy','dungHienTai55')
    .addItem('Hủy hoặc dừng các công việc đang chọn','dungDongChon55')
    .addItem('Dừng tất cả và hủy hàng chờ','dungTatCa55').addToUi();
  try{
    const n=p56Candidates_().length;
    if(n)SpreadsheetApp.getActiveSpreadsheet().toast('Có '+n+' công việc lỗi. Khi rảnh xác minh, dùng TIẾN ĐỘ / DỪNG > Chạy lại lỗi đã chọn.','CẦN CHẠY LẠI',15);
  }catch(e){}
}
function p55Queue_(){
  const q=SpreadsheetApp.getActiveSpreadsheet().getSheetByName('PYTHON QUEUE');
  if(!q)throw Error('Thiếu PYTHON QUEUE');
  return q;
}
function boSungAlbum53(){
  const ss=SpreadsheetApp.getActiveSpreadsheet(),v=ss.getActiveSheet();
  if(v.getName()!=='PRODUCT VIEW')throw Error('Chọn các dòng trong PRODUCT VIEW');
  const ids=new Map();
  for(const rg of ss.getActiveRangeList().getRanges()){
    const a=Math.max(2,rg.getRow()),b=Math.min(v.getLastRow(),rg.getLastRow());
    if(b<a)continue;
    for(const row of v.getRange(a,1,b-a+1,5).getDisplayValues()){
      const src=row[0].trim(),pid=row[4].trim();
      if(['TAOBAO','1688','SIHI'].includes(src)&&/^\d+$/.test(pid))ids.set(src+'|'+pid,[src,pid]);
    }
  }
  if(!ids.size)throw Error('Chưa chọn ID hợp lệ của Taobao, Tmall, 1688 hoặc SIHI.');
  const lock=LockService.getDocumentLock();lock.waitLock(10000);
  let added=0,skipped=0;
  try{
    const q=p55Queue_(),busy=new Set();
    const rows=q.getLastRow()>1?q.getRange(2,1,q.getLastRow()-1,13).getDisplayValues():[];
    for(const r of rows){
      if(!['QUEUED','RUNNING','STOP_REQUESTED'].includes(r[5].trim().toUpperCase()))continue;
      if(r[11]==='ALBUM53'){
        try{for(const [s,id] of JSON.parse(r[12]))busy.add(s+'|'+id)}catch(e){throw Error('Có lệnh album chờ bị lỗi. Kiểm tra PYTHON QUEUE trước khi thêm.')}
      }
    }
    const list=[...ids.entries()].filter(([key])=>{if(busy.has(key)){skipped++;return false}return true}).map(([,value])=>value);
    added=list.length;
    const jobs=[],batch=Utilities.getUuid(),when=Utilities.formatDate(new Date(),'Asia/Ho_Chi_Minh','yyyy-MM-dd HH:mm:ss');
    for(let i=0;i<list.length;i+=50)jobs.push([Utilities.getUuid(),batch,'ALBUM','ALBUM '+batch+' '+i,'','QUEUED',when,'','','','','ALBUM53',JSON.stringify(list.slice(i,i+50))]);
    if(jobs.length){
      const end=q.getLastRow()+jobs.length;
      if(end>q.getMaxRows())q.insertRowsAfter(q.getMaxRows(),end-q.getMaxRows());
      q.getRange(q.getLastRow()+1,1,jobs.length,13).setValues(jobs);
      SpreadsheetApp.flush();
    }
  }finally{lock.releaseLock()}
  ss.toast('Đã thêm '+added+' sản phẩm. Bỏ qua '+skipped+' sản phẩm đang chạy hoặc đang chờ.');
}
// Tiến độ nằm ở cột STATUS của CRAWLER CONTROL và ô N1 của PYTHON QUEUE, không cần sheet riêng.
function xemTienDo55(){cw_showStatus()}
function xemHangDoi55(){SpreadsheetApp.getActiveSpreadsheet().setActiveSheet(p55Queue_())}
function dungHienTai55(){p55Stop_('current')}
function dungTatCa55(){p55Stop_('all')}
function dungDongChon55(){
  const ss=SpreadsheetApp.getActiveSpreadsheet(),s=ss.getActiveSheet();
  if(s.getName()!=='PYTHON QUEUE')throw Error('Chọn công việc tại PYTHON QUEUE.');
  const ids=new Set();
  for(const r of ss.getActiveRangeList().getRanges()){
    const a=Math.max(2,r.getRow()),b=Math.min(s.getLastRow(),r.getLastRow());
    if(b>=a)for(const [id] of s.getRange(a,1,b-a+1,1).getDisplayValues())if(id)ids.add(id);
  }
  p55Stop_('selected',ids);
}
function p55Stop_(mode,ids){
  const lock=LockService.getDocumentLock();lock.waitLock(10000);
  let stopped=0,cancelled=0;
  try{
    const ss=SpreadsheetApp.getActiveSpreadsheet(),q=p55Queue_();
    const rows=q.getLastRow()>1?q.getRange(2,1,q.getLastRow()-1,13).getDisplayValues():[];
    const now=Utilities.formatDate(new Date(),'Asia/Ho_Chi_Minh','yyyy-MM-dd HH:mm:ss');
    rows.forEach((r,i)=>{
      const status=r[5].trim().toUpperCase();
      if(!['RUNNING','QUEUED','STOP_REQUESTED'].includes(status))return;
      if(mode==='current'&&status==='QUEUED'||mode==='selected'&&!ids.has(r[0]))return;
      if(status==='QUEUED'){
        q.getRange(i+2,6).setValue('CANCELLED');q.getRange(i+2,9).setValue(now);cancelled++;
        const cr=Number(r[4]),control=ss.getSheetByName('CRAWLER CONTROL');
        if(control&&cr>=2)control.getRange(cr,5).setValue('CANCELLED');
      }else{q.getRange(i+2,6).setValue('STOP_REQUESTED');stopped++}
    });
    SpreadsheetApp.flush();
    ss.toast('Đã gửi dừng '+stopped+' công việc, hủy '+cancelled+' công việc chờ.');
  }finally{lock.releaseLock()}
}

function p56Error_(state){return /^(FAILED|PARTIAL|BLOCKED|LOGIN REQUIRED)/.test(String(state).trim().toUpperCase())}
function p56Key_(r){
  if(r[11]==='ALBUM53'){
    try{return 'ALBUM|'+JSON.stringify(JSON.parse(r[12]).map(x=>x.join('|')).sort())}catch(e){return 'BAD|'+r[0]}
  }
  const key=typeof cw_key_==='function'?cw_key_(r[3]):String(r[3]).trim();
  return 'SCAN|'+key;
}
function p56Candidates_(){
  const q=p55Queue_(),rows=q.getLastRow()>1?q.getRange(2,1,q.getLastRow()-1,13).getDisplayValues():[];
  const latest=new Map();
  rows.forEach((r,i)=>{if(r[0])latest.set(p56Key_(r),{r,row:i+2})});
  const props=PropertiesService.getDocumentProperties().getProperties();
  return [...latest.values()].filter(x=>p56Error_(x.r[5])&&!props['retry56_'+x.r[0]]);
}
function xemLoi56(){
  const ss=SpreadsheetApp.getActiveSpreadsheet(),q=p55Queue_(),list=p56Candidates_();
  ss.setActiveSheet(q);
  if(!list.length){ss.toast('Không có lỗi hiện tại cần chạy lại.');return}
  q.setActiveRange(q.getRange(list[0].row,1,1,13));
  SpreadsheetApp.getUi().alert('Có '+list.length+' công việc lỗi hiện tại.\nChọn các dòng lỗi trong PYTHON QUEUE rồi bấm Chạy lại lỗi đã chọn khi sẵn sàng đăng nhập/xác minh.\nKhông cần sửa trạng thái bằng tay.');
}
function chayLaiLoiChon56(){
  const ss=SpreadsheetApp.getActiveSpreadsheet(),s=ss.getActiveSheet();
  if(s.getName()!=='PYTHON QUEUE')throw Error('Chọn dòng lỗi tại PYTHON QUEUE.');
  const ids=new Set();
  for(const rg of ss.getActiveRangeList().getRanges()){
    const a=Math.max(2,rg.getRow()),b=Math.min(s.getLastRow(),rg.getLastRow());
    if(b>=a)for(const [id] of s.getRange(a,1,b-a+1,1).getDisplayValues())if(id)ids.add(id);
  }
  p56Retry_(ids);
}
function chayLaiTatCaLoi56(){p56Retry_(null)}
function p56Retry_(ids){
  const lock=LockService.getDocumentLock();lock.waitLock(10000);
  let added=0,skipped=0;
  try{
    const q=p55Queue_(),all=q.getLastRow()>1?q.getRange(2,1,q.getLastRow()-1,13).getDisplayValues():[];
    const active=all.filter(r=>['QUEUED','RUNNING','STOP_REQUESTED'].includes(r[5].trim().toUpperCase()));
    const busyKeys=new Set(active.map(p56Key_)),busySku=new Set();
    for(const r of active)if(r[11]==='ALBUM53'){
      try{for(const pair of JSON.parse(r[12]))busySku.add(pair.join('|'))}catch(e){throw Error('Lệnh album đang chờ sai định dạng. Kiểm tra hàng đợi trước.')}
    }
    const candidates=p56Candidates_(),jobs=[],mapping=[];
    const props=PropertiesService.getDocumentProperties(),batch=Utilities.getUuid(),now=Utilities.formatDate(new Date(),'Asia/Ho_Chi_Minh','yyyy-MM-dd HH:mm:ss');
    for(const {r} of candidates){
      if(ids&&!ids.has(r[0]))continue;
      let payload=r[12],key=p56Key_(r);
      if(busyKeys.has(key)){skipped++;continue}
      if(r[11]==='ALBUM53'){
        let original;
        try{original=JSON.parse(payload)}catch(e){skipped++;continue}
        const list=original.filter(x=>!busySku.has(x.join('|')));
        if(!list.length){skipped++;continue}
        payload=JSON.stringify(list);
        list.forEach(x=>busySku.add(x.join('|')));
      }
      const id=Utilities.getUuid();
      jobs.push([id,batch,r[2],r[11]==='ALBUM53'?'ALBUM '+id:r[3],r[4],'QUEUED',now,'','','','',''+(r[11]==='ALBUM53'?'ALBUM53':'CONTINUE'),payload]);
      mapping.push(['retry56_'+r[0],id]);busyKeys.add(key);added++;
    }
    if(jobs.length){
      const end=q.getLastRow()+jobs.length;
      if(end>q.getMaxRows())q.insertRowsAfter(q.getMaxRows(),end-q.getMaxRows());
      q.getRange(q.getLastRow()+1,1,jobs.length,13).setValues(jobs);
      SpreadsheetApp.flush();
      for(const [k,v] of mapping)props.setProperty(k,v);
    }
  }finally{lock.releaseLock()}
  SpreadsheetApp.getActiveSpreadsheet().toast('Đã xếp lại '+added+' công việc lỗi. Bỏ qua '+skipped+' công việc trùng/đang chạy. Mở Chrome để xác minh khi cần.');
}
