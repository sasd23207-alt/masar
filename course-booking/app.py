import sqlite3,json,hashlib,secrets,os,sys,time,base64
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
D=os.path.dirname(os.path.abspath(__file__));DB=os.environ.get("DB",D+"/masar.db");UP=os.environ.get("UPLOAD_DIR",D+"/uploads");os.makedirs(UP,exist_ok=True)
S="""CREATE TABLE IF NOT EXISTS admin(id INTEGER PRIMARY KEY CHECK(id=1),pw TEXT);
CREATE TABLE IF NOT EXISTS sess(t TEXT PRIMARY KEY,exp REAL);
CREATE TABLE IF NOT EXISTS courses(id INTEGER PRIMARY KEY,name TEXT NOT NULL,descr TEXT,image TEXT,file TEXT,link TEXT,available INTEGER,seats INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS bookings(id INTEGER PRIMARY KEY,cid INTEGER REFERENCES courses(id),name TEXT,no TEXT,phone TEXT,status TEXT DEFAULT 'جديد',at TEXT DEFAULT (datetime('now','localtime')),UNIQUE(cid,no));"""
def db():
    c=sqlite3.connect(DB,timeout=30,isolation_level=None);c.row_factory=sqlite3.Row;c.execute("PRAGMA foreign_keys=ON");return c
def init():
    c=db();c.execute("PRAGMA journal_mode=WAL");c.executescript(S)
    c.close()
def hp(p,s=None):
    s=s or secrets.token_hex(16);return s+"$"+hashlib.pbkdf2_hmac("sha256",p.encode(),s.encode(),200000).hex()
class Err(Exception):pass
ACTIVE="(SELECT COUNT(*) FROM bookings WHERE cid=courses.id AND status!='ملغي')"
def room(c,cid):
    r=c.execute(f"SELECT available,seats,{ACTIVE} n FROM courses WHERE id=?",(cid,)).fetchone()
    if not r or not r["available"]:raise Err("المادة غير متاحة حاليًا")
    if r["seats"] and r["n"]>=r["seats"]:raise Err("اكتملت المقاعد")
def book(c,d):
    name,no,phone=(str(d[k]).strip()[:80] for k in("name","no","phone"))
    if not(name and no and len(phone)>=7):raise Err("اكتب الاسم ورقم القيد ورقم هاتف صحيح")
    c.execute("BEGIN IMMEDIATE")
    try:
        cid=int(d["cid"]);room(c,cid)
        c.execute("INSERT INTO bookings(cid,name,no,phone) VALUES(?,?,?,?)",(cid,name,no,phone));c.execute("COMMIT")
    except sqlite3.IntegrityError:c.execute("ROLLBACK");raise Err("سبق أن حجزت هذه المادة بنفس رقم القيد")
    except BaseException:c.execute("ROLLBACK");raise
def save(f,kinds):
    if not f:return None
    ext=os.path.splitext(f["name"])[1].lower();b=base64.b64decode(f["data"].split(",")[1])
    if ext not in kinds or len(b)>8_000_000:raise Err("نوع الملف غير مسموح أو أكبر من 8 ميجا")
    n=secrets.token_hex(12)+ext;open(f"{UP}/{n}","wb").write(b);return n
