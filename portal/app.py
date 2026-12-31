import sqlite3,json,hashlib,secrets,os,sys,time,csv,io
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from urllib.parse import urlsplit
DB=os.environ.get("DB","portal.db")
SCHEMA="""
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,uni_no TEXT UNIQUE NOT NULL,name TEXT NOT NULL,role TEXT NOT NULL CHECK(role IN('admin','student')),
 dept TEXT,year INTEGER,pw TEXT NOT NULL,max_courses INTEGER DEFAULT 5,max_units INTEGER DEFAULT 18);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,uid INTEGER REFERENCES users(id),exp REAL);
CREATE TABLE IF NOT EXISTS sections(id INTEGER PRIMARY KEY,code TEXT,title TEXT,grp TEXT,teacher TEXT,dept TEXT,year INTEGER,units INTEGER,
 capacity INTEGER CHECK(capacity>0),day TEXT,start TEXT,end TEXT,UNIQUE(code,grp));
CREATE TABLE IF NOT EXISTS enroll(uid INTEGER REFERENCES users(id),sid INTEGER REFERENCES sections(id),code TEXT,at TEXT DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(uid,sid),UNIQUE(uid,code));
CREATE INDEX IF NOT EXISTS i_sid ON enroll(sid);
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY,v TEXT);
CREATE TABLE IF NOT EXISTS audit(at TEXT DEFAULT CURRENT_TIMESTAMP,uid INTEGER,action TEXT,info TEXT);
INSERT OR IGNORE INTO settings VALUES('open','1');
"""
def db():
    c=sqlite3.connect(DB,timeout=30,isolation_level=None);c.row_factory=sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON");return c
def init():
    c=db();c.execute("PRAGMA journal_mode=WAL");c.executescript(SCHEMA)
    # Optional one-time administrator bootstrap for hosted demo deployments.
    admin_pw=os.environ.get("ADMIN_PASSWORD","")
    if admin_pw and not c.execute("SELECT 1 FROM users WHERE role='admin' LIMIT 1").fetchone():
        add_user(c,"admin","مدير النظام","admin",admin_pw)
    c.close()
def hp(p,s=None):
    s=s or secrets.token_hex(16)
    return s+"$"+hashlib.pbkdf2_hmac("sha256",p.encode(),s.encode(),200000).hex()
def add_user(c,no,name,role,pw,dept=None,year=None):
    c.execute("INSERT INTO users(uni_no,name,role,pw,dept,year) VALUES(?,?,?,?,?,?)",(no,name,role,hp(pw),dept,year))
class Err(Exception): pass
def register(c,uid,sid):
    c.execute("BEGIN IMMEDIATE")
    try:
        u=c.execute("SELECT * FROM users WHERE id=?",(uid,)).fetchone()
        s=c.execute("SELECT * FROM sections WHERE id=?",(sid,)).fetchone()
        if c.execute("SELECT v FROM settings WHERE k='open'").fetchone()[0]!="1": raise Err("التسجيل مغلق حاليًا")
        if not s or (s["dept"],s["year"])!=(u["dept"],u["year"]): raise Err("هذا المقرر غير متاح لقسمك أو سنتك")
        mine=c.execute("SELECT s.* FROM enroll e JOIN sections s ON s.id=e.sid WHERE e.uid=?",(uid,)).fetchall()
        if any(m["code"]==s["code"] for m in mine): raise Err("أنت مسجل في هذا المقرر من قبل")
        if len(mine)>=u["max_courses"]: raise Err("وصلت إلى الحد الأقصى للمقررات")
        if sum(m["units"] for m in mine)+s["units"]>u["max_units"]: raise Err("تتجاوز الحد المسموح للوحدات")
        if any(m["day"]==s["day"] and m["start"]<s["end"] and s["start"]<m["end"] for m in mine): raise Err("يوجد تعارض مع محاضرة أخرى")
        if c.execute("SELECT COUNT(*) FROM enroll WHERE sid=?",(sid,)).fetchone()[0]>=s["capacity"]: raise Err("اكتملت المقاعد")
        c.execute("INSERT INTO enroll(uid,sid,code) VALUES(?,?,?)",(uid,sid,s["code"]))
        c.execute("INSERT INTO audit(uid,action,info) VALUES(?,'register',?)",(uid,sid))
        c.execute("COMMIT")
    except BaseException:
        c.execute("ROLLBACK");raise
