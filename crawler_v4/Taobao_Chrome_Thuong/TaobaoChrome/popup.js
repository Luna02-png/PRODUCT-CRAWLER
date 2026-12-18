function collect(){
  const u=new URL(location.href)
  if(u.origin!=='https://s.taobao.com'||!/^\/search\/?$/.test(u.pathname)||!u.searchParams.get('q'))throw Error('Mở trang tìm kiếm Taobao trước.')
  const visible=e=>e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden'
  if(/drag the slider to verify|请拖动滑块|滑动验证|扫码登录/i.test(document.body.innerText)||[...document.querySelectorAll('iframe[src*="punish"],iframe[src*="captcha"],iframe[src*="baxia"],input[type=password]')].some(visible))throw Error('Hãy hoàn tất xác minh trong Chrome trước.')
  const rows=new Map()
  for(const a of document.querySelectorAll('a[href*="item.htm"]')){
    if(!visible(a))continue
    const href=new URL(a.href),id=href.searchParams.get('id')
    if(!['item.taobao.com','detail.tmall.com','detail.tmall.hk'].includes(href.hostname)||!/^\d+$/.test(id))continue
    let box=a
    for(let i=0;i<5;i++){
      if(/doubleCardWrapper|itemCardWrapper|cardWrapper/i.test(box.className))break
      const p=box.parentElement
      if(!p||p===document.body||[...p.querySelectorAll('a[href*="item.htm"]')].some(x=>new URL(x.href).searchParams.get('id')!==id))break
      box=p
    }
    const field=s=>box.querySelector(s)?.textContent.trim()||''
    const pic=box.querySelector('img[class*="mainPic" i], [class*="mainPic" i] img')||box.querySelector('img')
    const shop=[...box.querySelectorAll('a[href]')].find(x=>/^(shop\d+\.taobao\.com|[\w-]+\.tmall\.com)$/.test(x.hostname)&&!['detail','www'].includes(x.hostname.split('.')[0]))
    const text=box.innerText
    const price=(text.match(/[¥￥]\s*([\d,]+(?:\s*\.\s*\d+)?)/)||[])[1]?.replace(/\s/g,'')||''
    const sales=field('[class*="realSales" i]')||text.match(/[\d,.]+万?\+?\s*人(?:付款|收货|购买)/)?.[0]||''
    const row={id,href:href.origin+'/item.htm?id='+id,title:field('[class*="title" i]')||a.title||pic?.alt||'',price,image:pic?.currentSrc||pic?.src||'',sold:sales,shop:field('[class*="shopName" i]')||shop?.innerText||'',shop_url:shop?shop.origin+shop.pathname:''}
    if(!rows.has(id)||row.title.length>rows.get(id).title.length)rows.set(id,row)
  }
  return {q:u.searchParams.get('q'),tab:u.searchParams.get('tab')||'',rows:[...rows.values()]}
}
async function run(){
 const msg=document.querySelector('#msg'),button=document.querySelector('#save')
 try{
  const [tab]=await chrome.tabs.query({active:true,currentWindow:true})
  if(!tab.url?.startsWith('https://s.taobao.com/search'))throw Error('Mở trang tìm kiếm Taobao trước.')
  const [res]=await chrome.scripting.executeScript({target:{tabId:tab.id},func:collect})
  const data=res.result
  if(!data?.rows.length)throw Error('Chưa đọc được sản phẩm. Kiểm tra xác minh và chờ trang tải xong.')
  msg.textContent=data.q+' • '+data.rows.length+' sản phẩm. Có giá: '+data.rows.filter(p=>p.price).length+'. Kiểm tra số lượng trước khi lưu.'
  button.disabled=false
  button.onclick=()=>{
    const a=document.createElement('a')
    a.href=URL.createObjectURL(new Blob([JSON.stringify(data)],{type:'application/json'}))
    a.download='TB_Chrome_'+Date.now()+'.json'
    a.click()
    button.disabled=true
    msg.textContent='Kiểm tra mục Tệp đã tải xuống trong Chrome.'
  }
 }catch(e){msg.textContent=e.message}
}
run()
