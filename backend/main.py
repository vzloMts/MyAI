import os,secrets,sqlite3,time,asyncio,re,json,base64,mimetypes
from pathlib import Path
from urllib.parse import urlsplit
import httpx
from fastapi import FastAPI,HTTPException,Request,UploadFile,File,Depends
from fastapi.responses import FileResponse,StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel,Field
from dotenv import load_dotenv
from pwdlib import PasswordHash
from starlette.middleware.sessions import SessionMiddleware

ROOT=Path(__file__).resolve().parent.parent
load_dotenv(ROOT/".env")
DATA=Path(os.getenv("MYAI_DATA_DIR",str(ROOT/"data"))).resolve()
FILES=Path(os.getenv("MYAI_UPLOAD_DIR",str(ROOT/"uploads"))).resolve()
DB=DATA/"ai.sqlite3"; FRONT=ROOT/"frontend"; LIMIT=10*1024*1024
SECRET=os.getenv("MYAI_SESSION_SECRET","")
MODEL=os.getenv("LM_STUDIO_BASE_URL","http://127.0.0.1:1234/v1").rstrip("/")
MODEL_NAME=os.getenv("LM_STUDIO_MODEL","")
CONTEXT_LIMIT=max(8192,min(262144,int(os.getenv("MYAI_CONTEXT_TOKENS","32768"))))
CONTEXT_OUTPUT_RESERVE=min(4096,CONTEXT_LIMIT//4)
CONTEXT_INPUT_BUDGET=CONTEXT_LIMIT-CONTEXT_OUTPUT_RESERVE
if len(SECRET)<32: raise RuntimeError("Set MYAI_SESSION_SECRET (at least 32 characters).")
DATA.mkdir(parents=True,exist_ok=True); FILES.mkdir(parents=True,exist_ok=True)
hashing=PasswordHash.recommended()
app=FastAPI(title="AI")
app.add_middleware(SessionMiddleware,secret_key=SECRET,session_cookie="ai_session",same_site="strict",https_only=os.getenv("MYAI_HTTPS_ONLY","true").lower()=="true",max_age=2592000)

def db():
 c=sqlite3.connect(DB);c.row_factory=sqlite3.Row;c.execute("PRAGMA foreign_keys=ON");return c
with db() as c:
 c.executescript("""
 CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,username TEXT UNIQUE NOT NULL,password_hash TEXT NOT NULL,session_version INTEGER NOT NULL DEFAULT 0,created_at INTEGER NOT NULL);
 CREATE TABLE IF NOT EXISTS chats(id TEXT PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,title TEXT NOT NULL,created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL);
 CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT,chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,role TEXT NOT NULL CHECK(role IN ('user','assistant')),content TEXT NOT NULL,created_at INTEGER NOT NULL);
 CREATE TABLE IF NOT EXISTS uploads(id TEXT PRIMARY KEY,chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,original_name TEXT NOT NULL,stored_name TEXT NOT NULL,size INTEGER NOT NULL,created_at INTEGER NOT NULL);
 CREATE TABLE IF NOT EXISTS user_preferences(user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,mode TEXT NOT NULL DEFAULT 'general',style TEXT NOT NULL DEFAULT 'balanced',detail TEXT NOT NULL DEFAULT 'balanced',autonomy TEXT NOT NULL DEFAULT 'balanced',custom_instructions TEXT NOT NULL DEFAULT '',model_id TEXT NOT NULL DEFAULT '',effort INTEGER NOT NULL DEFAULT 1);
 """)
 pref_columns={r[1] for r in c.execute("PRAGMA table_info(user_preferences)").fetchall()}
 if "mode" not in pref_columns:c.execute("ALTER TABLE user_preferences ADD COLUMN mode TEXT NOT NULL DEFAULT 'general'")
 if "model_id" not in pref_columns:c.execute("ALTER TABLE user_preferences ADD COLUMN model_id TEXT NOT NULL DEFAULT ''")
 if "effort" not in pref_columns:c.execute("ALTER TABLE user_preferences ADD COLUMN effort INTEGER NOT NULL DEFAULT 1")
 columns={r[1] for r in c.execute("PRAGMA table_info(chats)").fetchall()}
 if "pinned" not in columns:c.execute("ALTER TABLE chats ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0")
attempts={}
generation_attempts={}
generation_lock=asyncio.Semaphore(1)
def rate_limit(req):
 ip=req.client.host if req.client else "unknown";now=time.time()
 attempts[ip]=[x for x in attempts.get(ip,[]) if now-x<900]
 if len(attempts[ip])>=8: raise HTTPException(429,"Слишком много попыток входа. Попробуй через 15 минут.")
 return ip
def rate_limit_generation(user_id):
 now=time.time();window=60
 recent=[x for x in generation_attempts.get(user_id,[]) if now-x<window]
 if len(recent)>=6:raise HTTPException(429,"Слишком много сообщений за короткое время. Подожди минуту.")
 recent.append(now);generation_attempts[user_id]=recent
 if len(generation_attempts)>1000:
  for key in list(generation_attempts)[:500]:generation_attempts.pop(key,None)
def auth(req:Request):
 uid=req.session.get("uid");ver=req.session.get("ver")
 if not uid: raise HTTPException(401,"Требуется вход")
 with db() as c:u=c.execute("SELECT id,username,session_version FROM users WHERE id=?",(uid,)).fetchone()
 if not u or u["session_version"]!=ver:req.session.clear();raise HTTPException(401,"Требуется вход")
 return u
class Credentials(BaseModel):
 username:str=Field(min_length=3,max_length=32,pattern=r"^[a-zA-Z0-9_.-]+$")
 password:str=Field(min_length=10,max_length=128)
class ChatData(BaseModel): title:str=Field(default="Новый чат",min_length=1,max_length=100)
class MessageData(BaseModel):
 content:str=Field(default="",max_length=30000)
 attachments:list[str]=Field(default_factory=list,max_length=20)
class PreferencesData(BaseModel):
 mode:str=Field(default="general",pattern=r"^(general|teacher|programmer|analyst|writer|critic)$")
 style:str=Field(default="balanced",pattern=r"^(balanced|friendly|formal|direct)$")
 detail:str=Field(default="balanced",pattern=r"^(short|balanced|detailed)$")
 autonomy:str=Field(default="balanced",pattern=r"^(ask|balanced|proactive)$")
 custom_instructions:str=Field(default="",max_length=2000)
 model_id:str=Field(default="",max_length=200)
 effort:int=Field(default=1,ge=0,le=3)
@app.middleware("http")
async def security_headers(request:Request,call_next):
 if request.method in {"POST","PUT","PATCH","DELETE"} and request.url.path.startswith("/api/"):
  origin=request.headers.get("origin")
  host=request.headers.get("host","")
  if origin and urlsplit(origin).netloc.lower()!=host.lower():
   raise HTTPException(403,"Запрос отклонён: источник не совпадает с сайтом.")
 response=await call_next(request)
 response.headers["X-Content-Type-Options"]="nosniff"
 response.headers["X-Frame-Options"]="DENY"
 response.headers["Referrer-Policy"]="strict-origin-when-cross-origin"
 response.headers["Permissions-Policy"]="camera=(), microphone=(), geolocation=()"
 response.headers["Cross-Origin-Resource-Policy"]="same-origin"
 response.headers["Cache-Control"]="no-store" if request.url.path.startswith("/api/") else "no-cache"
 return response

@app.get("/api/health")
async def health():
 try:
  async with httpx.AsyncClient(timeout=2.5) as client:
   response=await client.get(MODEL+"/models")
  model_ok=response.status_code<400
 except Exception:
  model_ok=False
 return {"ok":True,"model":model_ok}
@app.get("/api/models")
async def list_models(u=Depends(auth)):
 try:
  async with httpx.AsyncClient(timeout=5) as client:response=await client.get(MODEL+"/models")
  response.raise_for_status();items=response.json().get("data",[])
  return {"available":True,"models":[{"id":str(x.get("id",""))} for x in items if x.get("id")]}
 except Exception:
  return {"available":False,"models":[]}

@app.get("/api/auth/status")
def auth_status():
 with db() as c:n=c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
 return {"account_exists":n>0}
@app.post("/api/auth/register")
def register(x:Credentials,req:Request):
 ip=rate_limit(req)
 with db() as c:
  try:uid=c.execute("INSERT INTO users(username,password_hash,created_at) VALUES(?,?,?)",(x.username,hashing.hash(x.password),int(time.time()))).lastrowid
  except sqlite3.IntegrityError:raise HTTPException(409,"Логин занят")
 attempts.pop(ip,None);req.session.clear();req.session.update(uid=uid,ver=0);return {"ok":True}
@app.post("/api/auth/login")
def login(x:Credentials,req:Request):
 ip=rate_limit(req)
 with db() as c:u=c.execute("SELECT * FROM users WHERE username=?",(x.username,)).fetchone()
 if not u or not hashing.verify(x.password,u["password_hash"]):
  attempts.setdefault(ip,[]).append(time.time());raise HTTPException(401,"Неверный логин или пароль")
 attempts.pop(ip,None);req.session.clear();req.session.update(uid=u["id"],ver=u["session_version"]);return {"ok":True,"username":u["username"]}
@app.post("/api/auth/logout")
def logout(req:Request):req.session.clear();return {"ok":True}
@app.post("/api/auth/logout-all")
def logout_all(req:Request,u=Depends(auth)):
 with db() as c:c.execute("UPDATE users SET session_version=session_version+1 WHERE id=?",(u["id"],))
 req.session.clear();return {"ok":True}
@app.get("/api/me")
def me(u=Depends(auth)):return {"username":u["username"]}
@app.get("/api/preferences")
def get_preferences(u=Depends(auth)):
 with db() as c:
  r=c.execute("SELECT mode,style,detail,autonomy,custom_instructions,model_id,effort FROM user_preferences WHERE user_id=?",(u["id"],)).fetchone()
 if not r:return {"mode":"general","style":"balanced","detail":"balanced","autonomy":"balanced","custom_instructions":"","model_id":"","effort":1}
 return dict(r)
@app.put("/api/preferences")
def save_preferences(x:PreferencesData,u=Depends(auth)):
 with db() as c:
  c.execute("INSERT INTO user_preferences(user_id,mode,style,detail,autonomy,custom_instructions,model_id,effort) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET mode=excluded.mode,style=excluded.style,detail=excluded.detail,autonomy=excluded.autonomy,custom_instructions=excluded.custom_instructions,model_id=excluded.model_id,effort=excluded.effort",(u["id"],x.mode,x.style,x.detail,x.autonomy,x.custom_instructions.strip(),x.model_id,x.effort))
 return {"ok":True}
@app.get("/api/chats")
def chats(u=Depends(auth)):
 with db() as c:r=c.execute("SELECT id,title,created_at,updated_at,pinned FROM chats WHERE user_id=? ORDER BY pinned DESC,updated_at DESC",(u["id"],)).fetchall()
 return [dict(x) for x in r]
@app.post("/api/chats")
def new_chat(x:ChatData,u=Depends(auth)):
 cid=secrets.token_urlsafe(18);now=int(time.time())
 with db() as c:c.execute("INSERT INTO chats(id,user_id,title,created_at,updated_at) VALUES(?,?,?,?,?)",(cid,u["id"],x.title,now,now))
 return {"id":cid,"title":x.title,"created_at":now,"updated_at":now}
@app.put("/api/chats/{cid}/pin")
def pin_chat(cid:str,body:dict,u=Depends(auth)):
 pinned=1 if body.get("pinned") else 0
 with db() as c:
  if not c.execute("SELECT 1 FROM chats WHERE id=? AND user_id=?",(cid,u["id"])).fetchone():raise HTTPException(404,"Чат не найден")
  c.execute("UPDATE chats SET pinned=? WHERE id=? AND user_id=?",(pinned,cid,u["id"]))
 return {"ok":True,"pinned":bool(pinned)}
def estimate_tokens(value):
 return max(1,(len(value)+2)//3)
def context_snapshot(cid,user_id):
 with db() as c:
  rows=c.execute("SELECT role,content FROM messages WHERE chat_id=? ORDER BY id DESC LIMIT 30",(cid,)).fetchall()
 used=estimate_tokens("Ты — AI-помощник общего назначения. Системные инструкции и форматирование также занимают контекст.")
 for row in rows:
  used+=estimate_tokens(row["content"])+8
 used=min(used,CONTEXT_INPUT_BUDGET)
 remaining=max(0,CONTEXT_INPUT_BUDGET-used)
 return {"used":used,"remaining":remaining,"limit":CONTEXT_INPUT_BUDGET,"total_limit":CONTEXT_LIMIT,"output_reserve":CONTEXT_OUTPUT_RESERVE,"percent":round(used/CONTEXT_INPUT_BUDGET*100,1)}
@app.get("/api/chats/{cid}/context")
def get_context(cid:str,u=Depends(auth)):
 with db() as c:
  if not c.execute("SELECT 1 FROM chats WHERE id=? AND user_id=?",(cid,u["id"])).fetchone():raise HTTPException(404,"Чат не найден")
 return context_snapshot(cid,u["id"])
@app.get("/api/chats/{cid}/messages")
def get_messages(cid:str,u=Depends(auth)):
 with db() as c:
  if not c.execute("SELECT 1 FROM chats WHERE id=? AND user_id=?",(cid,u["id"])).fetchone():raise HTTPException(404,"Чат не найден")
  r=c.execute("SELECT id,role,content,created_at FROM messages WHERE chat_id=? ORDER BY id",(cid,)).fetchall()
 return [dict(x) for x in r]
def extract_upload_text(path,name):
 suffix=Path(name).suffix.lower()
 if suffix in {".txt",".md",".csv",".json",".log",".yaml",".yml",".xml",".html",".htm",".py",".js",".css",".sql",".ini",".conf",".sh",".bat"}:
  return path.read_text(encoding="utf-8-sig",errors="replace")[:30000]
 if suffix==".pdf":
  from pypdf import PdfReader
  return "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)[:120000]
 if suffix==".docx":
  from docx import Document
  return "\n".join(p.text for p in Document(str(path)).paragraphs)[:120000]
 return None

@app.post("/api/chats/{cid}/messages")
async def send(cid:str,x:MessageData,u=Depends(auth)):
 if not x.content.strip() and not x.attachments:raise HTTPException(400,"Напиши сообщение или прикрепи файл.")
 if len(set(x.attachments))!=len(x.attachments):raise HTTPException(400,"Повторяющийся файл во вложениях.")
 rate_limit_generation(u["id"])
 with db() as c:
  ch=c.execute("SELECT title FROM chats WHERE id=? AND user_id=?",(cid,u["id"])).fetchone()
  if not ch:raise HTTPException(404,"Чат не найден")
  uploaded=[]
  if x.attachments:
   marks=",".join("?" for _ in x.attachments)
   uploaded=c.execute(f"SELECT id,original_name,stored_name,size FROM uploads WHERE chat_id=? AND id IN ({marks})",(cid,*x.attachments)).fetchall()
   if len(uploaded)!=len(x.attachments):raise HTTPException(404,"Один из прикреплённых файлов не найден в этом чате.")
  visible_content=x.content.strip()
  if uploaded:
   names="\n".join("- "+r["original_name"] for r in uploaded)
   visible_content=(visible_content+"\n\n" if visible_content else "")+"[Прикреплены файлы:\n"+names+"\n]"
  now=int(time.time());c.execute("INSERT INTO messages(chat_id,role,content,created_at) VALUES(?,?,?,?)",(cid,"user",visible_content,now))
  n=c.execute("SELECT COUNT(*) FROM messages WHERE chat_id=?",(cid,)).fetchone()[0]
  if n==1:c.execute("UPDATE chats SET title=?,updated_at=? WHERE id=?",(visible_content.strip().splitlines()[0][:48],now,cid))
  else:c.execute("UPDATE chats SET updated_at=? WHERE id=?",(now,cid))
  history=c.execute("SELECT role,content FROM messages WHERE chat_id=? ORDER BY id DESC LIMIT 30",(cid,)).fetchall()
 with db() as c:
  pref=c.execute("SELECT mode,style,detail,autonomy,custom_instructions,model_id,effort FROM user_preferences WHERE user_id=?",(u["id"],)).fetchone()
 mode=pref["mode"] if pref else "general";style=pref["style"] if pref else "balanced";detail=pref["detail"] if pref else "balanced";autonomy=pref["autonomy"] if pref else "balanced";custom=pref["custom_instructions"] if pref else "";selected_model=pref["model_id"] if pref else "";effort=pref["effort"] if pref else 1
 system=("Ты — AI-помощник общего назначения. Не предполагай личность, возраст, интересы, профессию, цели или предпочтения пользователя, если он сам этого не сообщил в текущем доступном контексте. Не выдумывай память о пользователе. Отвечай на языке пользователя, точно и по существу. Если данных недостаточно, обозначь неопределённость или задай один необходимый вопрос.")
 system+=" Режим работы: "+{"general":"универсальный режим: отвечай на любые обычные запросы, выбирая подходящий формат без навязывания специализации","teacher":"режим обучения: объясняй по шагам от простого к сложному, раскрывай термины, показывай примеры и в конце при необходимости проверяй понимание; не выдавай готовый ответ вместо объяснения, если пользователь учится решать задачу","programmer":"режим программирования: помогай проектировать, писать, читать и отлаживать код; сначала уточняй язык и окружение только если это важно; давай запускаемые примеры, объясняй ошибки и отмечай риски, не утверждай что код протестирован, если он не запускался","analyst":"режим аналитика: разбивай вопрос на факты, допущения, аргументы и выводы; сравнивай варианты по критериям, показывай ограничения и отделяй подтверждённое от предположений","writer":"режим автора: помогай создавать, редактировать и структурировать тексты; сохраняй заданный смысл и аудиторию, избегай канцелярита и не добавляй неподтверждённые факты","critic":"режим критика: проверяй идеи и утверждения на слабые места, ищи контраргументы и практические риски; говори прямо, но конструктивно, не спорь ради спора"}[mode]+"."
 system+=" Стиль общения: "+{"balanced":"естественный и спокойный","friendly":"дружелюбный и живой","formal":"деловой и сдержанный","direct":"прямой, критичный, без лишней вежливости"}[style]+"."
 system+=" Подробность: "+{"balanced":"выбирай длину по сложности вопроса","short":"предпочитай короткие ответы, если подробности не нужны","detailed":"давай развёрнутые объяснения и примеры"}[detail]+"."
 system+=" Самостоятельность: "+{"ask":"если есть неоднозначность, сначала задай один важный уточняющий вопрос","balanced":"уточняй только действительно важные детали и предлагай следующий шаг, когда это полезно","proactive":"сам предлагай разумные решения и следующие шаги, не ожидая отдельной просьбы"}[autonomy]+"."
 if custom:system+=" Дополнительные пожелания пользователя (соблюдай, если они не противоречат правилам безопасности и точности): "+custom
 if effort>0:system+=" Уровень усилий: "+{1:"низкий: отвечай быстро и по существу, проверяя только ключевые моменты",2:"средний: уделяй разумное внимание проверке фактов, допущений и объяснению",3:"высокий: тщательнее разбирай сложные задачи, проверяй допущения, альтернативы и возможные ошибки перед ответом"}[effort]+". Это настройка поведения, а не гарантия дополнительных вычислительных ресурсов."
 # Keep the newest messages within the configured context budget; older history remains saved in SQLite.
 budget=CONTEXT_INPUT_BUDGET-estimate_tokens(system)
 selected=[]
 for row in history:
  cost=estimate_tokens(row["content"])+8
  if cost>budget:break
  selected.append(row);budget-=cost
 prompt_messages=[{"role":r["role"],"content":r["content"]} for r in reversed(selected)]
 if uploaded:
  attachment_parts=[]
  for item in uploaded:
   file_path=FILES/item["stored_name"]
   suffix=Path(item["original_name"]).suffix.lower()
   mime=mimetypes.guess_type(item["original_name"])[0] or "application/octet-stream"
   if suffix in {".png",".jpg",".jpeg",".webp"} and mime.startswith("image/"):
    raw=base64.b64encode(file_path.read_bytes()).decode("ascii")
    attachment_parts.extend([{"type":"text","text":"Изображение: "+item["original_name"]},{"type":"image_url","image_url":{"url":"data:"+mime+";base64,"+raw}}])
   else:
    try:extracted=extract_upload_text(file_path,item["original_name"])
    except Exception as exc:raise HTTPException(400,"Не удалось прочитать файл "+item["original_name"]+": "+type(exc).__name__)
    if extracted is None:extracted="Формат не поддерживается. Поддерживаются TXT, MD, CSV, JSON, PDF, DOCX и изображения."
    elif not extracted.strip():extracted="В файле не удалось извлечь текст."
    attachment_parts.append({"type":"text","text":"Содержимое файла "+item["original_name"]+":\n"+extracted})
  for message in reversed(prompt_messages):
   if message["role"]=="user" and message["content"]==visible_content:
    message["content"]=attachment_parts
    break
 payload={"messages":[{"role":"system","content":system}]+prompt_messages,"temperature":0.7,"max_tokens":CONTEXT_OUTPUT_RESERVE,"stream":True}
 if selected_model:payload["model"]=selected_model
 elif MODEL_NAME:payload["model"]=MODEL_NAME

 async def stream_answer():
  answer=[];completed=False
  try:
   async with generation_lock:
    async with httpx.AsyncClient(timeout=httpx.Timeout(180,connect=5)) as client:
     async with client.stream("POST",MODEL+"/chat/completions",json=payload) as res:
      if res.status_code>=400:
       yield "data: "+json.dumps({"type":"error","message":"Модель сейчас недоступна."},ensure_ascii=False)+"\n\n"
       return
      async for line in res.aiter_lines():
       if not line.startswith("data:"):continue
       raw=line[5:].strip()
       if raw=="[DONE]":
        completed=True
        break
       try:
        chunk=json.loads(raw)
        delta=chunk.get("choices",[{}])[0].get("delta",{}).get("content")
       except (ValueError,TypeError,IndexError,AttributeError):
        continue
       if isinstance(delta,str) and delta:
        answer.append(delta)
        yield "data: "+json.dumps({"type":"delta","content":delta},ensure_ascii=False)+"\n\n"
  except asyncio.CancelledError:
   # A user-requested stop discards the unfinished assistant response.
   raise
  except Exception:
   yield "data: "+json.dumps({"type":"error","message":"Модель сейчас недоступна."},ensure_ascii=False)+"\n\n"
   return
  if completed:
   final="".join(answer)
   with db() as c:
    c.execute("INSERT INTO messages(chat_id,role,content,created_at) VALUES(?,?,?,?)",(cid,"assistant",final,int(time.time())))
    c.execute("UPDATE chats SET updated_at=? WHERE id=?",(int(time.time()),cid))
   yield "data: "+json.dumps({"type":"done"},ensure_ascii=False)+"\n\n"
  else:
   yield "data: "+json.dumps({"type":"error","message":"Поток ответа неожиданно завершился."},ensure_ascii=False)+"\n\n"

 return StreamingResponse(stream_answer(),media_type="text/event-stream",headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})
@app.delete("/api/chats/{cid}")
def delete_chat(cid:str,u=Depends(auth)):
 with db() as c:
  if not c.execute("SELECT 1 FROM chats WHERE id=? AND user_id=?",(cid,u["id"])).fetchone():raise HTTPException(404,"Чат не найден")
  fs=c.execute("SELECT stored_name FROM uploads WHERE chat_id=?",(cid,)).fetchall();c.execute("DELETE FROM chats WHERE id=?",(cid,))
 for f in fs:(FILES/f["stored_name"]).unlink(missing_ok=True)
 return {"ok":True}
@app.post("/api/chats/{cid}/files")
async def upload(cid:str,file:UploadFile=File(...),u=Depends(auth)):
 with db() as c:
  if not c.execute("SELECT 1 FROM chats WHERE id=? AND user_id=?",(cid,u["id"])).fetchone():raise HTTPException(404,"Чат не найден")
  usage=c.execute("SELECT COUNT(*) AS n,COALESCE(SUM(size),0) AS total FROM uploads WHERE chat_id=?",(cid,)).fetchone()
  if usage["n"]>=20:raise HTTPException(413,"В одном чате можно хранить не более 20 файлов.")
  if usage["total"]>=50*1024*1024:raise HTTPException(413,"Достигнут общий лимит файлов чата — 50 МБ.")
 data=await file.read(LIMIT+1)
 if not data:raise HTTPException(400,"Пустой файл")
 if len(data)>LIMIT:raise HTTPException(413,"Максимальный размер файла — 10 МБ")
 if usage["total"]+len(data)>50*1024*1024:raise HTTPException(413,"Общий лимит файлов чата — 50 МБ.")
 raw_name=(file.filename or "file").replace("\\\\","/")
 name=Path(raw_name).name
 name=re.sub(r"[\x00-\x1f\x7f]","",name).strip()[:180] or "file"
 fid=secrets.token_urlsafe(18);stored=fid+".bin"
 (FILES/stored).write_bytes(data)
 try:
  with db() as c:c.execute("INSERT INTO uploads VALUES(?,?,?,?,?,?)",(fid,cid,name,stored,len(data),int(time.time())))
 except Exception:
  (FILES/stored).unlink(missing_ok=True)
  raise
 return {"id":fid,"name":name,"size":len(data)}
@app.get("/")
def index():return FileResponse(FRONT/"index.html")
app.mount("/",StaticFiles(directory=FRONT),name="frontend")
