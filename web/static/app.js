'use strict';
const $=id=>document.getElementById(id);
const page=document.body.dataset.page;
const locale=document.documentElement.lang;
const translations=JSON.parse($('translations').textContent);
const t=source=>Object.hasOwn(translations,source)?translations[source]:source;
const on=(id,event,action)=>{if($(id))$(id).addEventListener(event,action);};
on('language','change',()=>{
 const language=$('language').value;
 document.cookie=language==='auto'?'printserver_lang=; Path=/; Max-Age=0; SameSite=Lax':
  'printserver_lang='+language+'; Path=/; Max-Age=31536000; SameSite=Lax';
 location.reload();
});
const text=(id,value)=>{if($(id))$(id).textContent=value;};
const show=(id,visible)=>{if($(id))$(id).hidden=!visible;};
const read=(storage,key,fallback)=>{try{return JSON.parse(storage.getItem(key))??fallback;}catch(_){return fallback;}};
const write=(storage,key,value)=>{try{storage.setItem(key,JSON.stringify(value));}catch(_){}};
const pageLoads=new AbortController();
let leavingPage=false;
const aborted=error=>error?.name==='AbortError'||leavingPage;
function linkedController(parent=pageLoads.signal){
 const controller=new AbortController();const abort=()=>controller.abort();
 if(parent.aborted)abort();else parent.addEventListener('abort',abort,{once:true});
 controller.signal.addEventListener('abort',()=>parent.removeEventListener('abort',abort),{once:true});
 return controller;
}
function cancelPageLoads(){leavingPage=true;pageLoads.abort();}
window.addEventListener('pagehide',cancelPageLoads);
window.addEventListener('pageshow',event=>{if(event.persisted&&leavingPage)location.reload();});
document.addEventListener('click',event=>{
 const link=event.target.closest('a[href]');
 if(!link||event.defaultPrevented||event.button!==0||event.ctrlKey||event.metaKey||event.shiftKey||event.altKey||link.hasAttribute('download')||link.target==='_blank')return;
 const target=new URL(link.href,location.href);
 if(target.origin===location.origin&&(target.pathname!==location.pathname||target.search!==location.search))cancelPageLoads();
});
function pause(ms,signal){return new Promise((resolve,reject)=>{
 if(signal.aborted){reject(new DOMException('Aborted','AbortError'));return;}
 const abort=()=>{clearTimeout(timer);reject(new DOMException('Aborted','AbortError'));};
 const timer=setTimeout(()=>{signal.removeEventListener('abort',abort);resolve();},ms);
 signal.addEventListener('abort',abort,{once:true});
});}
const previewQueue=[];
let activePreviews=0;
function pumpPreviews(){
 while(activePreviews<2&&previewQueue.length){
  const task=previewQueue.shift();
  if(task.signal.aborted){task.reject(new DOMException('Aborted','AbortError'));continue;}
  activePreviews++;
  (async()=>{
   try{while(true){
    const response=await fetch(task.url,{signal:task.signal,cache:'no-cache'});
    if(response.status===202){await pause(700,task.signal);continue;}
    if(!response.ok){const error=await response.json();throw Error(t(error.error)+(error.details?'\n'+error.details:''));}
    const result=task.json?await response.json():await response.blob();
    task.resolve(result);break;
   }}catch(error){task.reject(error);}finally{activePreviews--;pumpPreviews();}
  })();
 }
}
function previewRequest(url,signal,{json=false,priority=false}={}){
 return new Promise((resolve,reject)=>{const task={url,signal,json,resolve,reject};if(priority)previewQueue.unshift(task);else previewQueue.push(task);pumpPreviews();});
}
let csrf='',state={},profiles=[],scannerModel='',guestSession='',monitoring=false;
let notifications=read(localStorage,'printserver-notifications-v1',[]);
if(!Array.isArray(notifications))notifications=[];
let notificationContext='';try{notificationContext=localStorage.getItem('printserver-notification-context')||'';}catch(_){}
function renderNotifications(){
 const count=notifications.filter(n=>!n.read).length;text('notificationsCount',count);show('notificationsCount',count>0);$('notificationsList').replaceChildren();
 if(!notifications.length){text('notificationsList',t('Уведомлений пока нет.'));return;}
 for(const n of notifications){const row=document.createElement('article');row.className='notification-item'+(n.error?' error':'')+(!n.read?' unread':'');const time=document.createElement('time');time.textContent=new Date(n.time).toLocaleString(locale);const body=document.createElement('p');body.textContent=n.text;row.append(time,body);$('notificationsList').append(row);}
}
function saveNotifications(){write(localStorage,'printserver-notifications-v1',notifications);renderNotifications();}
function message(value,error=false){
 if(!value)return;const n={text:String(value),error,time:Date.now(),read:!$('notificationsPanel').hidden&&document.visibilityState==='visible'};notifications.unshift(n);notifications=notifications.slice(0,100);saveNotifications();
 const toast=document.createElement('div');toast.className='toast'+(error?' error':'');toast.setAttribute('role',error?'alert':'status');const body=document.createElement('span');body.textContent=n.text;const close=document.createElement('button');close.type='button';close.className='toast-close';close.textContent='×';close.setAttribute('aria-label',t('Закрыть уведомление'));close.onclick=()=>toast.remove();toast.append(body,close);$('toastStack').append(toast);while($('toastStack').children.length>4)$('toastStack').firstChild.remove();setTimeout(()=>toast.remove(),error?10000:6000);
}
on('notificationsToggle','click',()=>{const open=$('notificationsPanel').hidden;show('notificationsPanel',open);$('notificationsToggle').setAttribute('aria-expanded',String(open));if(open){notifications.forEach(n=>n.read=true);saveNotifications();}});
on('notificationsClose','click',()=>{show('notificationsPanel',false);$('notificationsToggle').setAttribute('aria-expanded','false');});
on('notificationsRead','click',()=>{notifications.forEach(n=>n.read=true);saveNotifications();});on('notificationsClear','click',()=>{notifications=[];saveNotifications();});
document.addEventListener('keydown',e=>{if(e.key==='Escape')$('notificationsClose').click();});renderNotifications();
async function api(path,options={}){
 const headers={'X-CSRF-Token':csrf,...options.headers};if(options.json!==undefined){headers['Content-Type']='application/json';options.body=JSON.stringify(options.json);delete options.json;}
 const response=await fetch(path,{signal:pageLoads.signal,...options,headers,cache:'no-store'});let data;try{data=await response.json();}catch(error){if(aborted(error))throw error;throw Error(t('Устройство временно недоступно'));}
 if(!response.ok){const error=Error(t(data.error||response.statusText)+(data.details?'\n'+data.details:''));error.status=response.status;if(response.status===403&&path.startsWith('/api/admin/')&&page.startsWith('admin-')&&page!=='admin-login'&&!uploadXHR)location.reload();throw error;}
 return data;
}
const safe=action=>async e=>{e?.preventDefault();try{await action(e);}catch(error){if(!aborted(error))message(error.message,true);}};
function options(id,values,label=x=>x){$(id).replaceChildren(...values.map(value=>{const option=document.createElement('option');option.value=String(value);option.textContent=label(value);return option;}));}
const bytes=value=>value<1024**2?(value/1024).toFixed(1)+t(' КиБ'):(value/1024**2).toFixed(1)+t(' МиБ');
const date=value=>new Date(value*1000).toLocaleString(locale);
function scanKey(){return 'printserver-scan-options-v1:'+guestSession;}
function scanPrefs(){return read(localStorage,scanKey(),{});}
function rememberScan(){
 const p=profiles[Number($('profile')?.value)];if(!p||!guestSession)return;const saved=scanPrefs();const model=saved[scannerModel]||{profiles:{}};model.selected=p.id;model.profiles[String(p.id)]={mode:$('mode').value,format:$('format').value,resolution:$('resolution').value,x:Number($('dpiX').value),y:Number($('dpiY').value)};saved[scannerModel]=model;write(localStorage,scanKey(),saved);
}
function validRange(value,r){return Number.isInteger(value)&&value>=r.Min&&value<=r.Max&&(value-r.Min)%(r.Step||1)===0;}
function profileChanged(){
 const p=profiles[Number($('profile').value)];if(!p)return;
 const modeLabels={RGB24:t('Цветная'),Grayscale8:t('Оттенки серого'),BlackAndWhite1:t('Чёрно-белая')};
 options('mode',p.modes,value=>modeLabels[value]||value);options('format',p.formats);const resolutions=p.resolutions.map(r=>r.join('x'));if(p.ranges.length)resolutions.push('custom');options('resolution',resolutions,r=>r==='custom'?t('Задать из диапазона'):r.replace('x',' × ')+' dpi');
 const preferred=p.resolutions.find(r=>r[0]===300&&r[1]===300);if(preferred)$('resolution').value=preferred.join('x');if(p.formats.includes('image/jpeg'))$('format').value='image/jpeg';
 text('ranges',p.ranges.map(r=>`X: ${r[0].Min}–${r[0].Max}, ${t('шаг')} ${r[0].Step}; Y: ${r[1].Min}–${r[1].Max}, ${t('шаг')} ${r[1].Step} dpi`).join(' / '));if(p.ranges.length){$('dpiX').value=p.ranges[0][0].Min;$('dpiY').value=p.ranges[0][1].Min;}
 const saved=scanPrefs()[scannerModel]?.profiles?.[String(p.id)];if(saved){if(p.modes.includes(saved.mode))$('mode').value=saved.mode;if(p.formats.includes(saved.format))$('format').value=saved.format;if(resolutions.includes(saved.resolution))$('resolution').value=saved.resolution;if(p.ranges.some(r=>validRange(saved.x,r[0])&&validRange(saved.y,r[1]))){$('dpiX').value=saved.x;$('dpiY').value=saved.y;}}
 show('customResolution',$('resolution').value==='custom');rememberScan();
}
async function loadScanner(){
 if(!$('scanForm'))return;$('scanButton').disabled=true;$('previewButton').disabled=true;
 try{const caps=await api('/api/capabilities');const sources={Platen:t('Планшет'),Feeder:t('Автоподатчик')};profiles=caps.profiles;scannerModel=caps.model;text('model',caps.model);options('profile',profiles.map((p,i)=>i),i=>`${sources[profiles[i].source]||profiles[i].source} · ${t('профиль')} ${i+1}`);const selected=scanPrefs()[scannerModel]?.selected;const index=profiles.findIndex(p=>p.id===selected);if(index>=0)$('profile').value=String(index);profileChanged();$('scanButton').disabled=!profiles.length;$('previewButton').disabled=!profiles.length;}
 catch(error){text('model',t('Сканер недоступен: ')+error.message);}
}
on('profile','change',profileChanged);on('resolution','change',()=>{show('customResolution',$('resolution').value==='custom');rememberScan();});for(const id of ['mode','format','dpiX','dpiY'])on(id,'change',rememberScan);on('refresh','click',safe(loadScanner));
function scanResult(file){
 if(!$('preview'))return;const url='/api/scans/'+encodeURIComponent(file);$('download').href=url;$('download').download=file;text('download',t('Скачать ')+file);show('download',true);$('preview').replaceChildren();
 const open=document.createElement('button');open.type='button';open.className='quiet';open.textContent=t('Открыть');open.onclick=()=>viewScan({name:file});
 const img=document.createElement('img');img.alt=t('Скан');
 previewRequest(url+'/pages/1',pageLoads.signal,{priority:true}).then(blob=>{const object=URL.createObjectURL(blob);img.onload=()=>URL.revokeObjectURL(object);img.src=object;}).catch(error=>{if(!aborted(error)){img.remove();message(error.message,true);}});
 $('preview').append(open,img);
}
async function monitor(job){
 if(monitoring)return;monitoring=true;write(sessionStorage,'printserver-job-v2',{id:job.id,kind:job.kind,owner:guestSession});show('taskPanel',true);$('taskLink').href=job.kind==='pdf'?(adminExplorer?'/admin/scans':'/scans'):job.kind==='scan'?'/scan':'/print';$('taskLink').removeAttribute('download');text('taskLink',t('Открыть задание'));text('jobState',job.kind==='pdf'?t('Сборка PDF…'):job.kind==='scan'?t('Сканирование…'):job.kind==='print'?t('Подготовка и печать…'):t('Выполнение задания…'));
 try{while(job.status==='running'){await new Promise(r=>setTimeout(r,1500));job=await api('/api/jobs/'+job.id);}sessionStorage.removeItem('printserver-job-v2');if(job.status==='error')throw Error(t(job.error)+(job.details?'\n'+job.details:''));text('jobState',job.kind==='scan'?t('Скан готов'):job.kind==='print'?t('МФУ приняло задание печати'):t('Задание выполнено'));if(job.kind==='pdf'){
  if(job.file){
   text('jobState',t('PDF сохранён на принт-сервере'));
   if($('explorer'))await loadExplorer();
  }else if(job.download){
   text('jobState',t('PDF готов к скачиванию'));
   $('taskLink').href='/api/scans/pdf/'+encodeURIComponent(job.download);
   $('taskLink').setAttribute('download','');
   text('taskLink',t('Скачать PDF'));
   $('taskLink').click();
  }
 }else if(job.file){scanResult(job.file);message(job.preview?t('Предпросмотр готов к скачиванию'):t('Полный файл скана готов к скачиванию'));}if(job.hex!==undefined)text('ippResponse',`HTTP ${job.http_status}\n${job.hex}`);return job;}
 catch(error){if(!aborted(error)){sessionStorage.removeItem('printserver-job-v2');text('jobState',t('Ошибка задания: ')+error.message);}throw error;}finally{monitoring=false;}
}
async function scan(preview){
 const p=profiles[Number($('profile').value)];if(!p)throw Error(t('Сначала найдите сканер'));rememberScan();const [x,y]=$('resolution').value==='custom'?[Number($('dpiX').value),Number($('dpiY').value)]:$('resolution').value.split('x').map(Number);$('scanButton').disabled=true;$('previewButton').disabled=true;
 try{await monitor(await api('/api/scan',{method:'POST',json:{profile:p.id,mode:$('mode').value,format:$('format').value,x,y,preview}}));}finally{$('scanButton').disabled=false;$('previewButton').disabled=false;}
}
on('scanForm','submit',safe(()=>scan(false)));on('previewButton','click',safe(()=>scan(true)));
async function loadPrinter(){
 if(!$('printForm'))return;$('printSubmit').disabled=true;
 try{const p=await api('/api/printer');text('printerModel',p.model+(p.accepting?t(' · готов'):t(' · не принимает задания')));const o=p.options;const copies=Number($('printCopies').value)||1;$('printCopies').min=String(o.copies_min);$('printCopies').max=String(o.copies_max);$('printCopies').value=String(Math.min(o.copies_max,Math.max(o.copies_min,copies)));$('printCopies').disabled=o.copies_min===o.copies_max;
 const labels={3:t('Черновое'),4:t('Обычное'),5:t('Высокое'),auto:t('Автоматически'),color:t('Цветная'),monochrome:t('Чёрно-белая'),'auto-monochrome':t('Автоматически, чёрно-белая'),'bi-level':t('Чёрно-белая без полутонов'),'one-sided':t('Односторонняя'),'two-sided-long-edge':t('Двусторонняя · длинный край'),'two-sided-short-edge':t('Двусторонняя · короткий край')};
 for(const [id,values,selected] of [['printQuality',o.qualities,o.quality_default],['printColor',o.color_modes,o.color_default],['printSides',o.sides,o.sides_default]]){const previous=$(id).value;show(id+'Field',values.length>0);options(id,values,v=>labels[v]||String(v));if(values.map(String).includes(previous))$(id).value=previous;else if(values.includes(selected))$(id).value=String(selected);$(id).disabled=values.length<2;}
 text('printOptionsHint',t('Показаны только режимы подключённого принтера.'));$('printSubmit').disabled=!p.accepting;
 }catch(error){text('printerModel',error.message);text('printOptionsHint',t('Проверьте подключение принтера.'));}
}
on('printRefresh','click',safe(loadPrinter));
on('printForm','submit',safe(async()=>{const file=$('printFile').files[0];if(!file)return;const params=new URLSearchParams({copies:$('printCopies').value});for(const [key,id] of [['quality','printQuality'],['color','printColor'],['sides','printSides']])if($(id).value)params.set(key,$(id).value);$('printSubmit').disabled=true;try{await monitor(await api('/api/print?'+params,{method:'POST',headers:{'Content-Type':'application/pdf','X-Filename':encodeURIComponent(file.name)},body:file}));message(t('МФУ приняло задание печати'));}finally{await loadPrinter();}}));
if($('printerLink'))$('printerLink').href='http://'+(location.hostname.includes(':')?'['+location.hostname+']':location.hostname)+':60000/';
let viewerDocument=null,viewerRequest=0,viewerObjectURL='',viewerController=linkedController(),viewerPageController=null;
let viewerOrder=[],viewerFiles=[],viewerIndex=0,viewerAdmin=false;
function clearViewer(){
 if(viewerObjectURL)URL.revokeObjectURL(viewerObjectURL);
 viewerObjectURL='';$('viewerContent').replaceChildren();
}
async function showViewerPage(page){
 const doc=viewerDocument;if(!doc||page<1||page>doc.pages)return;
 viewerPageController?.abort();viewerPageController=linkedController(viewerController.signal);
 const signal=viewerPageController.signal;
 doc.page=page;const request=++viewerRequest;
 clearViewer();text('viewerContent',t('Загрузка страницы…'));
 $('viewerPrev').disabled=true;$('viewerNext').disabled=true;
 text('viewerPage',`${page} / ${doc.pages}`);
 try{
  const blob=await previewRequest(doc.url+'/pages/'+page,signal,{priority:true});if(request!==viewerRequest)return;
  viewerObjectURL=URL.createObjectURL(blob);
  const img=document.createElement('img');img.src=viewerObjectURL;img.alt=doc.name;
  img.onerror=()=>{if(request===viewerRequest){const error=t('Не удалось открыть страницу');text('viewerContent',error);message(error,true);}};
  $('viewerContent').replaceChildren(img);
 }catch(error){if(request===viewerRequest&&!aborted(error)){text('viewerContent',error.message);message(error.message,true);}}
 finally{if(request===viewerRequest){$('viewerPrev').disabled=page===1;$('viewerNext').disabled=page>=doc.pages;}}
}
async function viewScan(file,admin=false){
 viewerController.abort();viewerController=linkedController();
 const signal=viewerController.signal;
 viewerFiles=viewerOrder.some(item=>item.name===file.name)?viewerOrder:[file];
 viewerIndex=viewerFiles.findIndex(item=>item.name===file.name);viewerAdmin=admin;
 $('viewerFilePrev').disabled=viewerIndex<=0;$('viewerFileNext').disabled=viewerIndex>=viewerFiles.length-1;
 text('viewerFilePosition',`${viewerIndex+1} / ${viewerFiles.length}`);
 show('viewerFileNav',viewerFiles.length>1);
 const url=(admin?'/api/admin/scans/':'/api/scans/')+encodeURIComponent(file.name);
 const request=++viewerRequest;viewerDocument=null;clearViewer();
 text('viewerTitle',file.name);text('viewerContent',t('Загрузка страницы…'));
 $('viewerDownload').href=url;$('viewerDownload').download=file.name;
 $('viewerOriginal').href=url+'?inline=1';show('viewerPager',false);
 if(!$('scanViewer').open)$('scanViewer').showModal();
 try{
  const info=await previewRequest(url+'/document',signal,{json:true,priority:true});if(request!==viewerRequest)return;
  viewerDocument={url,name:file.name,pages:info.pages,page:1};
  show('viewerPager',info.pages>1);await showViewerPage(1);
 }catch(error){if(request===viewerRequest&&!aborted(error)){text('viewerContent',error.message);message(error.message,true);}}
}
function adjacentScan(step){const file=viewerFiles[viewerIndex+step];if(file)viewScan(file,viewerAdmin);}
on('viewerFilePrev','click',()=>adjacentScan(-1));
on('viewerFileNext','click',()=>adjacentScan(1));
document.addEventListener('keydown',event=>{if(!$('scanViewer').open||['INPUT','SELECT','TEXTAREA'].includes(event.target.tagName))return;if(event.key==='ArrowLeft'){event.preventDefault();adjacentScan(-1);}if(event.key==='ArrowRight'){event.preventDefault();adjacentScan(1);}});
on('viewerPrev','click',()=>showViewerPage(viewerDocument.page-1));
on('viewerNext','click',()=>showViewerPage(viewerDocument.page+1));
on('viewerClose','click',()=>$('scanViewer').close());
on('scanViewer','close',()=>{viewerController.abort();++viewerRequest;viewerDocument=null;clearViewer();});
function fileActions(file,admin,refresh){
 const box=document.createElement('div');box.className='file-actions';
 const transfer=document.createElement('div');transfer.className='file-transfer';
 const manage=document.createElement('div');manage.className='file-manage';
 const open=document.createElement('button');open.type='button';open.className='quiet';open.textContent=t('Открыть');open.onclick=()=>viewScan(file,admin);
 const download=document.createElement('a');download.href=(admin?'/api/admin/scans/':'/api/scans/')+encodeURIComponent(file.name);download.download=file.name;download.textContent=t('Скачать');
 const remove=document.createElement('button');remove.type='button';remove.className='quiet';remove.textContent=t('Удалить');remove.onclick=safe(async()=>{if(confirm(t('Удалить ')+file.name+'?')){await api(download.getAttribute('href'),{method:'DELETE'});await refresh();}});
 transfer.append(scanCheckbox(file),download);manage.append(open,remove);box.append(transfer,manage);return box;
}
let guestRecords=[];
function renderGuests(){
 const query=($('guestSearch').value||'').trim().toLocaleLowerCase();const found=guestRecords.filter(g=>(g.name+' '+g.address).toLocaleLowerCase().includes(query));text('guestCount',guestRecords.length);text('guestVisible',query?t(' · найдено ')+found.length:'');$('guestSessions').replaceChildren();if(!found.length){text('guestSessions',query?t('По вашему запросу сеансов нет.'):t('Действующих гостевых сеансов пока нет.'));return;}
 for(const g of found){const card=document.createElement('article');card.className='session-card';const title=document.createElement('h3');title.textContent=g.name;const ip=document.createElement('p');ip.className='ip-address';ip.textContent=g.address||t('IP не определён');const times=document.createElement('dl');for(const [label,value] of [[t('Создан'),date(g.created)],[t('До'),g.expires?date(g.expires):t('Ручного завершения')]]){const dt=document.createElement('dt');dt.textContent=label;const dd=document.createElement('dd');dd.textContent=value;times.append(dt,dd);}const end=document.createElement('button');end.type='button';end.className='quiet';end.textContent=t('Завершить сеанс');end.onclick=safe(async()=>{end.disabled=true;try{await api('/api/admin/guests/'+encodeURIComponent(g.id)+'/end',{method:'POST',json:{}});message(t('Гостевой сеанс завершён'));await loadGuests();}finally{end.disabled=false;}});card.append(title,ip,times,end);$('guestSessions').append(card);}
}
async function loadGuests(){const data=await api('/api/admin/guests');guestRecords=data.sessions;if($('guestLifetime')&&document.activeElement!==$('guestLifetime'))$('guestLifetime').value=String(data.guest_ttl_seconds/60);if($('guestSessions'))renderGuests();return data;}
on('guestSearch','input',renderGuests);on('refreshGuests','click',safe(loadGuests));on('guestPolicyForm','submit',safe(async()=>{const minutes=Number($('guestLifetime').value);await api('/api/admin/settings',{method:'POST',json:{guest_ttl_seconds:minutes*60}});message(minutes?t('Срок гостевого сеанса: ')+minutes+t(' мин.'):t('Гостевые сеансы завершаются вручную'));await loadGuests();}));
const adminExplorer=page==='admin-scans';
const selectedScans=new Set();
let pdfBusy=false;
let explorerFiles=[],explorerPage=0;
let explorerController=linkedController();
const thumbnailObjects=new Map();
pageLoads.signal.addEventListener('abort',()=>{for(const object of thumbnailObjects.values())URL.revokeObjectURL(object);thumbnailObjects.clear();});
const explorerKey=adminExplorer?'printserver-explorer-view':'printserver-session-view';
let explorerView=read(localStorage,explorerKey,'rows');
if(!['rows','icons','table'].includes(explorerView))explorerView='rows';

