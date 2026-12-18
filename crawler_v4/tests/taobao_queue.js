const assert = require('assert')
let result
const sheet = {appendRow:()=>{},
getLastRow:()=>2,
getRange:(r,c,n,w)=>({
 getValue:()=>({'O1':'START PAGE','P1':'END PAGE','M1':'PAGE RANGE'})[r],
 getValues:()=>[[true,'','https://s.taobao.com/search?q=abc',...Array(11).fill(''),start,end]],
 setValues:rows=>result=rows, setValue:()=>{}
})}
const queue={...sheet,getLastRow:()=>1}
const SpreadsheetApp={getActiveSpreadsheet:()=>({getSheetByName:name=>name===CW.CONTROL?sheet:queue,toast:()=>{}})}
const Utilities={getUuid:()=>1,formatDate:()=>''}
const LockService={getDocumentLock:()=>({tryLock:()=>true,releaseLock:()=>{}})}
let start='',end=''
for(const pair of [['','','p1:'],[2,5,'p2:5'],['',4,'p1:4'],[7,'','p7:'],[4,1,null]]) {
 [start,end]=pair
 result=null
 cw_enqueue_(()=>true,'test','CONTINUE')
 assert.equal(result&&result[0][12],pair[2])
 if(result)assert.equal(result[0][11],'CONTINUE')
}
console.log('Sheets queue OK')