TYPES={".jpg":"image/jpeg",".jpeg":"image/jpeg",".png":"image/png",".webp":"image/webp"}
DOCS=(".pdf",".doc",".docx",".ppt",".pptx",".zip")
fails=[]
class H(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def send(self,code,b,ct="application/json",extra={}):
        if not isinstance(b,bytes):b=json.dumps(b,ensure_ascii=False).encode()
        self.send_response(code)
        for k,v in {"Content-Type":ct,"Content-Length":len(b),"X-Content-Type-Options":"nosniff",**extra}.items():self.send_header(k,v)
        self.end_headers();self.wfile.write(b)
    def admin(self,c):
        t=dict(x.strip().split("=",1) for x in self.headers.get("Cookie","").split(";") if "=" in x).get("s")
        return bool(c.execute("SELECT 1 FROM sess WHERE t=? AND exp>?",(t,time.time())).fetchone())
    def do_GET(self):
        p=self.path.split("?")[0]
        if p=="/healthz":return self.send(200,{"ok":True})
        if p in("/","/admin"):return self.send(200,open(D+"/index.html","rb").read(),"text/html; charset=utf-8")
        if p=="/hero.jpg":return self.send(404,{})
        if p.startswith("/uploads/"):
            f=f"{UP}/{os.path.basename(p)}";e=os.path.splitext(f)[1]
            if not os.path.isfile(f):return self.send(404,{})
            return self.send(200,open(f,"rb").read(),TYPES.get(e,"application/octet-stream"),{} if e in TYPES else {"Content-Disposition":"attachment"})
        c=db()
        try:
            if p=="/api/courses":
                a=self.admin(c)
                r=[dict(x) for x in c.execute(f"SELECT *,{ACTIVE} n FROM courses ORDER BY id DESC")]
                if not a:
                    for x in r:x["full"]=bool(x["seats"] and x["n"]>=x["seats"]);del x["n"],x["seats"]
                return self.send(200,{"admin":a,"setupRequired":not bool(c.execute("SELECT 1 FROM admin WHERE id=1").fetchone()),"courses":r})
            if p=="/api/bookings" and self.admin(c):
                return self.send(200,[dict(x) for x in c.execute("SELECT b.*,c.name course FROM bookings b JOIN courses c ON c.id=b.cid ORDER BY b.id DESC")])
            self.send(403,{"error":"غير مصرح"})
        finally:c.close()
    def do_POST(self):
        c=db()
        try:
            if self.headers.get("Content-Type")!="application/json":raise Err("طلب غير صالح")
            a=self.admin(c);p=self.path;n=int(self.headers.get("Content-Length",0))
            if n>(23_000_000 if a else 5000):raise Err("الملف كبير جدًا")
            d=json.loads(self.rfile.read(n))
            if p=="/api/book":book(c,d)
            elif p=="/api/setup":
                if c.execute("SELECT 1 FROM admin WHERE id=1").fetchone():raise Err("تم إنشاء حساب المدير بالفعل")
                pw=str(d.get("password",""))
                if len(pw)<8:raise Err("كلمة المرور يجب ألا تقل عن 8 أحرف")
                c.execute("BEGIN IMMEDIATE")
                try:
                    if c.execute("SELECT 1 FROM admin WHERE id=1").fetchone():raise Err("تم إنشاء حساب المدير بالفعل")
                    c.execute("INSERT INTO admin VALUES(1,?)",(hp(pw),))
                    c.execute("COMMIT")
                except BaseException:
                    c.execute("ROLLBACK");raise
                t=secrets.token_urlsafe(32);c.execute("INSERT INTO sess VALUES(?,?)",(t,time.time()+28800))
                return self.send(200,{},extra={"Set-Cookie":f"s={t}; HttpOnly; SameSite=Strict; Path=/; Secure"})
            elif p=="/api/login":
                fails[:]=[t for t in fails if time.time()-t<300]
                if len(fails)>=8:raise Err("محاولات كثيرة، انتظر 5 دقائق")
                r=c.execute("SELECT pw FROM admin").fetchone()
                if not r or not secrets.compare_digest(hp(str(d["password"]),r[0].split("$")[0]),r[0]):fails.append(time.time());raise Err("كلمة المرور غير صحيحة")
                t=secrets.token_urlsafe(32);c.execute("INSERT INTO sess VALUES(?,?)",(t,time.time()+28800))
                return self.send(200,{},extra={"Set-Cookie":f"s={t}; HttpOnly; SameSite=Strict; Path=/; Secure"})
            elif not a:return self.send(403,{"error":"غير مصرح"})
            elif p=="/api/logout":c.execute("DELETE FROM sess")
            elif p=="/api/course":
                name=d["name"].strip();link=d.get("link","").strip()
                if not name:raise Err("اكتب اسم المادة")
                if link and not link.startswith(("https://","http://")):raise Err("الرابط يبدأ بـ https://")
                v=[name,d.get("descr",""),save(d.get("image"),TYPES),save(d.get("file"),DOCS),link,int(bool(d["available"])),max(0,int(d.get("seats") or 0))]
                if d.get("id"):c.execute("UPDATE courses SET name=?,descr=?,image=COALESCE(?,image),file=COALESCE(?,file),link=?,available=?,seats=? WHERE id=?",v+[d["id"]])
                else:c.execute("INSERT INTO courses(name,descr,image,file,link,available,seats) VALUES(?,?,?,?,?,?,?)",v)
            elif p=="/api/delete":
                if c.execute("SELECT 1 FROM bookings WHERE cid=?",(d["id"],)).fetchone():raise Err("المادة فيها حجوزات، اجعلها غير متاحة بدل حذفها")
                c.execute("DELETE FROM courses WHERE id=?",(d["id"],))
            elif p=="/api/status":
                if d["status"] not in("جديد","مؤكد","ملغي"):raise Err("حالة غير صالحة")
                c.execute("BEGIN IMMEDIATE")
                b=c.execute("SELECT * FROM bookings WHERE id=?",(d["id"],)).fetchone()
                if b["status"]=="ملغي" and d["status"]!="ملغي":room(c,b["cid"])
                c.execute("UPDATE bookings SET status=? WHERE id=?",(d["status"],d["id"]));c.execute("COMMIT")
            else:return self.send(404,{})
            self.send(200,{})
        except Err as e:self.send(400,{"error":str(e)})
        except (KeyError,ValueError,TypeError,IndexError,AttributeError):self.send(400,{"error":"بيانات ناقصة"})
        finally:c.close()
class Server(ThreadingHTTPServer):request_queue_size=2048
if __name__=="__main__":
    init()
    if sys.argv[1:]==["admin"]:
        import getpass;pw=getpass.getpass("كلمة مرور المدير (8 أحرف أو أكثر): ");assert len(pw)>=8,"قصيرة"
        db().execute("INSERT OR REPLACE INTO admin VALUES(1,?)",(hp(pw),));print("تم")
    else:print("Masar course booking server");Server((os.environ.get("HOST","0.0.0.0"),int(os.environ.get("PORT","8000"))),H).serve_forever()