function previewButton(file,admin){
 const button=document.createElement('button');
 button.type='button';
 button.className='file-glyph';
 button.setAttribute('aria-label',t('Открыть ')+file.name);
 button.onclick=()=>viewScan(file,admin);
 const img=document.createElement('img');
 img.alt='';
 img.onerror=()=>{button.classList.remove('has-preview');button.textContent=file.type;};
 const url=(admin?'/api/admin/scans/':'/api/scans/')+encodeURIComponent(file.name)+'/thumbnail?v='+encodeURIComponent(file.modified+'-'+file.bytes);
 if(thumbnailObjects.has(url))img.src=thumbnailObjects.get(url);
 else previewRequest(url,explorerController.signal).then(blob=>{
  if(explorerController.signal.aborted||!img.isConnected)return;
  const object=URL.createObjectURL(blob);thumbnailObjects.set(url,object);img.src=object;
  if(thumbnailObjects.size>96){const first=thumbnailObjects.keys().next().value;URL.revokeObjectURL(thumbnailObjects.get(first));thumbnailObjects.delete(first);}
 }).catch(error=>{if(!aborted(error)){button.classList.remove('has-preview');button.textContent=file.type;}});
 button.classList.add('has-preview');
 button.append(img);
 return button;
}

function renderPdfSelection(){
 if(!$('pdfSelection'))return;
 $('pdfSelection').replaceChildren(...Array.from(selectedScans,name=>{
  const item=document.createElement('li');
  item.textContent=name;
  return item;
 }));
 for(const id of ['pdfDownload','pdfSave','pdfClear'])$(id).disabled=pdfBusy||!selectedScans.size;
}

