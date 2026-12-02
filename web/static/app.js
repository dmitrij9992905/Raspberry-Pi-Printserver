'use strict';
const $=id=>document.getElementById(id);
const page=document.body.dataset.page;
const on=(id,event,action)=>{if($(id))$(id).addEventListener(event,action);};
const text=(id,value)=>{if($(id))$(id).textContent=value;};
const show=(id,visible)=>{if($(id))$(id).hidden=!visible;};
const read=(storage,key,fallback)=>{try{return JSON.parse(storage.getItem(key))??fallback;}catch(_){return fallback;}};
const write=(storage,key,value)=>{try{storage.setItem(key,JSON.stringify(value));}catch(_){}};
let csrf='',state={},profiles=[],scannerModel='',guestSession='',monitoring=false;
let notifications=read(localStorage,'printserver-notifications-v1',[]);
if(!Array.isArray(notifications))notifications=[];
let notificationContext='';try{notificationContext=localStorage.getItem('printserver-notification-context')||'';}catch(_){}
function renderNotifications(){
 const count=notifications.filter(n=>!n.read).length;text('notificationsCount',count);show('notificationsCount',count>0);$('notificationsList').replaceChildren();
 if(!notifications.length){text('notificationsList','Уведомлений пока нет.');return;}
 for(const n of notifications){const row=document.createElement('article');row.className='notification-item'+(n.error?' error':'')+(!n.read?' unread':'');const time=document.createElement('time');time.textContent=new Date(n.time).toLocaleString('ru-RU');const body=document.createElement('p');body.textContent=n.text;row.append(time,body);$('notificationsList').append(row);}
}
function saveNotifications(){write(localStorage,'printserver-notifications-v1',notifications);renderNotifications();}
function message(value,error=false){
 if(!value)return;const n={text:String(value),error,time:Date.now(),read:!$('notificationsPanel').hidden&&document.visibilityState==='visible'};notifications.unshift(n);notifications=notifications.slice(0,100);saveNotifications();
 const toast=document.createElement('div');toast.className='toast'+(error?' error':'');toast.setAttribute('role',error?'alert':'status');const body=document.createElement('span');body.textContent=n.text;const close=document.createElement('button');close.type='button';close.className='toast-close';close.textContent='×';close.setAttribute('aria-label','Закрыть уведомление');close.onclick=()=>toast.remove();toast.append(body,close);$('toastStack').append(toast);while($('toastStack').children.length>4)$('toastStack').firstChild.remove();setTimeout(()=>toast.remove(),error?10000:6000);
}
on('notificationsToggle','click',()=>{const open=$('notificationsPanel').hidden;show('notificationsPanel',open);$('notificationsToggle').setAttribute('aria-expanded',String(open));if(open){notifications.forEach(n=>n.read=true);saveNotifications();}});
on('notificationsClose','click',()=>{show('notificationsPanel',false);$('notificationsToggle').setAttribute('aria-expanded','false');});
on('notificationsRead','click',()=>{notifications.forEach(n=>n.read=true);saveNotifications();});on('notificationsClear','click',()=>{notifications=[];saveNotifications();});
document.addEventListener('keydown',e=>{if(e.key==='Escape')$('notificationsClose').click();});renderNotifications();
async function api(path,options={}){
 const headers={'X-CSRF-Token':csrf,...options.headers};if(options.json!==undefined){headers['Content-Type']='application/json';options.body=JSON.stringify(options.json);delete options.json;}
 const response=await fetch(path,{...options,headers,cache:'no-store'});let data;try{data=await response.json();}catch(_){throw Error('Устройство временно недоступно');}
 if(!response.ok){const error=Error(data.error||response.statusText);error.status=response.status;if(response.status===403&&path.startsWith('/api/admin/')&&page.startsWith('admin-')&&page!=='admin-login'&&!uploadXHR)location.reload();throw error;}
 return data;
}
const safe=action=>async e=>{e?.preventDefault();try{await action(e);}catch(error){message(error.message,true);}};
function options(id,values,label=x=>x){$(id).replaceChildren(...values.map(value=>{const option=document.createElement('option');option.value=String(value);option.textContent=label(value);return option;}));}
const bytes=value=>value<1024**2?(value/1024).toFixed(1)+' КиБ':(value/1024**2).toFixed(1)+' МиБ';
const date=value=>new Date(value*1000).toLocaleString('ru-RU');
function scanKey(){return 'printserver-scan-options-v1:'+guestSession;}
function scanPrefs(){return read(localStorage,scanKey(),{});}
function rememberScan(){
 const p=profiles[Number($('profile')?.value)];if(!p||!guestSession)return;const saved=scanPrefs();const model=saved[scannerModel]||{profiles:{}};model.selected=p.id;model.profiles[String(p.id)]={mode:$('mode').value,format:$('format').value,resolution:$('resolution').value,x:Number($('dpiX').value),y:Number($('dpiY').value)};saved[scannerModel]=model;write(localStorage,scanKey(),saved);
}
function validRange(value,r){return Number.isInteger(value)&&value>=r.Min&&value<=r.Max&&(value-r.Min)%(r.Step||1)===0;}
function profileChanged(){
 const p=profiles[Number($('profile').value)];if(!p)return;
 options('mode',p.modes);options('format',p.formats);const resolutions=p.resolutions.map(r=>r.join('x'));if(p.ranges.length)resolutions.push('custom');options('resolution',resolutions,r=>r==='custom'?'Задать из диапазона':r.replace('x',' × ')+' dpi');
 const preferred=p.resolutions.find(r=>r[0]===300&&r[1]===300);if(preferred)$('resolution').value=preferred.join('x');if(p.formats.includes('image/jpeg'))$('format').value='image/jpeg';
 text('ranges',p.ranges.map(r=>`X: ${r[0].Min}–${r[0].Max}, шаг ${r[0].Step}; Y: ${r[1].Min}–${r[1].Max}, шаг ${r[1].Step} dpi`).join(' / '));if(p.ranges.length){$('dpiX').value=p.ranges[0][0].Min;$('dpiY').value=p.ranges[0][1].Min;}
 const saved=scanPrefs()[scannerModel]?.profiles?.[String(p.id)];if(saved){if(p.modes.includes(saved.mode))$('mode').value=saved.mode;if(p.formats.includes(saved.format))$('format').value=saved.format;if(resolutions.includes(saved.resolution))$('resolution').value=saved.resolution;if(p.ranges.some(r=>validRange(saved.x,r[0])&&validRange(saved.y,r[1]))){$('dpiX').value=saved.x;$('dpiY').value=saved.y;}}
 show('customResolution',$('resolution').value==='custom');rememberScan();
}
async function loadScanner(){
 if(!$('scanForm'))return;$('scanButton').disabled=true;$('previewButton').disabled=true;
 try{const caps=await api('/api/capabilities');profiles=caps.profiles;scannerModel=caps.model;text('model',caps.model);options('profile',profiles.map((p,i)=>i),i=>`${profiles[i].source} · профиль ${i+1}`);const selected=scanPrefs()[scannerModel]?.selected;const index=profiles.findIndex(p=>p.id===selected);if(index>=0)$('profile').value=String(index);profileChanged();$('scanButton').disabled=!profiles.length;$('previewButton').disabled=!profiles.length;}
 catch(error){text('model','Сканер недоступен: '+error.message);}
}
on('profile','change',profileChanged);on('resolution','change',()=>{show('customResolution',$('resolution').value==='custom');rememberScan();});for(const id of ['mode','format','dpiX','dpiY'])on(id,'change',rememberScan);on('refresh','click',safe(loadScanner));
function scanResult(file){
 if(!$('preview'))return;const url='/api/scans/'+encodeURIComponent(file);$('download').href=url;$('download').download=file;text('download','Скачать '+file);show('download',true);$('preview').replaceChildren();const element=document.createElement(file.endsWith('.pdf')?'iframe':'img');element.src=url+'?inline=1';element.title=file.includes('-preview.')?'Предпросмотр':'Полный скан';element.alt='Скан';if(/\.(jpg|png|pdf)$/.test(file))$('preview').append(element);else text('preview','Файл готов. Скачайте его для просмотра.');
}
async function monitor(job){
 if(monitoring)return;monitoring=true;write(sessionStorage,'printserver-job-v2',{id:job.id,kind:job.kind,owner:guestSession});show('taskPanel',true);$('taskLink').href=job.kind==='scan'?'/scan':'/print';text('jobState',job.kind==='scan'?'Сканирование…':job.kind==='print'?'Подготовка и печать…':'Выполнение задания…');
 try{while(job.status==='running'){await new Promise(r=>setTimeout(r,1500));job=await api('/api/jobs/'+job.id);}sessionStorage.removeItem('printserver-job-v2');if(job.status==='error')throw Error(job.error);text('jobState',job.kind==='scan'?'Скан готов':job.kind==='print'?'МФУ приняло задание печати':'Задание выполнено');if(job.file){scanResult(job.file);message(job.preview?'Предпросмотр готов к скачиванию':'Полный файл скана готов к скачиванию');}if(job.hex!==undefined)text('ippResponse',`HTTP ${job.http_status}\n${job.hex}`);return job;}
 catch(error){sessionStorage.removeItem('printserver-job-v2');text('jobState','Ошибка задания: '+error.message);throw error;}finally{monitoring=false;}
}
async function scan(preview){
 const p=profiles[Number($('profile').value)];if(!p)throw Error('Сначала найдите сканер');rememberScan();const [x,y]=$('resolution').value==='custom'?[Number($('dpiX').value),Number($('dpiY').value)]:$('resolution').value.split('x').map(Number);$('scanButton').disabled=true;$('previewButton').disabled=true;
 try{await monitor(await api('/api/scan',{method:'POST',json:{profile:p.id,mode:$('mode').value,format:$('format').value,x,y,preview}}));}finally{$('scanButton').disabled=false;$('previewButton').disabled=false;}
}
on('scanForm','submit',safe(()=>scan(false)));on('previewButton','click',safe(()=>scan(true)));
async function loadPrinter(){
 if(!$('printForm'))return;$('printSubmit').disabled=true;
 try{const p=await api('/api/printer');text('printerModel',p.model+(p.accepting?' · готов':' · не принимает задания'));const o=p.options;const copies=Number($('printCopies').value)||1;$('printCopies').min=String(o.copies_min);$('printCopies').max=String(o.copies_max);$('printCopies').value=String(Math.min(o.copies_max,Math.max(o.copies_min,copies)));$('printCopies').disabled=o.copies_min===o.copies_max;
 const labels={3:'Черновое',4:'Обычное',5:'Высокое',auto:'Автоматически',color:'Цветная',monochrome:'Чёрно-белая','auto-monochrome':'Автоматически, чёрно-белая','bi-level':'Чёрно-белая без полутонов','one-sided':'Односторонняя','two-sided-long-edge':'Двусторонняя · длинный край','two-sided-short-edge':'Двусторонняя · короткий край'};
 for(const [id,values,selected] of [['printQuality',o.qualities,o.quality_default],['printColor',o.color_modes,o.color_default],['printSides',o.sides,o.sides_default]]){const previous=$(id).value;show(id+'Field',values.length>0);options(id,values,v=>labels[v]||String(v));if(values.map(String).includes(previous))$(id).value=previous;else if(values.includes(selected))$(id).value=String(selected);$(id).disabled=values.length<2;}
 text('printOptionsHint','Показаны только режимы подключённого принтера.');$('printSubmit').disabled=!p.accepting;
 }catch(error){text('printerModel',error.message);text('printOptionsHint','Проверьте подключение принтера.');}
}
on('printRefresh','click',safe(loadPrinter));
on('printForm','submit',safe(async()=>{const file=$('printFile').files[0];if(!file)return;const params=new URLSearchParams({copies:$('printCopies').value});for(const [key,id] of [['quality','printQuality'],['color','printColor'],['sides','printSides']])if($(id).value)params.set(key,$(id).value);$('printSubmit').disabled=true;try{await monitor(await api('/api/print?'+params,{method:'POST',headers:{'Content-Type':'application/pdf','X-Filename':encodeURIComponent(file.name)},body:file}));message('МФУ приняло задание печати');}finally{await loadPrinter();}}));
if($('printerLink'))$('printerLink').href='http://'+(location.hostname.includes(':')?'['+location.hostname+']':location.hostname)+':60000/';
function viewScan(file,admin=false){
 const url=(admin?'/api/admin/scans/':'/api/scans/')+encodeURIComponent(file.name);text('viewerTitle',file.name);$('viewerContent').replaceChildren();$('viewerDownload').href=url;$('viewerDownload').download=file.name;
 if(/\.(jpg|png)$/.test(file.name)){const img=document.createElement('img');img.src=url+'?inline=1';img.alt=file.name;$('viewerContent').append(img);}else if(file.name.endsWith('.pdf')){const frame=document.createElement('iframe');frame.src=url+'?inline=1';frame.title=file.name;$('viewerContent').append(frame);}else text('viewerContent','Этот формат можно скачать и открыть отдельной программой.');$('scanViewer').showModal();
}
on('viewerClose','click',()=>$('scanViewer').close());on('scanViewer','close',()=>$('viewerContent').replaceChildren());
function fileActions(file,admin,refresh){const box=document.createElement('div');box.className='file-actions';const open=document.createElement('button');open.type='button';open.className='quiet';open.textContent='Открыть';open.onclick=()=>viewScan(file,admin);const download=document.createElement('a');download.href=(admin?'/api/admin/scans/':'/api/scans/')+encodeURIComponent(file.name);download.download=file.name;download.textContent='Скачать';const remove=document.createElement('button');remove.type='button';remove.className='quiet';remove.textContent='Удалить';remove.onclick=safe(async()=>{if(confirm('Удалить '+file.name+'?')){await api(download.getAttribute('href'),{method:'DELETE'});await refresh();}});box.append(open,download,remove);return box;}
async function loadFiles(){
 if(!$('files'))return;const data=await api('/api/scans');$('files').replaceChildren();text('archiveTitle',state.archive?'Все сохранённые сканы':'Сканы этого сеанса');if(!data.length){text('files',state.archive?'Архив пока пуст.':'В этом сеансе ещё нет сканов.');return;}
 for(const file of data){const row=document.createElement('div');row.className='file';const name=document.createElement('button');name.type='button';name.className='file-name';name.textContent=(file.preview?'Предпросмотр · ':'Полный скан · ')+file.name;name.onclick=()=>viewScan(file);const size=document.createElement('span');size.textContent=bytes(file.bytes);row.append(name,size,fileActions(file,false,loadFiles));$('files').append(row);}
}
on('refreshFiles','click',safe(loadFiles));
let guestRecords=[];
function renderGuests(){
 const query=($('guestSearch').value||'').trim().toLocaleLowerCase();const found=guestRecords.filter(g=>(g.name+' '+g.address).toLocaleLowerCase().includes(query));text('guestCount',guestRecords.length);text('guestVisible',query?' · найдено '+found.length:'');$('guestSessions').replaceChildren();if(!found.length){text('guestSessions',query?'По вашему запросу сеансов нет.':'Действующих гостевых сеансов пока нет.');return;}
 for(const g of found){const card=document.createElement('article');card.className='session-card';const title=document.createElement('h3');title.textContent=g.name;const ip=document.createElement('p');ip.className='ip-address';ip.textContent=g.address||'IP не определён';const times=document.createElement('dl');for(const [label,value] of [['Создан',date(g.created)],['До',g.expires?date(g.expires):'Ручного завершения']]){const dt=document.createElement('dt');dt.textContent=label;const dd=document.createElement('dd');dd.textContent=value;times.append(dt,dd);}const end=document.createElement('button');end.type='button';end.className='quiet';end.textContent='Завершить сеанс';end.onclick=safe(async()=>{end.disabled=true;try{await api('/api/admin/guests/'+encodeURIComponent(g.id)+'/end',{method:'POST',json:{}});message('Гостевой сеанс завершён');await loadGuests();}finally{end.disabled=false;}});card.append(title,ip,times,end);$('guestSessions').append(card);}
}
async function loadGuests(){const data=await api('/api/admin/guests');guestRecords=data.sessions;if($('guestLifetime')&&document.activeElement!==$('guestLifetime'))$('guestLifetime').value=String(data.guest_ttl_seconds/60);if($('guestSessions'))renderGuests();return data;}
on('guestSearch','input',renderGuests);on('refreshGuests','click',safe(loadGuests));on('guestPolicyForm','submit',safe(async()=>{const minutes=Number($('guestLifetime').value);await api('/api/admin/settings',{method:'POST',json:{guest_ttl_seconds:minutes*60}});message(minutes?'Срок гостевого сеанса: '+minutes+' мин.':'Гостевые сеансы завершаются вручную');await loadGuests();}));
let explorerFiles=[],explorerPage=0;let explorerView=read(localStorage,'printserver-explorer-view','rows');if(!['rows','icons','table'].includes(explorerView))explorerView='rows';
function renderExplorer(){
 const query=$('explorerSearch').value.trim().toLocaleLowerCase();const found=explorerFiles.filter(f=>f.name.toLocaleLowerCase().includes(query));const sort=$('explorerSort').value;found.sort((a,b)=>sort==='name'?a.name.localeCompare(b.name,'ru',{numeric:true}):sort==='size'?b.bytes-a.bytes:sort==='oldest'?a.created-b.created:b.created-a.created);const limit=24;explorerPage=Math.min(explorerPage,Math.max(0,Math.ceil(found.length/limit)-1));const current=found.slice(explorerPage*limit,(explorerPage+1)*limit);text('explorerCount',explorerFiles.length+' файлов · '+bytes(explorerFiles.reduce((sum,f)=>sum+f.bytes,0)));$('explorer').replaceChildren();$('explorer').className='explorer '+explorerView;
 for(const [id,view] of [['viewRows','rows'],['viewIcons','icons'],['viewTable','table']])$(id).setAttribute('aria-pressed',String(view===explorerView));
 if(!found.length)text('explorer',query?'Файлы не найдены.':'Архив пока пуст.');
 let table,body;if(explorerView==='table'&&current.length){table=document.createElement('table');const head=document.createElement('thead');const tr=document.createElement('tr');for(const label of ['Название','Тип','Создан','Размер','Действия']){const th=document.createElement('th');th.textContent=label;th.scope='col';tr.append(th);}head.append(tr);body=document.createElement('tbody');table.append(head,body);$('explorer').append(table);}
 for(const file of current){const row=document.createElement(table?'tr':'article');row.className='explorer-file';const name=document.createElement('button');name.type='button';name.className='file-name';name.textContent=file.name;name.onclick=()=>viewScan(file,true);const type=(file.preview?'Предпросмотр · ':'Полный · ')+file.type;
 if(table){for(const value of [name,type,date(file.created),bytes(file.bytes),fileActions(file,true,loadExplorer)]){const td=document.createElement('td');if(typeof value==='string')td.textContent=value;else td.append(value);row.append(td);}body.append(row);}else{if(explorerView==='icons'){const icon=document.createElement('button');icon.type='button';icon.className='file-glyph';icon.textContent=file.type;icon.setAttribute('aria-label','Открыть '+file.name);icon.onclick=()=>viewScan(file,true);row.append(icon);}const info=document.createElement('div');info.className='file-info';const meta=document.createElement('p');meta.className='hint';meta.textContent=type+' · '+bytes(file.bytes)+' · '+date(file.created);info.append(name,meta);row.append(info,fileActions(file,true,loadExplorer));$('explorer').append(row);}}
 text('explorerPage',found.length?`${explorerPage*limit+1}–${Math.min((explorerPage+1)*limit,found.length)} из ${found.length}`:'0 файлов');$('explorerPrev').disabled=explorerPage===0;$('explorerNext').disabled=(explorerPage+1)*limit>=found.length;
}
async function loadExplorer(){const data=await api('/api/admin/scans');explorerFiles=data.files;renderExplorer();}
for(const [id,view] of [['viewRows','rows'],['viewIcons','icons'],['viewTable','table']])on(id,'click',()=>{explorerView=view;write(localStorage,'printserver-explorer-view',view);renderExplorer();});on('explorerSearch','input',()=>{explorerPage=0;renderExplorer();});on('explorerSort','change',()=>{explorerPage=0;renderExplorer();});on('explorerPrev','click',()=>{explorerPage--;renderExplorer();});on('explorerNext','click',()=>{explorerPage++;renderExplorer();});on('explorerRefresh','click',safe(loadExplorer));
on('authForm','submit',safe(async()=>{const r=await api(state.setup?'/api/setup':'/api/login',{method:'POST',json:{password:$('password').value}});csrf=r.csrf;$('password').value='';await boot();message('Вход printserver выполнен');}));
on('passwordForm','submit',safe(async()=>{const button=$('passwordForm').querySelector('button');button.disabled=true;text('userPasswordState','Сохраняю пароль…');message('Сохраняю пароль printserver…');try{await api('/api/password',{method:'POST',json:{password:$('newPassword').value}});$('newPassword').value='';text('userPasswordState','Пароль printserver сохранён. Пароль root не изменён.');message('Пароль printserver сохранён');}catch(error){text('userPasswordState',error.message);throw error;}finally{button.disabled=false;}}));
on('deviceForm','submit',safe(async()=>{await api('/api/device/name',{method:'POST',json:{name:$('deviceName').value}});message('Название этого компьютера сохранено');}));
on('logout','click',safe(async()=>{await api('/api/logout',{method:'POST',json:{}});try{localStorage.removeItem(scanKey());sessionStorage.removeItem('printserver-job-v2');}catch(_){}location.assign('/print');}));
on('adminLogout','click',safe(async()=>{await api('/api/admin/logout',{method:'POST',json:{}});location.assign('/admin/overview');}));
on('rootLoginForm','submit',safe(async()=>{const button=$('rootLoginForm').querySelector('button');button.disabled=true;try{const r=await api('/api/admin/login',{method:'POST',json:{password:$('rootLoginPassword').value}});csrf=r.csrf;$('rootLoginPassword').value='';location.assign(document.body.dataset.next||'/admin/overview');}finally{button.disabled=false;}}));
on('rootSetupForm','submit',safe(async()=>{await api('/api/root/setup',{method:'POST',json:{password:$('firstRootPassword').value}});$('firstRootPassword').value='';await boot();message('Пароль администратора root задан. Откройте администрирование.');}));
on('rootPasswordForm','submit',safe(async()=>{await api('/api/root/password',{method:'POST',json:{password:$('newRootPassword').value}});$('newRootPassword').value='';message('Пароль root изменён. Пароль printserver сохранён.');}));
on('ippForm','submit',safe(async()=>{await monitor(await api('/api/ipp',{method:'POST',json:{hex:$('ippHex').value}}));}));
on('reboot','click',safe(async()=>{await api('/api/reboot',{method:'POST',json:{}});message('Устройство перезагружается');}));on('resetForm','submit',safe(async()=>{await api('/api/reset',{method:'POST',json:{confirmation:$('resetConfirmation').value}});message('Заводской сброс запущен. Устройство перезагрузится.');}));
let updateTicket=read(sessionStorage,'printserver-update-v2',null),uploadXHR=null,updateTimer=null,updatePolling=false;
const terminalUpdate=new Set(['complete','error','rollback']);
function saveTicket(){write(sessionStorage,'printserver-update-v2',updateTicket);}
function paintUpdate(data){
 const labels={uploading:'Загрузка на устройство',staging:'Сохранение файла на устройстве',verifying:'Проверка подписи прошивки',installing:'Установка прошивки',rebooting:'Перезагрузка устройства',validating:'Подтверждение новой прошивки',complete:'Обновление завершено',error:'Обновление остановлено',rollback:'Возврат к предыдущей прошивке',waiting:'Ожидание связи с устройством'};
 const percent=Math.max(0,Math.min(100,data.percent||0));show('updatePanel',true);text('updatePhase',labels[data.phase]||data.phase);if($('updateProgress'))$('updateProgress').value=percent;text('updatePercent',percent+'%');text('updateDetail',data.detail||'');text('updateBytes',data.phase==='uploading'?bytes(data.received||0)+' / '+bytes(data.size||0):data.phase==='installing'?(data.install_percent||0)+'% установки':'');text('updateVersion',data.target_version?'Версия: '+data.target_version:'');
 if(data.phase==='validating'&&data.validation){const remaining=data.validation.remaining;text('updateDetail',data.validation.state==='stabilizing'?'Службы запущены. До подтверждения: '+remaining+' сек.':'Ожидание готовности основных служб…');}
 const step=['uploading','staging'].includes(data.phase)?0:['verifying','installing'].includes(data.phase)?1:data.phase==='rebooting'?2:3;for(const [i,id] of ['stepUpload','stepInstall','stepReboot','stepValidate'].entries()){if($(id))$(id).className=i<step?'done':i===step?'current':'';}
 show('updateClear',terminalUpdate.has(data.phase));show('updateMini',!$('updatePanel')||page==='admin-login');text('updateMiniText',(labels[data.phase]||data.phase)+' · '+percent+'%');if($('updateSubmit'))$('updateSubmit').disabled=!terminalUpdate.has(data.phase);if($('bundle'))$('bundle').disabled=!terminalUpdate.has(data.phase);
}
async function restoreUpdate(){
 if(!updateTicket&&page==='admin-update'&&state.admin){const current=await api('/api/admin/update/current');if(current.ticket&&!(terminalUpdate.has(current.status?.phase)&&read(sessionStorage,'printserver-update-hidden',null)===current.ticket.id)){updateTicket=current.ticket;saveTicket();}}
 if(updateTicket)pollUpdate();
}
async function pollUpdate(){
 if(!updateTicket||updatePolling||uploadXHR)return;updatePolling=true;let done=false;
 try{const data=await api('/api/update/status',{headers:{'X-Update-Id':updateTicket.id,'X-Update-Token':updateTicket.receipt}});Object.assign(updateTicket,{lastPhase:data.phase,lastPercent:data.percent,target_version:data.target_version,boot_id:data.boot_id});saveTicket();paintUpdate(data);done=terminalUpdate.has(data.phase);if(done&&!updateTicket.notified){message(data.detail,data.phase!=='complete');updateTicket.notified=true;saveTicket();}}
 catch(error){if(error.status===403||error.status===400){paintUpdate({phase:'error',percent:updateTicket.lastPercent||0,detail:error.message});done=true;}else{paintUpdate({phase:updateTicket.lastPhase==='rebooting'?'rebooting':'waiting',percent:updateTicket.lastPercent||0,detail:'Связь временно отсутствует. Проверка продолжится автоматически.'});
  if(error.status===404&&updateTicket.target_version){try{const running=await api('/api/status');paintUpdate({phase:'error',percent:90,detail:running.version!==updateTicket.target_version?'Устройство загрузило предыдущую версию. Новая прошивка не подтверждена.':'Устройство доступно, но эта версия прошивки не поддерживает отслеживание подтверждения. Войдите в администрирование.'});done=true;}catch(_){}}
 }}finally{updatePolling=false;if(!done&&updateTicket)updateTimer=setTimeout(pollUpdate,2000);}
}
on('updateForm','submit',safe(async()=>{
 const file=$('bundle').files[0];if(!file)return;$('updateSubmit').disabled=true;try{updateTicket=await api('/api/admin/update/prepare',{method:'POST',json:{size:file.size}});updateTicket.lastPhase='uploading';updateTicket.lastPercent=0;saveTicket();paintUpdate({phase:'uploading',size:file.size,received:0,percent:0,detail:'Передача файла на устройство'});
 await new Promise((resolve,reject)=>{const xhr=new XMLHttpRequest();uploadXHR=xhr;xhr.open('POST','/api/update');xhr.timeout=0;xhr.setRequestHeader('Content-Type','application/octet-stream');xhr.setRequestHeader('X-CSRF-Token',csrf);xhr.setRequestHeader('X-Update-Id',updateTicket.id);xhr.setRequestHeader('X-Update-Token',updateTicket.receipt);xhr.upload.onprogress=e=>{if(e.lengthComputable){const percent=Math.round(30*e.loaded/e.total);updateTicket.lastPercent=percent;paintUpdate({phase:'uploading',size:e.total,received:e.loaded,percent,detail:e.loaded===e.total?'Файл передан. Устройство сохраняет его и запускает проверку.':'Передача файла на устройство'});}};xhr.onload=()=>{uploadXHR=null;let data;try{data=JSON.parse(xhr.responseText);}catch(_){reject(Error('Устройство не подтвердило завершение загрузки'));return;}if(xhr.status>=200&&xhr.status<300)resolve(data);else reject(Error(data.error||'Ошибка загрузки'));};xhr.onerror=()=>{uploadXHR=null;reject(Error('Соединение прервано во время загрузки'));};xhr.onabort=()=>{uploadXHR=null;reject(Error('Загрузка отменена'));};xhr.send(file);});updateTicket.lastPhase='staging';saveTicket();message('Файл на устройстве. Идёт проверка и установка прошивки.');pollUpdate();
 }catch(error){uploadXHR=null;if(updateTicket){paintUpdate({phase:'error',percent:updateTicket.lastPercent||0,detail:error.message});pollUpdate();}else $('updateSubmit').disabled=false;throw error;}
}));
on('updateClear','click',()=>{if(updateTimer)clearTimeout(updateTimer);if(updateTicket)write(sessionStorage,'printserver-update-hidden',updateTicket.id);updateTicket=null;sessionStorage.removeItem('printserver-update-v2');show('updatePanel',false);show('updateMini',false);if($('updateSubmit'))$('updateSubmit').disabled=false;if($('bundle')){$('bundle').disabled=false;$('bundle').value='';}});
window.addEventListener('beforeunload',event=>{if(uploadXHR){event.preventDefault();event.returnValue='';}});
async function refreshStatus(){const status=await api('/api/status');text('space',`Свободно ${(status.free/1024**3).toFixed(2)} ГиБ из ${(status.total/1024**3).toFixed(2)} ГиБ`);text('version','Прошивка '+status.version);return status;}
async function overview(){const [status,system,guests]=await Promise.all([refreshStatus(),api('/api/system/status'),loadGuests()]);text('overviewVersion',status.version);text('overviewSpace',(status.free/1024**3).toFixed(2)+' ГиБ');text('overviewSessions',guests.active_count);text('overviewValidation',({confirmed:'Подтверждена',stabilizing:'Проверка · '+system.validation.remaining+' сек.',waiting:'Ожидание служб',starting:'Ожидание проверки',failed:'Проверка не пройдена'})[system.validation.state]||'—');}
async function boot(){
 state=await api('/api/bootstrap');csrf=state.csrf;guestSession=state.guest_session;if(notificationContext!==guestSession){if(notificationContext){try{localStorage.removeItem('printserver-scan-options-v1:'+notificationContext);}catch(_){}}notifications=[];notificationContext=guestSession;try{localStorage.setItem('printserver-notification-context',guestSession);}catch(_){}saveNotifications();$('toastStack').replaceChildren();}
 text('sessionMode',state.admin?'Администратор root · доступ ко всему архиву':state.authenticated?'printserver · доступ ко всему архиву':'Гость этого компьютера · печать и сканирование без пароля · только сканы своего сеанса');if($('deviceName'))$('deviceName').value=state.device_name||'Компьютер';show('auth',!state.authenticated&&!state.admin);show('passwordForm',state.archive);show('rootSetupForm',state.archive&&state.root_setup_required);show('adminSetupHint',state.root_setup_required);text('authTitle',state.setup?'Задать пароль printserver':'Вход printserver');text('authHelp',state.setup?'Для доступа ко всему архиву, Samba и SSH.':'Для Samba и SSH используйте printserver и этот пароль.');if($('password'))$('password').autocomplete=state.setup?'new-password':'current-password';
 await refreshStatus();if(page==='print')await loadPrinter();if(page==='scan')await loadScanner();if(page==='scans')await loadFiles();if(page==='admin-sessions')await loadGuests();if(page==='admin-scans')await loadExplorer();if(page==='admin-overview')await overview();await restoreUpdate();
 const pending=read(sessionStorage,'printserver-job-v2',null);if(pending&&!monitoring&&(pending.owner===guestSession||state.archive)){try{const job=await api('/api/jobs/'+pending.id);monitor(job).catch(e=>message(e.message,true));}catch(_){sessionStorage.removeItem('printserver-job-v2');}}
}
setInterval(async()=>{if(document.visibilityState!=='visible')return;try{const fresh=await api('/api/bootstrap');csrf=fresh.csrf;if(guestSession&&fresh.guest_session!==guestSession){location.reload();return;}if(page.startsWith('admin-')&&page!=='admin-login'&&!fresh.admin&&!uploadXHR){location.reload();return;}if(page==='admin-sessions'&&fresh.admin)await loadGuests();}catch(_){}},15000);
boot().catch(error=>{message(error.message,true);if(updateTicket)pollUpdate();});
