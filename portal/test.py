import os,tempfile,threading,time,json,urllib.request as U
os.environ["DB"]=tempfile.mktemp()
import app
app.init();c=app.db();pw=app.hp("x"*12)
c.execute("INSERT INTO sections VALUES(1,'T1','تجريبي','أ','-','D',1,3,50,'الأحد','09:00','11:00')")
c.execute("INSERT INTO sections VALUES(2,'T2','حمل','أ','-','D',1,3,100000,'الاثنين','09:00','11:00')")
c.execute("BEGIN")
for i in range(1,2001):
    c.execute("INSERT INTO users(id,uni_no,name,role,pw,dept,year) VALUES(?,?,?,'student',?,'D',1)",(i,str(i),f"طالب {i}",pw))
    c.execute("INSERT INTO sessions VALUES(?,?,?)",(f"t{i}",i,time.time()+999))
for i in range(1,50): c.execute("INSERT INTO enroll(uid,sid,code) VALUES(?,1,'T1')",(i,))
c.execute("COMMIT")
srv=app.Server(("127.0.0.1",0),app.H);threading.Thread(target=srv.serve_forever,daemon=True).start()
url=f"http://127.0.0.1:{srv.server_port}/api/register"
def run(users,sid):
    res=[];lat=[];bar=threading.Barrier(len(users))
    def one(i):
        bar.wait();t=time.time()
        try: U.urlopen(U.Request(url,json.dumps({"sid":sid}).encode(),{"Content-Type":"application/json","Cookie":f"s=t{i}"}),timeout=60);res.append(200)
        except U.HTTPError as e: res.append(e.code)
        except Exception: res.append(0)
        lat.append(time.time()-t)
    T=[threading.Thread(target=one,args=(i,)) for i in users];s=time.time()
    [t.start() for t in T];[t.join() for t in T];lat.sort()
    print(f"n={len(users)} ok={res.count(200)} rejected={res.count(400)} errors={len(res)-res.count(200)-res.count(400)} p95={lat[int(.95*len(lat))]:.2f}s max={lat[-1]:.2f}s total={time.time()-s:.2f}s")
    return res
r=run(range(100,400),1)
n=c.execute("SELECT COUNT(*) FROM enroll WHERE sid=1").fetchone()[0]
assert r.count(200)==1 and n==50,(r.count(200),n);print("LAST SEAT PASS, enrolled =",n)
for a,b in [(400,500),(500,1000),(1000,2000)]: run(range(a,b),2)
r=run([5]*20,2);assert r.count(200)==1;print("DUPLICATE PASS")
srv.shutdown();srv.server_close();c.close()