function scanCheckbox(file){
 const label=document.createElement('label');
 label.className='pdf-checkbox';
 const input=document.createElement('input');
 input.type='checkbox';
 input.checked=selectedScans.has(file.name);
 input.setAttribute('aria-label',t('Добавить в PDF ')+file.name);
 input.onchange=()=>{
  if(input.checked&&selectedScans.size>=100){
   input.checked=false;
   message(t('Можно выбрать до 100 файлов.'),true);
   return;
  }
  if(input.checked){selectedScans.add(file.name);$('pdfBuilder').open=true;}
  else selectedScans.delete(file.name);
  renderPdfSelection();
 };
 label.append(input,t('В PDF'));
 return label;
}

function renderExplorer(){
 explorerController.abort();explorerController=linkedController();
 const query=$('explorerSearch').value.trim().toLocaleLowerCase();
 const found=explorerFiles.filter(file=>file.name.toLocaleLowerCase().includes(query));
 const sort=$('explorerSort').value;
 found.sort((a,b)=>sort==='name'?a.name.localeCompare(b.name,locale,{numeric:true}):
  sort==='size'?b.bytes-a.bytes:sort==='oldest'?a.created-b.created:b.created-a.created);
 viewerOrder=found.slice();
 const limit=24;
 explorerPage=Math.min(explorerPage,Math.max(0,Math.ceil(found.length/limit)-1));
 const current=found.slice(explorerPage*limit,(explorerPage+1)*limit);
 text('explorerCount',explorerFiles.length+t(' файлов · ')+bytes(explorerFiles.reduce((sum,file)=>sum+file.bytes,0)));
 const root=$('explorer');
 root.replaceChildren();
 root.className='explorer '+explorerView;
 for(const [id,view] of [['viewRows','rows'],['viewIcons','icons'],['viewTable','table']])
  $(id).setAttribute('aria-pressed',String(view===explorerView));
 if(!found.length)text('explorer',query?t('Файлы не найдены.'):adminExplorer||$('scanScope').value==='archive'?t('Архив пока пуст.'):t('В этом сеансе ещё нет сканов.'));
 let body;
 if(explorerView==='table'&&current.length){
  const table=document.createElement('table');
  const header=table.createTHead().insertRow();
  for(const label of [t('Название'),t('Тип'),t('Создан'),t('Размер'),t('Действия')]){
   const th=document.createElement('th');
   th.textContent=label;
   th.scope='col';
   header.append(th);
  }
  body=table.createTBody();
  root.append(table);
 }
 for(const file of current){
  const row=body?body.insertRow():document.createElement('article');
  row.className='explorer-file';
  const name=document.createElement('button');
  name.type='button';
  name.className='file-name';
  name.textContent=file.name;
  name.onclick=()=>viewScan(file,adminExplorer);
  const type=t(file.preview?'Предпросмотр · ':'Полный скан · ')+file.type;
  const actions=fileActions(file,adminExplorer,loadExplorer);
  const preview=previewButton(file,adminExplorer);
  if(body){
   const fileCell=document.createElement('div');
   fileCell.className='file-cell';
   fileCell.append(preview,name);
   for(const value of [fileCell,type,date(file.created),bytes(file.bytes),actions])
    row.insertCell().append(value);
  }else{
   const info=document.createElement('div');
   info.className='file-info';
   const meta=document.createElement('p');
   meta.className='hint';
   meta.textContent=type+' · '+bytes(file.bytes)+' · '+date(file.created);
   info.append(name,meta);
   row.append(preview,info,actions);
   root.append(row);
  }
 }
 text('explorerPage',found.length?`${explorerPage*limit+1}–${Math.min((explorerPage+1)*limit,found.length)} / ${found.length}`:'0 / 0');
 $('explorerPrev').disabled=explorerPage===0;
 $('explorerNext').disabled=(explorerPage+1)*limit>=found.length;
 renderPdfSelection();
}

