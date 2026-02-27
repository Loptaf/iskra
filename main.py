from fastapi import FastAPI, Request, UploadFile, File, Form
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import create_engine, Column, Integer, String, Text, ForeignKey, Boolean, or_
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship
import os, uuid

# Настройки базы и папок
STORAGE = "data" if os.path.exists("/data") else "storage"
for d in ["avatars", "uploads"]: os.makedirs(os.path.join(STORAGE, d), exist_ok=True)

engine = create_engine(f"sqlite:///{STORAGE}/rugram_v21.db", connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()

# Модели
class User(Base):
    __tablename__ = "users"
    username = Column(String, primary_key=True)
    password = Column(String)
    display_name = Column(String)
    avatar = Column(String)
    bio = Column(String)
    chats = relationship("ChatEntity", secondary="subs")

class ChatEntity(Base):
    __tablename__ = "chats"
    id = Column(Integer, primary_key=True)
    type = Column(String) # 'channel'
    name = Column(String)
    owner = Column(String)
    avatar = Column(String)

class Message(Base):
    __tablename__ = "msgs"
    id = Column(Integer, primary_key=True)
    sender = Column(String)
    recipient = Column(String, nullable=True)
    entity_id = Column(Integer, nullable=True)
    text = Column(Text)
    file_path = Column(String)
    is_read = Column(Boolean, default=False)

class Subscription(Base):
    __tablename__ = "subs"
    user_id = Column(String, ForeignKey("users.username"), primary_key=True)
    chat_id = Column(Integer, ForeignKey("chats.id"), primary_key=True)

Base.metadata.create_all(bind=engine)
app = FastAPI()
app.mount("/storage", StaticFiles(directory=STORAGE), name="storage")

@app.get("/")
def index(): return HTMLResponse(open("index.html", encoding="utf-8").read())

# --- ПОТОКОВЫЙ ПРИЕМ ДАННЫХ (БЕЗ Form-зависимости) ---

@app.post("/api/auth")
async def auth(request: Request):
    form = await request.form()
    u, p = form.get("username"), form.get("password")
    db = SessionLocal()
    user = db.query(User).filter_by(username=u).first()
    if not user:
        user = User(username=u, password=p, display_name=u)
        db.add(user); db.commit(); db.refresh(user)
    return user

@app.post("/api/update_profile")
async def update_profile(request: Request):
    form = await request.form()
    u_name = form.get("username")
    db = SessionLocal()
    u = db.query(User).filter_by(username=u_name).first()
    if u:
        u.display_name = form.get("display_name", u.display_name)
        u.bio = form.get("bio", u.bio)
        file = form.get("file")
        if file and hasattr(file, 'filename') and file.filename:
            fn = f"av_{uuid.uuid4().hex}.jpg"
            path = os.path.join(STORAGE, "avatars", fn)
            with open(path, "wb") as f: f.write(await file.read())
            u.avatar = f"/storage/avatars/{fn}"
        db.commit(); db.refresh(u)
    return u

@app.post("/api/send")
async def send(request: Request):
    form = await request.form()
    sender = form.get("sender")
    text = form.get("text", "")
    rid = form.get("rid")
    eid = form.get("eid")
    file = form.get("file")
    
    f_path = None
    if file and hasattr(file, 'filename') and file.filename:
        fn = f"{uuid.uuid4().hex}.jpg"
        f_path = f"/storage/uploads/{fn}"
        with open(os.path.join(STORAGE, "uploads", fn), "wb") as f: f.write(await file.read())
    
    db = SessionLocal()
    m = Message(sender=sender, text=text, file_path=f_path)
    if eid and eid != "null": m.entity_id = int(eid)
    if rid and rid != "null": m.recipient = rid
    db.add(m); db.commit()
    return {"ok": True}

@app.post("/api/create")
async def create_chat(request: Request):
    form = await request.form()
    t, n, o = form.get("t"), form.get("n"), form.get("o")
    db = SessionLocal()
    ent = ChatEntity(type=t, name=n, owner=o)
    db.add(ent); db.flush()
    u = db.query(User).filter_by(username=o).first()
    if u: u.chats.append(ent)
    db.commit()
    return {"id": ent.id}

# --- ОСТАЛЬНЫЕ GET ЗАПРОСЫ ---

@app.get("/api/my_chats")
def get_chats(username: str):
    db = SessionLocal(); u = db.query(User).filter_by(username=username).first()
    if not u: return []
    res = []
    for e in u.chats:
        unread = db.query(Message).filter_by(entity_id=e.id, is_read=False).filter(Message.sender != username).count()
        res.append({"id": str(e.id), "name": e.name, "avatar": e.avatar, "type": e.type, "unread": unread, "owner": e.owner})
    
    # Лички
    msgs = db.query(Message).filter(Message.entity_id == None, or_(Message.sender == username, Message.recipient == username)).all()
    others = set(m.sender if m.sender != username else m.recipient for m in msgs if m.sender and (m.sender != username or m.recipient))
    for o_name in others:
        usr = db.query(User).filter_by(username=o_name).first()
        if usr:
            unread = db.query(Message).filter_by(sender=o_name, recipient=username, is_read=False, entity_id=None).count()
            res.append({"id": usr.username, "name": usr.display_name, "avatar": usr.avatar, "type": "u", "unread": unread})
    return res

@app.get("/api/messages")
def get_msgs(me: str, other: str = None, eid: str = None):
    db = SessionLocal()
    if eid and eid != "null":
        msgs = db.query(Message).filter_by(entity_id=int(eid)).all()
    else:
        msgs = db.query(Message).filter(Message.entity_id == None, or_((Message.sender==me)&(Message.recipient==other), (Message.sender==other)&(Message.recipient==me))).all()
    users = {u.username: u.avatar for u in db.query(User).all()}
    return [{"sender": m.sender, "text": m.text, "file": m.file_path, "av": users.get(m.sender)} for m in msgs]

@app.get("/api/search")
def search(q: str, username: str):
    db = SessionLocal()
    users = db.query(User).filter(User.username.contains(q)).all()
    chats = db.query(ChatEntity).filter(ChatEntity.name.contains(q)).all()
    curr_u = db.query(User).filter_by(username=username).first()
    res = []
    for u in users: 
        if u.username != username: res.append({"id": u.username, "name": u.display_name, "av": u.avatar, "type": "u"})
    for c in chats:
        res.append({"id": c.id, "name": c.name, "av": c.avatar, "type": "c", "sub": c in curr_u.chats})
    return res

@app.post("/api/subscribe")
async def subscribe(request: Request):
    form = await request.form()
    u_name, eid = form.get("username"), form.get("eid")
    db = SessionLocal()
    u = db.query(User).filter_by(username=u_name).first()
    c = db.query(ChatEntity).filter_by(id=int(eid)).first()
    if c not in u.chats: u.chats.append(c)
    db.commit()
    return {"ok": True}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=80)