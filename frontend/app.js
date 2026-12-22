const $=id=>document.getElementById(id);let chats=[],active=null,sending=false,registerMode=false,currentController=null;
async function api(url,opts={}){const r=await fetch(url,{credentials:"same-origin",...opts,headers:{"Content-Type":"application/json",...(opts.headers||{})}});const d=await r.json().catch(()=>({}));if(!r.ok)throw Error(d.detail||"Сейчас недоступно");return d}
function showAuth(reg){registerMode=reg;$("authTitle").textContent=reg?"Создать аккаунт":"Вход";$("authDescription").textContent=reg?"Создай личный аккаунт. Твои чаты и настройки будут отдельно от других пользователей.":"Войди в свой аккаунт, чтобы открыть личные чаты и настройки.";$("authSubmit").textContent=reg?"Создать аккаунт":"Войти";$("authSwitch").textContent=reg?"Уже есть аккаунт? Войти":"Нет аккаунта? Создать аккаунт";$("password").autocomplete=reg?"new-password":"current-password";$("authScreen").classList.remove("hidden")}
async function refreshServiceStatus(){const el=$("serviceStatus");if(!el)return;try{const r=await fetch("/api/health",{cache:"no-store"});if(!r.ok)throw Error();const s=await r.json();el.className=s.model?"status-online":"status-model-offline";el.textContent=s.model?"AI доступен":"Модель недоступна";}catch{el.className="status-server-offline";el.textContent="Сервер недоступен";}}
async function init(){try{const m=await api("/api/me");$("settingsAccountName").textContent=m.username;$("authScreen").classList.add("hidden");await loadPreferences();await loadChats()}catch{showAuth(false)}}
$("authSwitch").onclick=()=>{ $("authError").textContent=""; $("authForm").reset(); showAuth(!registerMode) };
$("authForm").onsubmit=async e=>{e.preventDefault();$("authError").textContent="";const x={username:$("username").value.trim(),password:$("password").value};try{await api(registerMode?"/api/auth/register":"/api/auth/login",{method:"POST",body:JSON.stringify(x)});$("settingsAccountName").textContent=x.username;$("authScreen").classList.add("hidden");await loadPreferences();await loadChats()}catch(err){$("authError").textContent=err.message}};
async function loadChats(){chats=await api("/api/chats");draw();if(active&&chats.some(c=>c.id===active))await openChat(active);else if(chats.length)await openChat(chats[0].id);else await newChat()}
function draw(){ $("chatList").replaceChildren();chats.forEach(c=>{const row=document.createElement("div");row.className="chat-entry";const b=document.createElement("button");b.className="chat-item"+(c.id===active?" active":"");b.textContent=c.title;b.title=c.title;b.onclick=()=>openChat(c.id);const more=document.createElement("button");more.className="chat-more";more.type="button";more.textContent="···";more.title="Действия с чатом";more.setAttribute("aria-label","Действия с чатом: "+c.title);more.onclick=e=>{e.stopPropagation();document.querySelectorAll(".chat-menu").forEach(m=>m.remove());const menu=document.createElement("div");menu.className="chat-menu";const pin=document.createElement("button");pin.textContent=c.pinned?"📌 Открепить":"📌 Закрепить";pin.onclick=async()=>{try{await api("/api/chats/"+encodeURIComponent(c.id)+"/pin",{method:"PUT",body:JSON.stringify({pinned:!c.pinned})});chats=await api("/api/chats");draw()}catch(err){alert(err.message)}};const del=document.createElement("button");del.textContent="Удалить";del.className="danger";del.onclick=()=>deleteChat(c.id);menu.append(pin,del);row.append(menu)};row.append(b,more);$("chatList").append(row)})}
async function deleteChat(id){const chat=chats.find(c=>c.id===id);if(!chat)return;if(!confirm("Удалить чат «"+chat.title+"»? Все сообщения и прикреплённые к нему файлы будут удалены."))return;try{await api("/api/chats/"+encodeURIComponent(id),{method:"DELETE"});chats=chats.filter(c=>c.id!==id);if(active===id){active=null;if(chats.length)await openChat(chats[0].id);else await newChat()}else draw()}catch(err){alert(err.message||"Не удалось удалить чат")}}
async function newChat(){const c=await api("/api/chats",{method:"POST",body:JSON.stringify({title:"Новый чат"})});chats.unshift(c);active=c.id;draw();$("currentTitle").textContent=c.title;$("messages").replaceChildren();$("welcome").classList.remove("hidden");closeSidebar()}
async function openChat(id){active=id;const c=chats.find(x=>x.id===id);$("currentTitle").textContent=c?.title||"Чат";const rows=await api("/api/chats/"+id+"/messages");$("messages").replaceChildren();$("welcome").classList.toggle("hidden",rows.length>0);rows.forEach(render);draw();closeSidebar()}
function renderMarkdown(target,content){
 const source=String(content??"");
 if(!window.marked||!window.DOMPurify){target.textContent=source;return}
 try{
  const html=window.marked.parse(source,{gfm:true,breaks:false});
  target.innerHTML=window.DOMPurify.sanitize(html,{USE_PROFILES:{html:true}});
  target.querySelectorAll("pre code").forEach(code=>{
   if(window.hljs)window.hljs.highlightElement(code);
   const pre=code.parentElement;
   if(pre&&!pre.querySelector(".code-copy")){
    const copy=document.createElement("button");copy.className="code-copy";copy.type="button";copy.textContent="Копировать код";copy.onclick=async()=>{try{await navigator.clipboard.writeText(code.innerText);copy.textContent="Скопировано";setTimeout(()=>copy.textContent="Копировать код",1400)}catch{copy.textContent="Не удалось"}};
    pre.append(copy);
   }
  });
 }catch{target.textContent=source}
}
function render(m){$("welcome").classList.add("hidden");const row=document.createElement("article");row.className="message "+(m.role==="user"?"user":"assistant");const av=document.createElement("div");av.className="avatar";av.textContent=m.role==="user"?"Я":"AI";const body=document.createElement("div");body.className="message-body";const bubble=document.createElement("div");bubble.className="bubble markdown";renderMarkdown(bubble,m.content);body.append(bubble);if(m.role==="assistant"){const a=document.createElement("div");a.className="message-actions";const b=document.createElement("button");b.className="copy";b.textContent="Копировать";b.onclick=()=>navigator.clipboard.writeText(bubble.innerText);a.append(b);body.append(a)}row.append(av,body);$("messages").append(row);$("conversation").scrollTop=$("conversation").scrollHeight;return bubble}
$("newChat").onclick=()=>{if(currentController)currentController.abort();newChat()};$("stopBtn").onclick=()=>{if(currentController)currentController.abort()};
$("composer").onsubmit=async e=>{
 e.preventDefault();
 const content=$("prompt").value.trim();
 if(!content||sending||!active)return;
 sending=true;currentController=new AbortController();
 $("sendBtn").classList.add("hidden");$("stopBtn").classList.remove("hidden");
 $("prompt").value="";$("prompt").style.height="auto";
 render({role:"user",content});
 const bubble=render({role:"assistant",content:"…"});
 let full="",completed=false;
 try{
  const response=await fetch("/api/chats/"+encodeURIComponent(active)+"/messages",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json"},body:JSON.stringify({content}),signal:currentController.signal});
  if(!response.ok){const err=await response.json().catch(()=>({}));throw Error(err.detail||"Сейчас недоступно")}
  const reader=response.body.getReader(),decoder=new TextDecoder();let buffer="";
  while(true){
   const part=await reader.read();
   if(part.done)break;
   buffer+=decoder.decode(part.value,{stream:true});
   const frames=buffer.split(/\r?\n\r?\n/);buffer=frames.pop()||"";
   for(const frame of frames){
    const line=frame.split(/\r?\n/).find(v=>v.startsWith("data:"));
    if(!line)continue;
    let event;try{event=JSON.parse(line.slice(5).trim())}catch{continue}
    if(event.type==="delta"){full+=event.content;renderMarkdown(bubble,full);$("conversation").scrollTop=$("conversation").scrollHeight}
    else if(event.type==="done")completed=true;
    else if(event.type==="error")throw Error(event.message||"Ошибка генерации");
   }
  }
  if(!currentController.signal.aborted&&!completed)throw Error("Поток ответа завершился неожиданно");
  if(completed){chats=await api("/api/chats");const c=chats.find(x=>x.id===active);if(c)$("currentTitle").textContent=c.title;draw()}
  else $("availability").textContent="Генерация остановлена";
 }catch(err){
  if(err.name==="AbortError"){$("availability").textContent="Генерация остановлена"}
  else{const message=err.name==="TypeError"?"Модель сейчас недоступна. Запустите её в LM Studio и попробуйте ещё раз.":(err.message||"Модель сейчас недоступна. Проверьте LM Studio и попробуйте ещё раз.");$("availability").textContent=message;if(!full)bubble.textContent=message}
 }finally{
  currentController=null;sending=false;$("stopBtn").classList.add("hidden");$("sendBtn").classList.remove("hidden");$("prompt").focus();
 }
};
$("prompt").oninput=()=>{$("prompt").style.height="auto";$("prompt").style.height=Math.min($("prompt").scrollHeight,180)+"px"};$("prompt").onkeydown=e=>{if(e.key==="Enter"&&!e.shiftKey){e.preventDefault();$("composer").requestSubmit()}};
$("fileInput").onchange=async e=>{const f=e.target.files[0];if(!f)return;if(f.size>10485760){$("availability").textContent="Максимальный размер файла — 10 МБ";e.target.value="";return}const fd=new FormData();fd.append("file",f);try{const r=await fetch("/api/chats/"+active+"/files",{method:"POST",body:fd,credentials:"same-origin"});if(!r.ok)throw Error();$("attachmentRow").textContent=f.name+" — сохранён"}catch{$("availability").textContent="Сейчас недоступно"}e.target.value=""};
$("logout").onclick=async()=>{await api("/api/auth/logout",{method:"POST"});location.reload()};$("logoutAll").onclick=async()=>{await api("/api/auth/logout-all",{method:"POST"});location.reload()};
function openSide(){$("sidebar").classList.add("open");$("scrim").classList.add("show")}function closeSidebar(){$("sidebar").classList.remove("open");$("scrim").classList.remove("show")}$("openSidebar").onclick=()=>{if(window.matchMedia("(max-width:700px)").matches){openSide()}else{document.querySelector(".shell").classList.toggle("sidebar-collapsed");localStorage.setItem("ai-sidebar-hidden",document.querySelector(".shell").classList.contains("sidebar-collapsed")?"1":"0")}};$("closeSidebar").onclick=closeSidebar;$("scrim").onclick=closeSidebar;$("sidebarSettings").onclick=e=>{e.stopPropagation();$("sidebarMenu").classList.toggle("hidden")};$("historyToggle").onclick=()=>{const collapsed=$("chatList").classList.toggle("history-collapsed");$("historyToggle").setAttribute("aria-expanded",String(!collapsed));localStorage.setItem("ai-history-collapsed",collapsed?"1":"0")};if(localStorage.getItem("ai-history-collapsed")==="1"){$("chatList").classList.add("history-collapsed");$("historyToggle").setAttribute("aria-expanded","false")}document.querySelectorAll("[data-side-action]").forEach(b=>b.onclick=()=>{const action=b.dataset.sideAction;$("sidebarMenu").classList.add("hidden");if(action==="settings"){closeSidebar();openSettings();showSettingsPage("appearance")}else if(action==="account"){closeSidebar();openSettings();showSettingsPage("account")}else if(action==="theme"){applyTheme(document.documentElement.dataset.theme!=="light")}else{alert(({limits:"Лимиты использования пока не подключены.",shortcuts:"Сочетания клавиш пока не настроены.",privacy:"Чаты и настройки хранятся на домашнем компьютере. Управление данными можно добавить позже.",help:"Это личный интерфейс AI. Для работы локальной модели домашний компьютер должен быть включён."})[action]||"Сейчас недоступно")}});document.addEventListener("click",e=>{if(!e.target.closest(".sidebar-footer"))$("sidebarMenu").classList.add("hidden");if(!e.target.closest(".chat-entry"))document.querySelectorAll(".chat-menu").forEach(m=>m.remove())});if(localStorage.getItem("ai-sidebar-hidden")==="1"&&!window.matchMedia("(max-width:700px)").matches)document.querySelector(".shell").classList.add("sidebar-collapsed");
const effortNames=["Выкл","Низкий","Средний","Высокий"];
function updateEffortLabel(){const value=Number($("aiEffort").value);$("aiEffortLabel").textContent=effortNames[value]||effortNames[1];const progress=(value/3)*100;const slider=$("effortSlider");slider.style.setProperty("--effort-progress",progress+"%");slider.classList.toggle("is-max",value===3)}
$("aiEffort").oninput=updateEffortLabel;
$("quickAiToggle").onclick=()=>{const panel=$("quickAiPanel"),open=panel.classList.contains("hidden");panel.classList.toggle("hidden",!open);$("quickAiToggle").setAttribute("aria-expanded",String(open))};
document.addEventListener("click",e=>{if(!$("quickAiPanel").contains(e.target)&&!$("quickAiToggle").contains(e.target)){$("quickAiPanel").classList.add("hidden");$("quickAiToggle").setAttribute("aria-expanded","false")}});
async function persistQuickAi(){try{await api("/api/preferences",{method:"PUT",body:JSON.stringify({mode:$("aiMode").value,style:$("aiStyle").value,detail:$("aiDetail").value,autonomy:$("aiAutonomy").value,custom_instructions:$("aiInstructions").value,model_id:$("aiModel").value,effort:Number($("aiEffort").value)})})}catch(e){console.warn("Не удалось сохранить параметры AI:",e.message)}}
$("aiModel").onchange=persistQuickAi;
$("aiEffort").onchange=persistQuickAi;
async function loadModelChoices(selected=""){const select=$("aiModel");try{const data=await api("/api/models");select.replaceChildren(new Option("Модель по умолчанию",""));(data.models||[]).forEach(m=>select.add(new Option(m.id,m.id)));if(selected&&[...select.options].some(o=>o.value===selected))select.value=selected;else select.value="";select.title=data.available?"Список получен из LM Studio":"LM Studio сейчас недоступна"}catch{select.title="Не удалось получить список моделей LM Studio"}}
async function loadPreferences(){try{const p=await api("/api/preferences");$("aiMode").value=p.mode||"general";$("aiStyle").value=p.style;$("aiDetail").value=p.detail;$("aiAutonomy").value=p.autonomy;$("aiInstructions").value=p.custom_instructions||"";$("aiEffort").value=String(p.effort??1);updateEffortLabel();await loadModelChoices(p.model_id||"")}catch{await loadModelChoices()}}
$("savePreferences").onclick=async()=>{const b=$("savePreferences"),status=$("preferencesStatus");b.disabled=true;status.textContent="Сохраняю…";try{await api("/api/preferences",{method:"PUT",body:JSON.stringify({mode:$("aiMode").value,style:$("aiStyle").value,detail:$("aiDetail").value,autonomy:$("aiAutonomy").value,custom_instructions:$("aiInstructions").value,model_id:$("aiModel").value,effort:Number($("aiEffort").value)})});status.textContent="Сохранено"}catch(e){status.textContent=e.message||"Не удалось сохранить"}finally{b.disabled=false}};
function openSettings(){$("settingsModal").classList.remove("hidden");showSettingsPage("appearance")}function closeSettings(){$("settingsModal").classList.add("hidden")}function showSettingsPage(page){document.querySelectorAll("[data-settings-page]").forEach(b=>b.classList.toggle("active",b.dataset.settingsPage===page));document.querySelectorAll("[data-settings-panel]").forEach(p=>p.classList.toggle("active",p.dataset.settingsPanel===page))}document.querySelectorAll("[data-settings-page]").forEach(b=>b.addEventListener("click",()=>showSettingsPage(b.dataset.settingsPage)));$("closeSettings").onclick=closeSettings;$("settingsModal").onclick=e=>{if(e.target===$("settingsModal"))closeSettings()};
function applyTheme(light){document.documentElement.dataset.theme=light?"light":"dark";document.body.classList.toggle("theme-light",light);localStorage.setItem("ai-theme",light?"light":"dark");$("themeToggle").innerHTML=light?"<span aria-hidden='true'>☾</span> Переключить на тёмную тему":"<span aria-hidden='true'>☼</span> Переключить на светлую тему"}$("themeToggle").onclick=()=>applyTheme(document.documentElement.dataset.theme!=="light");applyTheme(localStorage.getItem("ai-theme")==="light");
function applyAccent(value){const root=document.documentElement;const palettes={violet:{accent:"#a18fff",soft:"#29243f",bubble:"#24213a",brand:"linear-gradient(140deg,#b9aaff,#6552d9)"},blue:{accent:"#70a8ff",soft:"#202f49",bubble:"#202d43",brand:"linear-gradient(140deg,#a4d0ff,#397bd4)"},teal:{accent:"#60d6c3",soft:"#203c39",bubble:"#203a36",brand:"linear-gradient(140deg,#a0f0df,#269b89)"},none:{accent:"#9699a3",soft:"#292b32",bubble:"#24262d",brand:"linear-gradient(140deg,#b6b8bf,#686b74)"}};const p=palettes[value]||palettes.violet;root.style.setProperty("--accent",p.accent);root.style.setProperty("--soft",p.soft);root.style.setProperty("--bubble-user",p.bubble);root.style.setProperty("--brand-gradient",p.brand);root.dataset.accent=value;localStorage.setItem("ai-accent",value)}$("accent").onchange=e=>applyAccent(e.target.value);const ac=localStorage.getItem("ai-accent")||"violet";$("accent").value=ac;applyAccent(ac);refreshServiceStatus();setInterval(refreshServiceStatus,5000);init();