async function loadExplorer(){
 const scope=state.archive&&$('scanScope')?.value==='archive'?'archive':'session';
 if(adminExplorer){
  explorerFiles=(await api('/api/admin/scans')).files;
 }else{
  show('scanScopeField',state.archive);
  const files=await api('/api/scans?scope='+scope);
  if(state.archive&&$('scanScope').value!==scope)return;
  explorerFiles=files;
  text('archiveTitle',scope==='archive'?t('Все сохранённые сканы'):t('Сканы этого сеанса'));
 }
 const available=new Set(explorerFiles.map(file=>file.name));
 for(const name of selectedScans)if(!available.has(name))selectedScans.delete(name);
 renderExplorer();
}

async function assemblePdf(save){
 if(monitoring||pdfBusy||!selectedScans.size)return;
 pdfBusy=true;
 renderPdfSelection();
 try{
  await monitor(await api(adminExplorer?'/api/admin/scans/pdf':'/api/scans/pdf',{method:'POST',json:{files:[...selectedScans],save}}));
 }finally{
  pdfBusy=false;
  renderPdfSelection();
 }
}

on('pdfDownload','click',safe(()=>assemblePdf(false)));
on('pdfSave','click',safe(()=>assemblePdf(true)));
on('pdfClear','click',()=>{selectedScans.clear();renderExplorer();});
on('scanScope','change',safe(async()=>{explorerPage=0;selectedScans.clear();await loadExplorer();}));
on('refreshFiles','click',safe(loadExplorer));
on('explorerRefresh','click',safe(loadExplorer));
for(const [id,view] of [['viewRows','rows'],['viewIcons','icons'],['viewTable','table']])
 on(id,'click',()=>{explorerView=view;write(localStorage,explorerKey,view);renderExplorer();});
