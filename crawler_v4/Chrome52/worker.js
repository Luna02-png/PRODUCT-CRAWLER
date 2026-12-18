importScripts('pair.js')
const sleep=ms=>new Promise(r=>setTimeout(r,ms))
async function send(data={}){
 const r=await fetch('http://127.0.0.1:18752/v52',{method:'POST',headers:{'X-Pair':PAIR,'Content-Type':'application/json'},body:JSON.stringify(data),signal:AbortSignal.timeout(10000),redirect:'error',credentials:'omit'})
 if(!r.ok)throw Error('Kết nối '+r.status)
 return r.json()
}
function badge(text,title){
 chrome.action.setBadgeText({text})
 chrome.action.setTitle({title})
}
function tabsBusy(error){
 return /tabs cannot be edited right now|user may be dragging a tab/i.test(error?.message||String(error))
}
async function editTab(task,operation){
 let last
 for(let attempt=0;attempt<25;attempt++){
   if(!(await send({id:task.id,progress:attempt?'Chrome tạm khóa tab, đang chờ thử lại':'Chuẩn bị tab Chrome'})).active){
     throw Error('Công việc đã dừng hoặc đã chuyển sang lệnh khác.')
   }
   try{return await operation()}
   catch(error){
     if(!tabsBusy(error))throw error
     last=error
     badge('CHỜ','Chrome đang bận thao tác tab, tự thử lại')
     await sleep(1000)
   }
 }
 throw Error('Chrome vẫn đang khóa thao tác tab sau 25 lần thử. Thả thao tác kéo tab rồi quét tiếp. '+(last?.message||''))
}
function readPage(task){
 const u=new URL(location.href),want=new URL(task.url)
 const vis=e=>e&&e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden'
 const text=document.body?.innerText||''
 if(/login\.|passport|punish|captcha|\/login/i.test(u.hostname+u.pathname)||/drag the slider to verify|verify to ensure normal access|请拖动滑块|滑动验证|请登录后|扫码登录|访问受限/i.test(text)||[...document.querySelectorAll('iframe[src*="login"],iframe[src*="punish"],iframe[src*="captcha"],iframe[src*="baxia"],input[type=password],#nocaptcha,.nc-container')].some(vis))return {gate:true}
 const itemHost=h=>['item.taobao.com','detail.tmall.com','detail.tmall.hk'].includes(h)
 if((u.origin!==want.origin&&!(itemHost(want.hostname)&&itemHost(u.hostname)))||(itemHost(want.hostname)&&u.searchParams.get('id')!==want.searchParams.get('id'))||u.pathname.replace(/\/$/,'')!==want.pathname.replace(/\/$/,'')||['keywords','q'].some(k=>want.searchParams.has(k)&&u.searchParams.get(k)!==want.searchParams.get(k)))return {wrong:true}
 const htmlEscape=s=>String(s||'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
 const esc=htmlEscape
 const tb=task.kind==='tb'
 function shop(box){
   const a=[...box.querySelectorAll('a[href]')].find(a=>a.protocol==='https:'&&(tb?/^(shop\d+\.taobao\.com|[\w-]+\.tmall\.com)$/.test(a.hostname)&&!['detail','www'].includes(a.hostname.split('.')[0]):/^[\w-]+\.1688\.com$/.test(a.hostname)&&!['detail','s','login','www','offer'].includes(a.hostname.split('.')[0])))
   const name=box.querySelector('[class*="shopName" i],[class*="shopNick" i],[class*="company" i]')?.innerText||a?.innerText||''
   const label='<span class="shopName company">'+esc(name.slice(0,180))+'</span>'
   return a?'<a class="shop" href="'+esc(a.origin+a.pathname)+'">'+label+'</a>':label
 }
 if(task.kind==='detail'){
   function skuOptions(){
     const roots=[...document.querySelectorAll('[class*="sku" i],.tb-prop,[data-property],.obj-leading')];
     const out=new Map();
     for(const root of roots){
       if(root.closest('footer,nav,[class*="recommend" i],[class*="description" i]'))continue;
       for(const img of root.querySelectorAll('img,[style*="background-image"]')){
         const el=img.closest('[data-vid],[data-value],[data-pv],[role="radio"],button,li,[class*="valueItem" i],[class*="skuItem" i],[class*="sku-item" i]')||img.parentElement;
         if(!el||!vis(el)||el.closest('a[href], [class*="size" i]'))continue;
         const raw=img.dataset.src||img.getAttribute('src')||img.currentSrc||img.style.backgroundImage;
         if(!raw||!raw.includes('alicdn.com'))continue;
         const label=(el.title||el.getAttribute('aria-label')||el.innerText||img.getAttribute('alt')||el.getAttribute('data-value')||el.getAttribute('data-vid')||'').trim();
         const native=el.getAttribute('data-vid')||el.getAttribute('data-value')||el.getAttribute('data-pv')||'';
         const key=(native||label)+'|'+raw.replace(/(\.(?:jpg|png|webp|jpeg))_.+$/i,'$1');
         if(!out.has(key))out.set(key,{key,label,el});
       }
     }
     return [...out.values()];
   }
   const choices=skuOptions();
   if(task.skuClick){
     const choice=choices.find(x=>x.key===task.skuClick);
     if(!choice)return {skuMissing:true};
     if(choice.el.closest('[disabled],[aria-disabled=true],[class*="disabled" i]'))return {skuDisabled:true};
     choice.el.scrollIntoView({block:'center'});
     choice.el.click();
     return {skuClicked:true};
   }
   function gallery(){
     const excluded='[class*="recommend" i],[class*="related" i],[class*="review" i],[class*="comment" i],[class*="description" i],footer,nav,[class*="sku" i],[class*="video" i]'
     const groups=['[class*="thumbnailList" i],[class*="thumbList" i],[class*="thumb-list" i],[class*="thumbnail-list" i],#J_UlThumb,.tb-thumb,.tab-content .tab-trigger,[class*="smallPicList" i],[class*="picList" i],[class*="imageList" i],[class*="imgList" i],[class*="previewList" i],[class*="image-list" i]',
       '[class*="gallery" i],[class*="mainPic" i],[class*="mainImage" i],[class*="main-image" i],[class*="picGallery" i],[class*="detailPic" i],#mod-detail-bd .mod-detail-gallery,#J_DetailMeta .tb-gallery']
     function read(root,includeSku=false){
       const out=new Map()
       for(const node of root.querySelectorAll('img,[data-src],[data-img],[style*="background-image"]')){
         if((!includeSku&&node.closest(excluded))||/logo|avatar|icon|qrcode|badge/i.test(node.className))continue
         const vals=[node.dataset?.original,node.dataset?.src,node.dataset?.img,node.getAttribute('src'),node.currentSrc,node.style.backgroundImage?.match(/url\(["']?([^"')]+)/)?.[1]]
         for(const value of vals){
           if(!value||!/^((https?:)?\/\/)/.test(value))continue
           let u
           try{u=new URL(value,location.href)}catch{continue}
           if(!/^[a-z0-9.-]+\.alicdn\.com$/i.test(u.hostname)||!(/\.(jpg|jpeg|png|webp|avif)(_|$)/i.test(u.pathname))||u.port||u.username||u.password)continue
           const key=u.pathname.replace(/(\.(?:jpg|jpeg|png|webp))_.+$/i,'$1')
           if(!/\/imgextra\/|\/bao\/uploaded\/|\/img\/ibank\/|\/tfscom\/|O1CN|!!/i.test(key))continue
           const thumb=/\.(jpg|png|jpeg|webp)_\d+x\d+/i.test(u.pathname)
           const link='https://'+u.hostname+(thumb?key:u.pathname)
           const score=thumb?0:1
           if(!out.has(key)||score>out.get(key).score)out.set(key,{link,score})
         }
       }
       return [...out.values()].map(v=>v.link)
     }
     let best=[]
     for(const group of groups){
       for(const root of document.querySelectorAll(group)){
         if(root.closest(excluded)||!vis(root)||root.getBoundingClientRect().top>innerHeight*1.7)continue
         const urls=read(root)
         if(urls.length>best.length&&urls.length<=80)best=urls
       }
       if(best.length>=2)break
     }
     const main=[...new Map(best.map(link=>[link.replace(/(\.(?:jpg|png|webp|jpeg))_.+$/i,'$1'),link])).values()];
     const sku=choices.map(({key,label,el})=>({key,label,images:read(el,true)}));
     return {main,sku};
   }
   const {main,sku}=gallery();
   const album=[...new Set([...main,...sku.flatMap(x=>x.images)])];
   if(itemHost(want.hostname))return {html:'<div></div>',album,count:album.length,sku,main}
   const blocks=new Set()
   for(const e of document.querySelectorAll('li,tr,table,[class*="price" i],[class*="range" i],[class*="tier" i],[class*="ladder" i],[class*="step" i]')){
     if(!vis(e)||e.closest('footer,nav,[class*="recommend" i]'))continue
     const s=e.innerText.trim()
     if(s.length<=1200&&/[¥￥]/.test(s)&&/件|套|个|双|条|包|米|公斤|千克|箱|盒|只|码|张|克|斤|袋|台|顶|批/.test(s))blocks.add(s)
   }
   const title=document.querySelector('h1')?.innerText||''
   if(!album.length&&!title&&!blocks.size&&!document.querySelector('[class*="price" i]'))return {}
   return {html:'<h1>'+esc(title)+'</h1>'+shop(document)+[...blocks].map(s=>'<li>'+esc(s)+'</li>').join(''),count:blocks.size,album,sku,main}
 }
 const items={}
 const selector=tb?'a[href*="item.htm"]':'a[href*="/offer/"],[data-offer-id],[data-offerid]'
 const getId=a=>tb?new URL(a.href).searchParams.get('id'):a.dataset.offerId||a.dataset.offerid||a.href?.match(/detail\.1688\.com\/offer\/(\d+)\.htm/)?.[1]
 for(const a of document.querySelectorAll(selector)){
   if(!vis(a))continue
   const id=getId(a)
   if(!/^\d+$/.test(id)||tb&&!['item.taobao.com','detail.tmall.com','detail.tmall.hk'].includes(a.hostname))continue
   let box=a
   for(let i=0;i<5;i++){
     if(/doubleCardWrapper|itemCardWrapper|offer-card|cardWrapper/i.test(box.className)||box.tagName==='LI')break
     const par=box.parentElement
     if(!par||par===document.body||[...par.querySelectorAll(selector)].some(x=>getId(x)&&getId(x)!==id))break
     box=par
   }
   const field=s=>box.querySelector(s)?.textContent.trim()||''
   const pic=box.querySelector('img[class*="mainPic" i],[class*="mainPic" i] img')||box.querySelector('img')
   const image=pic?.currentSrc||pic?.dataset.src||pic?.src||''
   const title=field('[class*="title" i],h2,h3')||a.title||pic?.alt||a.innerText
   const price=(box.innerText.match(/[¥￥]\s*([\d,]+(?:\s*\.\s*\d+)?)/)||[])[1]?.replace(/\s+/g,'')||''
   const sales=field('[class*="sales" i],[class*="deal" i],[class*="sold" i]')||box.innerText.match(/[\d,.]+万?\+?\s*人(?:付款|收货|购买)/)?.[0]||''
   const href=tb?'https://'+a.hostname+'/item.htm?id='+id:'https://detail.1688.com/offer/'+id+'.html'
   const card='<li class="doubleCardWrapper"><a href="'+href+'"><img src="'+esc(/^https?:/.test(image)?image:'')+'"><span class="title">'+esc(title?.slice(0,500))+'</span><span class="price">'+(price?'¥'+price:'')+'</span><span class="realSales">'+esc(sales.slice(0,100))+'</span></a>'+shop(box)+'</li>'
   if(!items[id]||items[id].length<card.length)items[id]=card
 }
 const els=[...document.querySelectorAll('[class*="pagin" i],[class*="pager" i],[class*="page-" i],[class*="pageNum" i],[class*="pageBar" i],.page,nav[aria-label*="page" i]')].filter(vis)
 const txt=e=>(e.innerText||'').trim()
 const t=els.map(txt).join(' ')
 const m=t.match(/(\d+)\s*[\/／]\s*(\d+)/)||text.match(/(?:^|\n)\s*(\d+)\s*[\/／]\s*(\d+)\s*(?:\n|$)/)
 const total=text.match(/共\s*(\d+)\s*页/)
 const cur=els.flatMap(e=>[e,...e.querySelectorAll('[aria-current="page"],[aria-current="true"],[class*="current" i],[class*="active" i],[class*="selected" i]')]).find(e=>vis(e)&&e.matches('[aria-current="page"],[aria-current="true"],[class*="current" i],[class*="active" i],[class*="selected" i]')&&/^\d+$/.test(txt(e)))
 const disabled=e=>!!e.closest('[disabled],[aria-disabled=true],[class*="disabled" i]')
 const buttons=els.flatMap(e=>[...e.querySelectorAll('button,a,li,[role=button],span,div')]).filter(vis)
 const next=[...document.querySelectorAll('button,a,li,[role=button],span')].find(e=>vis(e)&&[e.title,e.getAttribute('aria-label'),txt(e)].some(v=>/^(下一页|下一頁|Next(?: page)?|Trang sau)$/i.test((v||'').trim())))||
   buttons.find(e=>e.matches('[class*="next" i]')||/^[›>»]$/.test(txt(e)))
 const pager=[cur?+txt(cur):m?+m[1]:0,m?+m[2]:total?+total[1]:0,next?!disabled(next):null]
 if(task.move){
   if(!Object.keys(items).length||pager[0]&&pager[0]!==task.from)return {fail:true}
   const target=buttons.find(e=>txt(e)===String(task.n)&&!disabled(e))
   const candidate=target||next
   if(!candidate||disabled(candidate))return {fail:true}
   const button=candidate.closest('button,a,[role=button],li')||candidate
   if(button.tagName==='A'&&(button.target==='_blank'||button.origin!==u.origin||button.pathname!==u.pathname))return {fail:true}
   const dest=target?task.n:task.from+1
   button.scrollIntoView({block:'center'})
   button.click()
   return {dest}
 }
 if(Object.keys(items).length)window.scrollBy(0,innerHeight*.82)
 return {items,pager,bottom:scrollY+innerHeight>=document.documentElement.scrollHeight-8}
}
// Web bất kỳ (kind 'page'): chỉ đọc sau khi người dùng bấm biểu tượng tiện ích để cấp quyền cho đúng web đó.
function capturePage(){
 const vis=e=>e&&e.getClientRects().length&&getComputedStyle(e).visibility!=='hidden'
 const links=document.querySelectorAll('a[href]').length
 const login=/\/(login|signin|sign-in|passport)(\b|\/)/i.test(location.pathname)||links<25&&[...document.querySelectorAll('input[type=password]')].some(vis)
 const check=links<25&&[...document.querySelectorAll('iframe[src*="captcha"],iframe[src*="challenges.cloudflare"],#nocaptcha,.nc-container')].some(e=>vis(e)&&e.getBoundingClientRect().height>40)
 if(login||check||/^(just a moment|attention required)/i.test(document.title))return {gate:true}
 window.scrollBy(0,innerHeight*.9)
 const bottom=scrollY+innerHeight>=document.documentElement.scrollHeight-8
 const doc=document.documentElement.cloneNode(true)
 const live=document.querySelectorAll('img')
 doc.querySelectorAll('img').forEach((img,i)=>{const s=live[i]?.currentSrc;if(/^https?:/.test(s||''))img.setAttribute('src',s)})
 doc.querySelectorAll('script:not([type="application/ld+json"]),style,svg,iframe,input,textarea').forEach(e=>e.remove())
 return {html:'<!DOCTYPE html>'+doc.outerHTML,links,images:live.length,bottom,url:location.href,ready:document.readyState==='complete'}
}
let pendingOrigin=null
async function scanPage(task){
 const {id,url}=task,u=new URL(url),origins=[u.origin+'/*']
 if(u.protocol!=='https:'||u.port||u.username||u.password)throw Error('Link không hỗ trợ')
 try{
   while(!(await chrome.permissions.contains({origins}))){
     pendingOrigin=origins[0]
     badge('BẤM','Bấm vào đây để cho phép đọc '+u.hostname)
     if(!(await send({id,gate:true,why:'permission'})).active)return
     await sleep(1500)
   }
 }finally{pendingOrigin=null}
 const tab=await editTab(task,()=>chrome.tabs.create({url,active:true}))
 let gate=false,stable=0,last='',started=Date.now(),tries=0
 try{
   while(true){
     await sleep(900)
     if(!(await send({id,gate,why:gate?'login':''})).active)return
     const info=await chrome.tabs.get(tab.id)
     if(info.status==='loading'&&Date.now()-started<15000)continue
     let data
     try{data=(await chrome.scripting.executeScript({target:{tabId:tab.id},func:capturePage}))[0]?.result}
     catch(e){if(!info.url)data={gate:true};else if(++tries>4)throw Error('Không đọc được tab. Kiểm tra quyền tiện ích.');else continue}
     if(!data)continue
     if(data.gate){
       if(!gate){await editTab(task,()=>chrome.tabs.update(tab.id,{active:true}));badge('CHỜ','Đăng nhập hoặc xác minh trong tab vừa mở')}
       gate=true;stable=0;last='';started=Date.now();continue
     }
     if(gate){
       gate=false;started=Date.now();badge('…','Đang đọc '+u.hostname)
       const now=new URL(data.url)
       // Đăng nhập xong web hay chuyển về trang chủ: quay lại đúng link cần đọc.
       if(now.pathname!==u.pathname||now.search!==u.search){await editTab(task,()=>chrome.tabs.update(tab.id,{url}));continue}
     }
     const key=data.links+'|'+data.images
     stable=data.ready&&data.bottom&&key===last?stable+1:0;last=key
     if(stable>=3||Date.now()-started>45000){
       if(new TextEncoder().encode(JSON.stringify(data.html)).length>7500000)throw Error('Trang quá lớn, chưa đọc được.')
       await send({id,html:data.html,url:data.url})
       return
     }
   }
 }finally{if(!gate)await chrome.tabs.remove(tab.id).catch(()=>{})}
}
let previous=null
async function scan(task){
 const {id,kind,url}=task
 if(kind==='page')return scanPage(task)
 const u=new URL(url)
 if(u.protocol!=='https:'||u.port||u.username||u.password||!(kind==='detail'&&['item.taobao.com','detail.tmall.com','detail.tmall.hk'].includes(u.hostname)&&u.pathname==='/item.htm'&&/^\?id=\d+$/.test(u.search)||u.hostname==='s.taobao.com'&&/^\/search\/?$/.test(u.pathname)||u.hostname==='s.1688.com'&&u.pathname==='/selloffer/offer_search.htm'||u.hostname==='detail.1688.com'&&/^\/offer\/\d+\.html$/.test(u.pathname)||/^[a-z0-9-]+\.1688\.com$/.test(u.hostname)&&/^\/page\/offerlist[\w.-]*\.html?\/?$/.test(u.pathname)))throw Error('Link không hỗ trợ')
 let reuse=null,keep=false,via='URL',from=0,transition=null,usedFirst=false
 if(kind!=='detail'&&previous?.batch===task.batch&&previous&&previous.n+1===task.n){
   const info=await chrome.tabs.get(previous.tab.id).catch(()=>null)
   if(info?.url===previous.url)reuse=previous
 }
 if(kind!=='detail')previous=null
 const tab=reuse?reuse.tab:await editTab(task,()=>chrome.tabs.create({url,active:true}))
 if(reuse){from=reuse.n;await editTab(task,()=>chrome.tabs.update(tab.id,{active:true}))}
 let skuAlbums=new Map(),baseline=null,baseGallery=null;
 let skuDone=new Set(),skuKnown=new Map(),albumAll=new Map(),activeSku=null,detailEnd=Date.now()+1100000
 let pageAt=0
 const execute=async arg=>(await chrome.scripting.executeScript({target:{tabId:tab.id},func:readPage,args:[arg]}))[0]?.result
 let gate=false, stable=0, items={}, started=Date.now(), last='',tries=0
 try{
   while(true){
     await sleep(850)
     if(!(await send({id,gate,progress:kind==='detail'?skuDone.size+'/'+skuKnown.size+' lựa chọn đã xử lý':'Đọc danh sách trang '+task.n})).active)return
     const info=await chrome.tabs.get(tab.id)
     if(info.status==='loading'&&Date.now()-started<10000)continue
     let data
     try{data=(await chrome.scripting.executeScript({target:{tabId:tab.id},func:readPage,args:[task]}))[0]?.result}
     catch(e){if(!info.url)data={gate:true};else if(++tries>4)throw Error('Không đọc được tab. Kiểm tra quyền tiện ích.');else continue}
     if(data?.gate||data?.wrong){
       if(!gate){await editTab(task,()=>chrome.tabs.update(tab.id,{active:true}));badge('CHỜ','Hoàn tất đăng nhập hoặc xác minh và trở về đúng trang')}
       gate=true;stable=0;items={};started=Date.now();detailEnd=Date.now()+1100000;continue
     }
     if(!data)continue
     gate=false
     badge(String(task.n),'Đang đọc trang '+task.n)
     if(kind==='detail'){
       if(!data.html&&Date.now()-started>18000)throw Error('Trang chi tiết chưa tải được.')
       if(!data.html||(!data.count||!data.album?.length)&&Date.now()-started<6500)continue
       const snapshot=data.html+JSON.stringify(data.album);stable=snapshot===last?stable+1:0;last=snapshot
       if(Date.now()>detailEnd)throw Error('Đọc lựa chọn sản phẩm quá thời gian. Chưa xác nhận đủ ảnh.');
       for(const link of data.album||[])albumAll.set(link.replace(/(\.(?:jpg|png|webp|jpeg))_.+$/i,'$1'),link);
       for(const choice of data.sku||[])skuKnown.set(choice.key,choice);
       if(stable>=2){
         if(baseline===null)baseline=JSON.stringify(data.main||[]);
         if(baseGallery===null)baseGallery=data.main||[];
         if(activeSku){
           const choice=skuKnown.get(activeSku);
           const gallery=data.main||[];
           // Unchanged shared galleries cannot be attributed to this SKU.
           const changed=JSON.stringify(gallery)!==baseline;
           const images=[...new Set([...(choice.images||[]),...(changed?gallery:[])])];
           skuAlbums.set(activeSku,{key:activeSku,label:choice.label,album:images,mainChanged:changed,
             status:changed?'ALBUM ĐÃ ĐỔI':'ẢNH LỰA CHỌN; ALBUM CHUNG CHƯA XÁC NHẬN'});
           skuDone.add(activeSku);activeSku=null;
         }
         const next=[...skuKnown.keys()].find(key=>!skuDone.has(key));
         if(next){
           const click=await execute({...task,skuClick:next});
           if(click?.gate||click?.wrong){gate=true;continue}
           if(!click?.skuClicked){
             const choice=skuKnown.get(next);
             skuAlbums.set(next,{key:next,label:choice.label,album:choice.images||[],status:'CHƯA ĐỌC ALBUM: lựa chọn vô hiệu hóa hoặc không tìm thấy'});
             skuDone.add(next);stable=0;last='';continue;
           }
           activeSku=next;stable=0;last='';await sleep(1600);continue
         }
         await send({id,html:data.html,album:[...albumAll.values()],skuAlbums:[...skuAlbums.values()],sharedAlbum:baseGallery||[],coverage:{found:skuKnown.size,read:skuDone.size,withImages:[...skuAlbums.values()].filter(x=>x.album.length).length,unconfirmed:[...skuAlbums.values()].filter(x=>!x.mainChanged).length}});
         return
       }
     }else{
       if(!data.items)continue
       const pos=data.pager[0]
       if(pageAt&&pos&&pageAt!==pos){items={};stable=0}
       if(pos)pageAt=pos
       // A delayed SPA can show the previous cards while switching pages.
       if(transition){
         const visible=Object.keys(data.items)
         const fresh=visible.filter(x=>!transition.old.has(x)).length
         if(!fresh||fresh<Math.min(visible.length,transition.old.size)*.25||pos&&pos!==transition.dest){
           items={};stable=0
           if(Date.now()-started>22000)throw Error('Trang '+transition.dest+' chưa đổi danh sách hoặc vẫn ở trang '+(pos||'?')+'. Chưa lưu.')
           continue
         }
         // Discard transitional snapshots, including old cards present in both renders.
         items={}
       }
       const old=transition?transition.count||0:Object.keys(items).length
       Object.assign(items,data.items)
       const count=Object.keys(items).length
       if(transition)transition.count=count
       stable=data.bottom&&count&&old===count?stable+1:0
       if(stable>=3){
         const ids=Object.keys(items)
         const reset=()=>{items={};stable=0;pageAt=0;started=Date.now()}
         if(transition){
           const changed=ids.filter(x=>!transition.old.has(x)).length
           if(!changed||changed<Math.min(ids.length,transition.old.size)*.25||pos&&pos!==transition.dest){
             if(Date.now()-started>22000)throw Error('Trang '+transition.dest+' chưa đổi đủ sản phẩm hoặc vẫn hiển thị trang '+(pos||'?')+'. Chưa lưu trang này.')
             items={};stable=0;pageAt=0
             continue
           }
           from=transition.dest;transition=null;via='Nút chuyển trang + ID mới'
         }else if(pos){from=pos}
         if(!from&&task.n>1&&!usedFirst){
           const first=new URL(url)
           for(const k of ['page','beginPage','pageNum'])if(first.searchParams.has(k))first.searchParams.set(k,'1')
           usedFirst=true;reset()
           await editTab(task,()=>chrome.tabs.update(tab.id,{url:first.href}))
           continue
         }
         if(!from)from=1
         if(from!==task.n){
           if(from>task.n)throw Error('Yêu cầu trang '+task.n+' nhưng trang đang hiển thị '+from)
           let moved
           try{moved=await execute({...task,move:true,from})}
           catch(e){moved={dest:from+1}}
           if(moved?.gate){gate=true;reset();continue}
           if(!moved?.dest){
             if(reuse&&!usedFirst&&via==='URL'){
               reuse=null;from=0;reset()
               await editTab(task,()=>chrome.tabs.update(tab.id,{url}));continue
             }
             throw Error('Đang ở trang '+from+', không thấy nút sang trang '+task.n+'. Gửi ảnh thanh phân trang.')
           }
           transition={old:new Set(ids),dest:moved.dest}
           reset();continue
         }
         if(reuse&&ids.every(x=>reuse.ids.has(x)))throw Error('Trang '+task.n+' còn trùng toàn bộ ID trang trước.')
         data.pager[0]=from
         const ack=await send({id,html:Object.values(items).join(''),pager:data.pager,via})
         if(ack.active&&task.batch&&(!task.endPage||task.n<task.endPage)&&(data.pager[1]?task.n<data.pager[1]:data.pager[2]===true||task.endPage)){
           previous={tab,n:task.n,batch:task.batch,url:info.url,ids:new Set(ids)}
           keep=true
         }
         return
       }
       if(!count&&Date.now()-started>35000)throw Error('Chưa thấy sản phẩm trên trang '+task.n)
     }
   }
 }finally{
   const cur=await chrome.tabs.get(tab.id).catch(()=>null)
   if(!keep&&cur?.url&&new URL(cur.url).origin===u.origin&&new URL(cur.url).pathname===u.pathname&&!gate)await chrome.tabs.remove(tab.id).catch(()=>{})
 }
}
let running=false
async function poll(){
 if(running)return
 running=true
 try{
   let idle=0
   while(idle<8){
     const task=await send()
     if(!task.id){
       badge('OK','Đã kết nối worker 5.8.0')
       if(++idle<8)await sleep(1300)
       continue
     }
     idle=0
     try{await scan(task)}catch(e){await send({id:task.id,error:e.message});badge('LỖI',e.message)}
   }
 }catch(e){badge('OFF','Chưa kết nối worker. Kiểm tra start_worker.bat và pair.js')}
 finally{running=false}
}
function init(){chrome.alarms.create('worker52',{periodInMinutes:.5});poll()}
chrome.runtime.onInstalled.addListener(init)
chrome.runtime.onStartup.addListener(init)
chrome.alarms.onAlarm.addListener(poll)
chrome.action.onClicked.addListener(()=>{
 // permissions.request phải gọi ngay trong cú bấm, không được await trước đó.
 if(pendingOrigin)chrome.permissions.request({origins:[pendingOrigin]}).catch(e=>badge('LỖI',e.message))
 poll()
})
