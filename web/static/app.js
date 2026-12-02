'use strict';
const $ = id => document.getElementById(id);
let csrf='', setup=false, profiles=[], archive=false, guestSession='';
const notificationKey='printserver-notifications-v1';
let notifications=[], notificationContext='';
try{notificationContext=localStorage.getItem('printserver-notification-context')||'';}catch(_){}
try{notifications=JSON.parse(localStorage.getItem(notificationKey)||'[]');if(!Array.isArray(notifications))notifications=[];}catch(_){notifications=[];}
function saveNotifications(){try{localStorage.setItem(notificationKey,JSON.stringify(notifications));}catch(_){}renderNotifications();}
function renderNotifications(){
 const count=notifications.filter(n=>!n.read).length;$('notificationsCount').textContent=String(count);$('notificationsCount').hidden=!count;
 $('notificationsList').replaceChildren();
 if(!notifications.length){$('notificationsList').textContent='Уведомлений пока нет.';return;}
 for(const item of notifications){const row=document.createElement('article');row.className='notification-item'+(item.error?' error':'')+(!item.read?' unread':'');
  const time=document.createElement('time');time.textContent=new Date(item.time).toLocaleString();const text=document.createElement('p');text.textContent=item.text;
  row.append(time,text);$('notificationsList').append(row);}
}
function message(text,error=false){
 if(!text)return;
 const item={text:String(text),error,time:Date.now(),read:!$('notificationsPanel').hidden&&document.visibilityState==='visible'};notifications.unshift(item);notifications=notifications.slice(0,100);saveNotifications();
 const toast=document.createElement('div');toast.className='toast'+(error?' error':'');toast.setAttribute('role',error?'alert':'status');
 const content=document.createElement('span');content.textContent=item.text;const close=document.createElement('button');close.type='button';close.className='toast-close';close.textContent='×';close.setAttribute('aria-label','Закрыть уведомление');close.onclick=()=>toast.remove();toast.append(content,close);$('toastStack').append(toast);
 while($('toastStack').children.length>4)$('toastStack').firstChild.remove();
 setTimeout(()=>toast.remove(),error?10000:6000);
}
$('notificationsToggle').onclick=()=>{const open=$('notificationsPanel').hidden;$('notificationsPanel').hidden=!open;$('notificationsToggle').setAttribute('aria-expanded',String(open));if(open){notifications.forEach(n=>n.read=true);saveNotifications();}};
$('notificationsClose').onclick=()=>{$('notificationsPanel').hidden=true;$('notificationsToggle').setAttribute('aria-expanded','false');};
$('notificationsRead').onclick=()=>{notifications.forEach(n=>n.read=true);saveNotifications();};
$('notificationsClear').onclick=()=>{notifications=[];saveNotifications();};
document.addEventListener('keydown',event=>{if(event.key==='Escape')$('notificationsClose').click();});
renderNotifications();
async function api(path, options={}) {
  const headers={'X-CSRF-Token':csrf,...options.headers};
  if(options.json!==undefined) { headers['Content-Type']='application/json'; options.body=JSON.stringify(options.json); delete options.json; }
  const response=await fetch(path,{...options,headers});
  const data=await response.json();
  if(!response.ok) throw Error(data.error||response.statusText);
  return data;
}
const safe=action=>async event=>{event?.preventDefault();try{await action(event);}catch(error){message(error.message,true);}};
function options(id,values,label=x=>x){$(id).replaceChildren(...values.map(value=>{const option=document.createElement('option');option.value=String(value);option.textContent=label(value);return option;}));}
async function boot(){
 const state=await api('/api/bootstrap'); csrf=state.csrf; setup=state.setup; archive=state.archive;guestSession=state.guest_session;
 if(notificationContext!==guestSession){notifications=[];notificationContext=guestSession;try{localStorage.setItem('printserver-notification-context',guestSession);}catch(_){}saveNotifications();$('toastStack').replaceChildren();}
 $('deviceName').value=state.device_name||'Компьютер';
 $('auth').hidden=state.authenticated||state.admin;
 $('passwordForm').hidden=!archive;$('rootPasswordForm').hidden=!state.admin;
 $('system').hidden=!state.admin;$('rootLogin').hidden=state.admin||state.root_setup_required;
 $('rootSetupForm').hidden=!archive||!state.root_setup_required;
 $('archiveTitle').textContent=archive?'Все сохранённые сканы':'Сканы этого сеанса';
 $('sessionMode').textContent=state.admin?'Вход root: весь архив и управление системой.':state.authenticated?'Вход printserver: весь архив.':'Гость этого компьютера: без пароля. Сеанс сохраняется в браузере; доступны только собственные сканы.';
 $('authTitle').textContent=setup?'Задать пароль printserver':'Вход printserver';
 $('authHelp').textContent=setup?'Необязательная настройка для доступа ко всему архиву, Samba и SSH.':'Для Samba и SSH используйте имя printserver и этот пароль.';
 $('password').autocomplete=setup?'new-password':'current-password';
 await refreshStatus(); await files(); await loadScanner();
 if(state.admin)await loadGuests();
 await loadPrinter();
}
async function loadPrinter(){
 $('printSubmit').disabled=true;
 try{const p=await api('/api/printer');$('printerModel').textContent=p.model+(p.accepting?' · готов':' · не принимает задания');
  const o=p.options;const copies=Number($('printCopies').value)||1;$('printCopies').min=String(o.copies_min);$('printCopies').max=String(o.copies_max);$('printCopies').value=String(Math.min(o.copies_max,Math.max(o.copies_min,copies)));$('printCopies').disabled=o.copies_min===o.copies_max;
  const labels={3:'Черновое',4:'Обычное',5:'Высокое',auto:'Автоматически',color:'Цветная',monochrome:'Чёрно-белая','auto-monochrome':'Автоматически, чёрно-белая','bi-level':'Чёрно-белая без полутонов','one-sided':'Односторонняя','two-sided-long-edge':'Двусторонняя · длинный край','two-sided-short-edge':'Двусторонняя · короткий край'};
  for(const [id,values,selected] of [['printQuality',o.qualities,o.quality_default],['printColor',o.color_modes,o.color_default],['printSides',o.sides,o.sides_default]]){
   const previous=$(id).value;$(id+'Field').hidden=!values.length;options(id,values,v=>labels[v]||String(v));if(values.map(String).includes(previous))$(id).value=previous;else if(values.includes(selected))$(id).value=String(selected);$(id).disabled=values.length<2;
  }
  $('printOptionsHint').textContent='Показаны только режимы, заявленные подключённым принтером.';$('printSubmit').disabled=!p.accepting;
 }catch(e){$('printerModel').textContent=e.message;$('printOptionsHint').textContent='Проверьте подключение принтера.';}
}
$('printRefresh').onclick=safe(loadPrinter);
$('authForm').onsubmit=safe(async()=>{const result=await api(setup?'/api/setup':'/api/login',{method:'POST',json:{password:$('password').value}});csrf=result.csrf;$('password').value='';message('');await boot();});
async function refreshStatus(){const status=await api('/api/status');$('space').textContent=`Свободно ${(status.free/1024**3).toFixed(2)} ГиБ из ${(status.total/1024**3).toFixed(2)} ГиБ`;$('version').textContent=`Прошивка ${status.version}`;}
async function loadScanner(){
 $('scanButton').disabled=true;$('previewButton').disabled=true;
 try{const caps=await api('/api/capabilities');profiles=caps.profiles;$('model').textContent=caps.model;options('profile',profiles.map((p,i)=>i),i=>`${profiles[i].source} · профиль ${i+1}`);profileChanged();$('scanButton').disabled=false;$('previewButton').disabled=false;}
 catch(error){$('model').textContent=`Сканер недоступен: ${error.message}`;}
}
function profileChanged(){
 const p=profiles[Number($('profile').value)];if(!p)return;
 options('mode',p.modes);options('format',p.formats);
 const resolutions=p.resolutions.map(r=>r.join('x'));if(p.ranges.length)resolutions.push('custom');
 options('resolution',resolutions,r=>r==='custom'?'Задать из диапазона':r.replace('x',' × ')+' dpi');
 const preferred=p.resolutions.find(r=>r[0]===300&&r[1]===300);if(preferred)$('resolution').value=preferred.join('x');
 if(p.formats.includes('image/jpeg'))$('format').value='image/jpeg';
 $('ranges').textContent=p.ranges.map(r=>`X: ${r[0].Min}–${r[0].Max}, шаг ${r[0].Step}; Y: ${r[1].Min}–${r[1].Max}, шаг ${r[1].Step} dpi`).join(' / ');
 if(p.ranges.length){$('dpiX').value=p.ranges[0][0].Min;$('dpiY').value=p.ranges[0][1].Min;}
 resolutionChanged();
}
function resolutionChanged(){$('customResolution').hidden=$('resolution').value!=='custom';}
$('profile').onchange=profileChanged;$('resolution').onchange=resolutionChanged;
async function monitor(job){
 $('jobState').textContent=`Выполняется: ${job.kind}…`;
 while(job.status==='running'){await new Promise(r=>setTimeout(r,1500));job=await api('/api/jobs/'+job.id);}
 if(job.status==='error'){$('jobState').textContent='Ошибка задания';throw Error(job.error);}
 $('jobState').textContent='Готово';
 if(job.file){
  const url='/api/scans/'+encodeURIComponent(job.file);$('download').href=url;$('download').download=job.file;$('download').textContent='Скачать '+job.file;$('download').hidden=false;
  $('preview').replaceChildren();
  if(job.file){const element=document.createElement(job.file.endsWith('.pdf')?'iframe':'img');element.src=url+'?inline=1';element.title='Предпросмотр скана';element.alt='Предпросмотр скана';$('preview').append(element);}
  await files();await refreshStatus();
 }
 if(job.hex!==undefined)$('ippResponse').textContent=`HTTP ${job.http_status}\n${job.hex}`;
 if(job.reboot_required)message('Обновление установлено. Нажмите «Перезагрузить», чтобы запустить новый слот.');
 return job;
}
async function scan(preview){
 const p=profiles[Number($('profile').value)];if(!p)throw Error('Сначала найдите сканер');
 const [x,y]=$('resolution').value==='custom'?[Number($('dpiX').value),Number($('dpiY').value)]:$('resolution').value.split('x').map(Number);
 $('scanButton').disabled=true;$('previewButton').disabled=true;
 try{await monitor(await api('/api/scan',{method:'POST',json:{profile:p.id,mode:$('mode').value,format:$('format').value,x,y,preview}}));}
 finally{$('scanButton').disabled=false;$('previewButton').disabled=false;}
}
$('scanForm').onsubmit=safe(()=>scan(false));$('previewButton').onclick=safe(()=>scan(true));$('refresh').onclick=safe(loadScanner);
function showScan(file){
 $('preview').replaceChildren();
 const url='/api/scans/'+encodeURIComponent(file.name)+'?inline=1';
 if(file.name.endsWith('.pdf')){const frame=document.createElement('iframe');frame.src=url;frame.title='Полный скан PDF';$('preview').append(frame);}
 else if(/\.(jpg|png)$/.test(file.name)){const img=document.createElement('img');img.src=url;img.alt=file.preview?'Предпросмотр':'Полный скан';$('preview').append(img);}
 else message('Этот формат можно скачать и открыть отдельной программой.');
 $('scan').scrollIntoView({behavior:'smooth'});
}
async function files(){
 const data=await api('/api/scans');$('files').replaceChildren();
 if(!data.length){$('files').textContent=archive?'Архив пока пуст.':'В этом сеансе ещё нет сканов.';return;}
 for(const file of data){
  const row=document.createElement('div');row.className='file';
  const link=document.createElement('a');link.textContent=(file.preview?'Предпросмотр · ':'Полный скан · ')+file.name;link.href='/api/scans/'+encodeURIComponent(file.name);link.download=file.name;
  const info=document.createElement('span');info.textContent=(file.bytes/1024**2).toFixed(2)+' МиБ';
  const view=document.createElement('button');view.className='quiet';view.textContent='Посмотреть';view.onclick=()=>showScan(file);
  const remove=document.createElement('button');remove.className='quiet';remove.textContent='Удалить';remove.onclick=safe(async()=>{if(confirm('Удалить '+file.name+'?')){await api(link.getAttribute('href'),{method:'DELETE'});await files();await refreshStatus();}});
  row.append(link,info,view,remove);$('files').append(row);
 }
}
$('refreshFiles').onclick=safe(files);
$('printerLink').href='http://'+(location.hostname.includes(':')?'['+location.hostname+']':location.hostname)+':60000/';
$('ippForm').onsubmit=safe(async()=>{await monitor(await api('/api/ipp',{method:'POST',json:{hex:$('ippHex').value}}));});
$('passwordForm').onsubmit=safe(async()=>{
 const button=$('passwordForm').querySelector('button');button.disabled=true;$('userPasswordState').textContent='Сохраняю пароль…';message('Сохраняю пароль printserver…');
 try{await api('/api/password',{method:'POST',json:{password:$('newPassword').value}});$('newPassword').value='';$('userPasswordState').textContent='Пароль printserver сохранён. Пароль root не изменён.';message('Пароль printserver сохранён. Пароль root не изменён.');}
 catch(e){$('userPasswordState').textContent='Ошибка: '+e.message;throw e;}
 finally{button.disabled=false;}
});
$('logout').onclick=safe(async()=>{await api('/api/logout',{method:'POST',json:{}});$('download').hidden=true;$('preview').replaceChildren();$('jobState').textContent='';notifications=[];saveNotifications();$('toastStack').replaceChildren();await boot();message('Начат новый гостевой сеанс');});
$('resetForm').onsubmit=safe(async()=>{await api('/api/reset',{method:'POST',json:{confirmation:$('resetConfirmation').value}});message('Сброс запрошен. После перезагрузки откройте страницу заново.');});
$('reboot').onclick=safe(async()=>{await api('/api/reboot',{method:'POST',json:{}});message('Перезагрузка. Откройте страницу снова через минуту.');});
$('updateForm').onsubmit=safe(async()=>{const file=$('bundle').files[0];if(!file)return;message('Загрузка обновления…');const job=await api('/api/update',{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file});message('Загрузка завершена. RAUC проверяет и устанавливает обновление.');await monitor(job);});