for(const [id,event] of [['explorerSearch','input'],['explorerSort','change']])
 on(id,event,()=>{explorerPage=0;renderExplorer();});
on('explorerPrev','click',()=>{explorerPage--;renderExplorer();});
on('explorerNext','click',()=>{explorerPage++;renderExplorer();});
on('authForm','submit',safe(async()=>{const r=await api(state.setup?'/api/setup':'/api/login',{method:'POST',json:{password:$('password').value}});csrf=r.csrf;$('password').value='';await boot();message(t('Вход printserver выполнен'));}));
on('passwordForm','submit',safe(async()=>{const button=$('passwordForm').querySelector('button');button.disabled=true;text('userPasswordState',t('Сохраняю пароль…'));message(t('Сохраняю пароль printserver…'));try{await api('/api/password',{method:'POST',json:{password:$('newPassword').value}});$('newPassword').value='';text('userPasswordState',t('Пароль printserver сохранён. Пароль root не изменён.'));message(t('Пароль printserver сохранён'));}catch(error){text('userPasswordState',error.message);throw error;}finally{button.disabled=false;}}));
on('deviceForm','submit',safe(async()=>{await api('/api/device/name',{method:'POST',json:{name:$('deviceName').value}});message(t('Название этого компьютера сохранено'));}));
on('logout','click',safe(async()=>{await api('/api/logout',{method:'POST',json:{}});try{localStorage.removeItem(scanKey());sessionStorage.removeItem('printserver-job-v2');}catch(_){}location.assign('/print');}));
on('adminLogout','click',safe(async()=>{await api('/api/admin/logout',{method:'POST',json:{}});location.assign('/admin/overview');}));
on('rootLoginForm','submit',safe(async()=>{const button=$('rootLoginForm').querySelector('button');button.disabled=true;try{const r=await api('/api/admin/login',{method:'POST',json:{password:$('rootLoginPassword').value}});csrf=r.csrf;$('rootLoginPassword').value='';location.assign(document.body.dataset.next||'/admin/overview');}finally{button.disabled=false;}}));
on('rootSetupForm','submit',safe(async()=>{await api('/api/root/setup',{method:'POST',json:{password:$('firstRootPassword').value}});$('firstRootPassword').value='';await boot();message(t('Пароль администратора root задан. Откройте администрирование.'));}));
on('rootPasswordForm','submit',safe(async()=>{await api('/api/root/password',{method:'POST',json:{password:$('newRootPassword').value}});$('newRootPassword').value='';message(t('Пароль root изменён. Пароль printserver сохранён.'));}));
on('ippForm','submit',safe(async()=>{await monitor(await api('/api/ipp',{method:'POST',json:{hex:$('ippHex').value}}));}));
on('reboot','click',safe(async()=>{await api('/api/reboot',{method:'POST',json:{}});message(t('Устройство перезагружается'));}));on('resetForm','submit',safe(async()=>{await api('/api/reset',{method:'POST',json:{confirmation:$('resetConfirmation').value}});message(t('Заводской сброс запущен. Устройство перезагрузится.'));}));
let updateTicket=read(sessionStorage,'printserver-update-v2',null),uploadXHR=null,updateTimer=null,updatePolling=false;
const terminalUpdate=new Set(['complete','error','rollback']);
function saveTicket(){write(sessionStorage,'printserver-update-v2',updateTicket);}
function paintUpdate(data){
 const labels={uploading:t('Загрузка на устройство'),staging:t('Сохранение файла на устройстве'),verifying:t('Проверка подписи прошивки'),installing:t('Установка прошивки'),rebooting:t('Перезагрузка устройства'),validating:t('Подтверждение новой прошивки'),complete:t('Обновление завершено'),error:t('Обновление остановлено'),rollback:t('Возврат к предыдущей прошивке'),waiting:t('Ожидание связи с устройством')};
 const percent=Math.max(0,Math.min(100,data.percent||0));show('updatePanel',true);text('updatePhase',labels[data.phase]||data.phase);if($('updateProgress'))$('updateProgress').value=percent;text('updatePercent',percent+'%');text('updateDetail',t(data.detail||''));text('updateBytes',data.phase==='uploading'?bytes(data.received||0)+' / '+bytes(data.size||0):data.phase==='installing'?(data.install_percent||0)+t('% установки'):'');text('updateVersion',data.target_version?t('Версия: ')+data.target_version:'');
 if(data.phase==='validating'&&data.validation){const remaining=data.validation.remaining;text('updateDetail',data.validation.state==='stabilizing'?t('Службы запущены. До подтверждения: ')+remaining+t(' сек.'):t('Ожидание готовности основных служб…'));}
 const step=['uploading','staging'].includes(data.phase)?0:['verifying','installing'].includes(data.phase)?1:data.phase==='rebooting'?2:3;for(const [i,id] of ['stepUpload','stepInstall','stepReboot','stepValidate'].entries()){if($(id))$(id).className=i<step?'done':i===step?'current':'';}
 show('updateClear',terminalUpdate.has(data.phase));show('updateMini',!$('updatePanel')||page==='admin-login');text('updateMiniText',(labels[data.phase]||data.phase)+' · '+percent+'%');if($('updateSubmit'))$('updateSubmit').disabled=!terminalUpdate.has(data.phase);if($('bundle'))$('bundle').disabled=!terminalUpdate.has(data.phase);
}
async function restoreUpdate(){
 if(!updateTicket&&page==='admin-update'&&state.admin){const current=await api('/api/admin/update/current');if(current.ticket&&!(terminalUpdate.has(current.status?.phase)&&read(sessionStorage,'printserver-update-hidden',null)===current.ticket.id)){updateTicket=current.ticket;saveTicket();}}
 if(updateTicket)pollUpdate();
}
async function pollUpdate(){
 if(!updateTicket||updatePolling||uploadXHR)return;updatePolling=true;let done=false;
 try{const data=await api('/api/update/status',{headers:{'X-Update-Id':updateTicket.id,'X-Update-Token':updateTicket.receipt}});Object.assign(updateTicket,{lastPhase:data.phase,lastPercent:data.percent,target_version:data.target_version,boot_id:data.boot_id});saveTicket();paintUpdate(data);done=terminalUpdate.has(data.phase);if(done&&!updateTicket.notified){message(t(data.detail),data.phase!=='complete');updateTicket.notified=true;saveTicket();}}
 catch(error){if(error.status===403||error.status===400){paintUpdate({phase:'error',percent:updateTicket.lastPercent||0,detail:error.message});done=true;}else{paintUpdate({phase:updateTicket.lastPhase==='rebooting'?'rebooting':'waiting',percent:updateTicket.lastPercent||0,detail:t('Связь временно отсутствует. Проверка продолжится автоматически.')});
  if(error.status===404&&updateTicket.target_version){try{const running=await api('/api/status');paintUpdate({phase:'error',percent:90,detail:running.version!==updateTicket.target_version?t('Устройство загрузило предыдущую версию. Новая прошивка не подтверждена.'):t('Устройство доступно, но эта версия прошивки не поддерживает отслеживание подтверждения. Войдите в администрирование.')});done=true;}catch(_){}}
 }}finally{updatePolling=false;if(!done&&updateTicket)updateTimer=setTimeout(pollUpdate,2000);}
}
on('updateForm','submit',safe(async()=>{
 const file=$('bundle').files[0];if(!file)return;$('updateSubmit').disabled=true;try{updateTicket=await api('/api/admin/update/prepare',{method:'POST',json:{size:file.size}});updateTicket.lastPhase='uploading';updateTicket.lastPercent=0;saveTicket();paintUpdate({phase:'uploading',size:file.size,received:0,percent:0,detail:t('Передача файла на устройство')});
 await new Promise((resolve,reject)=>{const xhr=new XMLHttpRequest();uploadXHR=xhr;xhr.open('POST','/api/update');xhr.timeout=0;xhr.setRequestHeader('Content-Type','application/octet-stream');xhr.setRequestHeader('X-CSRF-Token',csrf);xhr.setRequestHeader('X-Update-Id',updateTicket.id);xhr.setRequestHeader('X-Update-Token',updateTicket.receipt);xhr.upload.onprogress=e=>{if(e.lengthComputable){const percent=Math.round(30*e.loaded/e.total);updateTicket.lastPercent=percent;paintUpdate({phase:'uploading',size:e.total,received:e.loaded,percent,detail:e.loaded===e.total?t('Файл передан. Устройство сохраняет его и запускает проверку.'):t('Передача файла на устройство')});}};xhr.onload=()=>{uploadXHR=null;let data;try{data=JSON.parse(xhr.responseText);}catch(_){reject(Error(t('Устройство не подтвердило завершение загрузки')));return;}if(xhr.status>=200&&xhr.status<300)resolve(data);else reject(Error(t(data.error||'Ошибка загрузки')));};xhr.onerror=()=>{uploadXHR=null;reject(Error(t('Соединение прервано во время загрузки')));};xhr.onabort=()=>{uploadXHR=null;reject(Error(t('Загрузка отменена')));};xhr.send(file);});updateTicket.lastPhase='staging';saveTicket();message(t('Файл на устройстве. Идёт проверка и установка прошивки.'));pollUpdate();
 }catch(error){uploadXHR=null;if(updateTicket){paintUpdate({phase:'error',percent:updateTicket.lastPercent||0,detail:error.message});pollUpdate();}else $('updateSubmit').disabled=false;throw error;}
}));
on('updateClear','click',()=>{if(updateTimer)clearTimeout(updateTimer);if(updateTicket)write(sessionStorage,'printserver-update-hidden',updateTicket.id);updateTicket=null;sessionStorage.removeItem('printserver-update-v2');show('updatePanel',false);show('updateMini',false);if($('updateSubmit'))$('updateSubmit').disabled=false;if($('bundle')){$('bundle').disabled=false;$('bundle').value='';}});
window.addEventListener('beforeunload',event=>{if(uploadXHR){event.preventDefault();event.returnValue='';}});
async function refreshStatus(){const status=await api('/api/status');text('space',t('Свободно {free} ГиБ из {total} ГиБ').replace('{free}',(status.free/1024**3).toFixed(2)).replace('{total}',(status.total/1024**3).toFixed(2)));text('version',t('Прошивка ')+status.version);return status;}
async function refreshResources(){
 const metrics=await api('/api/admin/metrics');
 const percent=value=>value.toLocaleString(locale,{maximumFractionDigits:1})+'%';
 text('overviewCpu',metrics.cpu_percent===null?t('Сбор данных…'):percent(metrics.cpu_percent));
 show('overviewCpuMeter',metrics.cpu_percent!==null);if(metrics.cpu_percent!==null)$('overviewCpuMeter').value=metrics.cpu_percent;
 text('overviewMemory',metrics.memory?percent(metrics.memory.percent):t('Недоступно'));
 text('overviewMemoryDetail',metrics.memory?t('Использовано {used} из {total}').replace('{used}',bytes(metrics.memory.used)).replace('{total}',bytes(metrics.memory.total)):'');
 show('overviewMemoryMeter',!!metrics.memory);if(metrics.memory)$('overviewMemoryMeter').value=metrics.memory.percent;
 text('overviewResourceState',t('Обновляется каждые 5 секунд'));
}
async function overview(){const [status,system,guests]=await Promise.all([refreshStatus(),api('/api/system/status'),loadGuests(),refreshResources()]);text('overviewVersion',status.version);text('overviewSpace',(status.free/1024**3).toFixed(2)+t(' ГиБ'));text('overviewSessions',guests.active_count);text('overviewValidation',({confirmed:t('Подтверждена'),stabilizing:t('Проверка · ')+system.validation.remaining+t(' сек.'),waiting:t('Ожидание служб'),starting:t('Ожидание проверки'),failed:t('Проверка не пройдена')})[system.validation.state]||'—');}
let resourcesBusy=false;
setInterval(async()=>{if(leavingPage||page!=='admin-overview'||!state.admin||document.visibilityState!=='visible'||resourcesBusy)return;resourcesBusy=true;try{await refreshResources();}catch(error){if(!aborted(error))text('overviewResourceState',t('Не удалось обновить показатели'));}finally{resourcesBusy=false;}},5000);
async function boot(){
 state=await api('/api/bootstrap');csrf=state.csrf;guestSession=state.guest_session;if(notificationContext!==guestSession){if(notificationContext){try{localStorage.removeItem('printserver-scan-options-v1:'+notificationContext);}catch(_){}}notifications=[];notificationContext=guestSession;try{localStorage.setItem('printserver-notification-context',guestSession);}catch(_){}saveNotifications();$('toastStack').replaceChildren();}
 text('sessionMode',state.admin?t('Администратор root · доступ ко всему архиву'):state.authenticated?t('printserver · доступ ко всему архиву'):t('Гость этого компьютера · печать и сканирование без пароля · только сканы своего сеанса'));if($('deviceName'))$('deviceName').value=state.device_name||t('Компьютер');show('auth',!state.authenticated&&!state.admin);show('passwordForm',state.archive);show('rootSetupForm',state.archive&&state.root_setup_required);show('adminSetupHint',state.root_setup_required);text('authTitle',state.setup?t('Задать пароль printserver'):t('Вход printserver'));text('authHelp',state.setup?t('Для доступа ко всему архиву, Samba и SSH.'):t('Для Samba и SSH используйте printserver и этот пароль.'));if($('password'))$('password').autocomplete=state.setup?'new-password':'current-password';
 await refreshStatus();if(page==='print')await loadPrinter();if(page==='scan')await loadScanner();if(page==='scans')await loadExplorer();if(page==='admin-sessions')await loadGuests();if(page==='admin-scans')await loadExplorer();if(page==='admin-overview')await overview();await restoreUpdate();
 const pending=read(sessionStorage,'printserver-job-v2',null);if(pending&&!monitoring&&(pending.owner===guestSession||state.archive)){try{const job=await api('/api/jobs/'+pending.id);monitor(job).catch(e=>message(e.message,true));}catch(_){sessionStorage.removeItem('printserver-job-v2');}}
}
setInterval(async()=>{if(leavingPage||document.visibilityState!=='visible')return;try{const fresh=await api('/api/bootstrap');csrf=fresh.csrf;if(guestSession&&fresh.guest_session!==guestSession){location.reload();return;}if(page.startsWith('admin-')&&page!=='admin-login'&&!fresh.admin&&!uploadXHR){location.reload();return;}if(page==='admin-sessions'&&fresh.admin)await loadGuests();}catch(_){}},15000);
boot().catch(error=>{if(aborted(error))return;message(error.message,true);if(updateTicket)pollUpdate();});