def rows(c,q,*a): return [dict(r) for r in c.execute(q,a)]
SEC="SELECT s.*,(SELECT COUNT(*) FROM enroll WHERE sid=s.id) taken FROM sections s"
def students(c):
    out=rows(c,"SELECT id,uni_no,name,dept,year FROM users WHERE role='student' ORDER BY uni_no")
    by={}
    for r in c.execute("SELECT e.uid,e.at,s.code,s.title,s.grp,s.units FROM enroll e JOIN sections s ON s.id=e.sid"):
        by.setdefault(r["uid"],[]).append(dict(r))
    for s in out: s["courses"]=by.get(s["id"],[])
    return out
def safe(v):
    v=str(v);return "'"+v if v[:1] in "=+-@" else v
fails={}
class H(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def send(self,code,body,ctype="application/json",extra={}):
        b=body if isinstance(body,bytes) else json.dumps(body,ensure_ascii=False).encode()
        self.send_response(code)
        for k,v in {"Content-Type":ctype+"; charset=utf-8","Content-Length":len(b),"X-Content-Type-Options":"nosniff","Cache-Control":"no-store",**extra}.items(): self.send_header(k,v)
        self.end_headers();self.wfile.write(b)
    def user(self,c):
        t=dict(p.strip().split("=",1) for p in self.headers.get("Cookie","").split(";") if "=" in p).get("s")
        return c.execute("SELECT u.* FROM users u JOIN sessions x ON x.uid=u.id WHERE x.token=? AND x.exp>?",(t,time.time())).fetchone()
    def do_GET(self):
        path=urlsplit(self.path).path
        if path=="/":
            return self.send(200,open(os.path.join(os.path.dirname(os.path.abspath(__file__)),"index.html"),"rb").read(),"text/html")
        c=db()
        try:
            if path=="/api/setup-status":
                exists=c.execute("SELECT 1 FROM users WHERE role='admin' LIMIT 1").fetchone()
                return self.send(200,{"needed":not exists and bool(os.environ.get("ADMIN_SETUP_TOKEN"))})
            u=self.user(c)
            if not u: return self.send(401,{"error":"سجّل الدخول"})
            if path=="/api/me":
                adm=u["role"]=="admin"
                secs=rows(c,SEC) if adm else rows(c,SEC+" WHERE dept=? AND year=?",u["dept"],u["year"])
                return self.send(200,{"user":{k:u[k] for k in("name","uni_no","role","dept","year","max_courses","max_units")},"sections":secs,
                  "mine":[r[0] for r in c.execute("SELECT sid FROM enroll WHERE uid=?",(u["id"],))],
                  "open":c.execute("SELECT v FROM settings WHERE k='open'").fetchone()[0]=="1","students":students(c) if adm else []})
            if path=="/api/export" and u["role"]=="admin":
                f=io.StringIO();w=csv.writer(f);w.writerow(["الرقم","الاسم","القسم","السنة","المقررات"])
                for s in students(c): w.writerow([safe(x) for x in (s["uni_no"],s["name"],s["dept"],s["year"]," | ".join(f'{m["title"]} ({m["grp"]})' for m in s["courses"]))])
                return self.send(200,f.getvalue().encode("utf-8-sig"),"text/csv",{"Content-Disposition":"attachment; filename=students.csv"})
            self.send(404,{"error":"غير موجود"})
        finally: c.close()
    def do_POST(self):
        path=urlsplit(self.path).path
        c=db()
        try:
            if self.headers.get("Content-Type")!="application/json": raise Err("طلب غير صالح")
            d=json.loads(self.rfile.read(min(int(self.headers.get("Content-Length",0)),10000)))
            if path=="/api/setup-admin":
                expected=os.environ.get("ADMIN_SETUP_TOKEN","")
                if not expected or not secrets.compare_digest(str(d.get("token","")),expected): raise Err("رمز الإعداد غير صحيح")
                c.execute("BEGIN IMMEDIATE")
                if c.execute("SELECT 1 FROM users WHERE role='admin' LIMIT 1").fetchone():
                    c.execute("ROLLBACK");raise Err("حساب المدير موجود بالفعل")
                pw=str(d.get("password",""))
                if len(pw)<8:
                    c.execute("ROLLBACK");raise Err("كلمة المرور 8 أحرف على الأقل")
                add_user(c,"admin","مدير النظام","admin",pw)
                c.execute("COMMIT")
                return self.send(201,{"ok":1})
            if path=="/api/login":
                no=str(d["uni_no"]);n,t=fails.get(no,(0,0))
                if n>=5 and time.time()-t<300: raise Err("محاولات كثيرة، انتظر 5 دقائق")
                u=c.execute("SELECT * FROM users WHERE uni_no=?",(no,)).fetchone()
                if not u or not secrets.compare_digest(hp(str(d["password"]),u["pw"].split("$")[0]),u["pw"]):
                    fails[no]=(n+1,time.time());raise Err("الرقم أو كلمة المرور غير صحيحة")
                fails.pop(no,None);tok=secrets.token_urlsafe(32)
                c.execute("INSERT INTO sessions VALUES(?,?,?)",(tok,u["id"],time.time()+28800))
                return self.send(200,{"ok":1},extra={"Set-Cookie":f"s={tok}; HttpOnly; SameSite=Strict; Path=/"+("; Secure" if os.environ.get("HTTPS") else "")})
            u=self.user(c)
            if not u: return self.send(401,{"error":"سجّل الدخول"})
            p,adm=path,u["role"]=="admin"
            if p=="/api/register" and not adm: register(c,u["id"],int(d["sid"]))
            elif p=="/api/drop" and not adm:
                n=c.execute("DELETE FROM enroll WHERE uid=? AND sid=? AND (SELECT v FROM settings WHERE k='open')='1'",(u["id"],int(d["sid"]))).rowcount
                if not n: raise Err("تعذر الإلغاء: التسجيل مغلق أو المقرر غير مسجل")
                c.execute("INSERT INTO audit(uid,action,info) VALUES(?,'drop',?)",(u["id"],d["sid"]))
            elif p=="/api/admin/open" and adm: c.execute("UPDATE settings SET v=? WHERE k='open'",("1" if d["open"] else "0",))
            elif p=="/api/admin/section" and adm:
                k="code title grp teacher dept year units capacity day start end".split()
                c.execute(f"INSERT INTO sections({','.join(k)}) VALUES({','.join('?'*11)})",[d[x] for x in k])
            elif p=="/api/admin/student" and adm:
                if len(d["password"])<8: raise Err("كلمة المرور 8 أحرف على الأقل")
                add_user(c,d["uni_no"],d["name"],"student",d["password"],d["dept"],int(d["year"]))
            else: return self.send(403,{"error":"غير مصرح"})
            if p.startswith("/api/admin"): c.execute("INSERT INTO audit(uid,action,info) VALUES(?,?,'')",(u["id"],p))
            self.send(200,{"ok":1})
        except Err as e: self.send(400,{"error":str(e)})
        except (KeyError,ValueError,TypeError,sqlite3.IntegrityError): self.send(400,{"error":"بيانات ناقصة أو مكررة"})
        finally: c.close()
class Server(ThreadingHTTPServer): request_queue_size=2048
if __name__=="__main__":
    init();a=sys.argv[1:]
    if a[:1]==["admin"]:
        import getpass;pw=getpass.getpass("كلمة مرور المدير (12+): ")
        assert len(pw)>=12,"قصيرة"
        add_user(db(),"admin","مدير النظام","admin",pw);print("تم. الدخول بالرقم admin")
    else: Server((os.environ.get("HOST","0.0.0.0"),int(os.environ.get("PORT","8000"))),H).serve_forever()