$('printForm').onsubmit=safe(async()=>{const file=$('printFile').files[0];if(!file)return;
 const params=new URLSearchParams({copies:$('printCopies').value});for(const [key,id] of [['quality','printQuality'],['color','printColor'],['sides','printSides']])if($(id).value)params.set(key,$(id).value);
 $('printSubmit').disabled=true;
 try{const job=await api('/api/print?'+params,{method:'POST',headers:{'Content-Type':'application/pdf','X-Filename':encodeURIComponent(file.name)},body:file});message('Документ готовится к печати…');await monitor(job);message('МФУ приняло задание печати');}
 finally{await loadPrinter();}
});
$('rootLoginForm').onsubmit=safe(async()=>{const r=await api('/api/admin/login',{method:'POST',json:{password:$('rootLoginPassword').value}});csrf=r.csrf;$('rootLoginPassword').value='';await boot();});
$('rootSetupForm').onsubmit=safe(async()=>{await api('/api/root/setup',{method:'POST',json:{password:$('firstRootPassword').value}});$('firstRootPassword').value='';message('Пароль root задан отдельно. Войдите как root для управления.');await boot();});
$('rootPasswordForm').onsubmit=safe(async()=>{await api('/api/root/password',{method:'POST',json:{password:$('newRootPassword').value}});$('newRootPassword').value='';message('Пароль root изменён. Пароль printserver сохранён.');});

async function loadGuests(){
 const data=await api('/api/admin/guests');$('guestLifetime').value=String(data.guest_ttl_seconds/60);$('guestSessions').replaceChildren();
 if(!data.sessions.length){$('guestSessions').textContent='Гостевых сеансов пока нет.';return;}
 for(const item of data.sessions){const row=document.createElement('article');row.className='notification-item';
  const name=document.createElement('strong');name.textContent=item.name+' · '+item.address;const info=document.createElement('p');info.className='hint';info.textContent='Создан: '+new Date(item.created*1000).toLocaleString()+' · '+(item.expires?'До: '+new Date(item.expires*1000).toLocaleString():'Только ручное завершение');
  const end=document.createElement('button');end.className='quiet';end.textContent='Завершить сеанс';end.onclick=safe(async()=>{await api('/api/admin/guests/'+encodeURIComponent(item.id)+'/end',{method:'POST',json:{}});message('Гостевой сеанс завершён');await loadGuests();});row.append(name,info,end);$('guestSessions').append(row);
 }
}
$('deviceForm').onsubmit=safe(async()=>{await api('/api/device/name',{method:'POST',json:{name:$('deviceName').value}});message('Название этого компьютера сохранено');});
$('guestPolicyForm').onsubmit=safe(async()=>{const minutes=Number($('guestLifetime').value);await api('/api/admin/settings',{method:'POST',json:{guest_ttl_seconds:minutes*60}});message(minutes?'Срок гостевого сеанса: '+minutes+' мин.':'Гостевые сеансы завершаются только вручную');await loadGuests();});
$('refreshGuests').onclick=safe(loadGuests);
setInterval(async()=>{if(document.visibilityState!=='visible')return;try{const state=await api('/api/bootstrap');csrf=state.csrf;if(guestSession&&state.guest_session!==guestSession)location.reload();}catch(_){}},30000);
boot().catch(error=>message(error.message,true));
