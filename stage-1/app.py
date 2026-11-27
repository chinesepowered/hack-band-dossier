import asyncio, copy, hashlib, json, os, re, secrets, threading, uuid, logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from research import build_dossier

app = FastAPI()
build_pool=ThreadPoolExecutor(max_workers=50)
FIELDS = ("legal_name", "hq_city", "ceo", "founded_year", "headcount_range", "funding_total")
RANGES = [(1,10),(11,50),(51,200),(201,500),(501,1000),(1001,5000),(5001,10000)]
lock = threading.RLock()
state = {"users": {}, "emails": {}, "tokens": {}, "dossiers": {}, "idem": {}, "clock": None}

def now():
    with lock:
        if state["clock"] is None: return datetime.now(timezone.utc).isoformat()
        return state["clock"]

def json_response(data, status=200):
    return JSONResponse(data, status_code=status, media_type="application/json; charset=utf-8")

def error(status, code, message="Request could not be completed"):
    return json_response({"error":{"code":code,"message":message}}, status)

def pw_hash(p): return hashlib.scrypt(p.encode(), salt=b"dossier-v1", n=2**14, r=8, p=1).hex()

def norm_domain(value):
    if not isinstance(value, str): raise TypeError()
    d=value.strip().lower()
    if d.endswith("."): d=d[:-1]
    if d.startswith("www."): d=d[4:]
    if len(d)>253 or len(d.split("."))<2 or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", x) for x in d.split(".")): raise ValueError()
    return d

def parse_time(s):
    if not isinstance(s,str): raise ValueError()
    d=datetime.fromisoformat(s.replace("Z", "+00:00"))
    if d.tzinfo is None: raise ValueError()
    return d.isoformat()

async def body_obj(req, allow_empty=False):
    try:
        raw=await req.body()
        if allow_empty and not raw: return {}
        obj=json.loads(raw)
        if not isinstance(obj,dict): raise TypeError()
        return obj
    except Exception: raise TypeError()

def auth(req):
    h=req.headers.get("authorization", "")
    if not h.startswith("Bearer "): return None
    with lock: return state["tokens"].get(h[7:])

def empty_fields(): return {f:{"value":None,"status":"unknown","citations":[]} for f in FIELDS}

def fresh_id(prefix): return prefix+"_"+uuid.uuid4().hex[:20]

active_builds=set()

def service_lifespan_start():
    import traceback
    threading.excepthook=lambda args: traceback.print_exception(args.exc_type,args.exc_value,args.exc_traceback)

@app.on_event("startup")
async def startup(): service_lifespan_start()

def run_background_test(domain):
    try:
        result=asyncio.run(build_dossier(domain))
        return result
    except Exception as e:
        return e

logging.basicConfig(level=logging.INFO)

def seed_user(u):
    email=u["email"].strip().lower(); uid=u.get("id") or fresh_id("u")
    state["users"][uid]={"id":uid,"email":email,"password_hash":pw_hash(u["password"]),"display_name":u["display_name"]}
    state["emails"][email]=uid

@app.get("/health")
async def health(): return json_response({"status":"ok"})

@app.post("/_test/reset")
async def reset(req: Request):
    try:
        f=await body_obj(req); users=f.get("users",[])
        if not isinstance(users,list) or any(not isinstance(u,dict) or not all(isinstance(u.get(k),str) for k in ("email","password","display_name")) for u in users): return error(422,"validation_failed")
        emails=[u["email"].strip().lower() for u in users]
        if len(set(emails)) != len(emails): return error(422,"validation_failed")
        t=parse_time(f.get("now"))
        with lock:
            generation=state.get("generation",0)+1
            state.update({"users":{},"emails":{},"tokens":{},"dossiers":{},"idem":{},"clock":t})
            state["generation"]=generation
            for u in users: seed_user(u)
        return Response(status_code=204)
    except TypeError: return error(400,"malformed_request")
    except Exception: return error(422,"validation_failed")

@app.post("/_test/clock")
async def set_clock(req: Request):
    try: obj=await body_obj(req); t=parse_time(obj.get("now"))
    except TypeError: return error(400,"malformed_request")
    except Exception: return error(422,"validation_failed")
    with lock:
        current=state["clock"]
        if current and datetime.fromisoformat(t)<datetime.fromisoformat(current): return error(422,"validation_failed")
        state["clock"]=t
    return Response(status_code=204)

@app.post("/auth/signup")
async def signup(req: Request):
    try: o=await body_obj(req)
    except TypeError: return error(400,"malformed_request")
    if any(k in o and not isinstance(o[k],str) for k in ("email","password","display_name")): return error(400,"malformed_request")
    if any(k not in o for k in ("email","password","display_name")): return error(422,"validation_failed")
    e=o["email"].strip().lower(); p=o["password"]; n=o["display_name"]
    if not re.fullmatch(r"[^\s@]+@[^\s@]+",e) or len(p)<8 or not n or len(n)>100: return error(422,"validation_failed")
    with lock:
        if e in state["emails"]: return error(409,"email_taken")
        uid=fresh_id("u"); seed_user({"id":uid,"email":e,"password":p,"display_name":n})
        token=secrets.token_urlsafe(32); state["tokens"][token]=uid
    return json_response({"user_id":uid,"display_name":n,"token":token},201)

@app.post("/auth/login")
async def login(req: Request):
    try: o=await body_obj(req)
    except TypeError: return error(400,"malformed_request")
    if any(k in o and not isinstance(o[k],str) for k in ("email","password")): return error(400,"malformed_request")
    if not isinstance(o.get("email"),str) or not isinstance(o.get("password"),str):return error(422,"validation_failed")
    with lock:
        uid=state["emails"].get(o["email"].strip().lower()); u=state["users"].get(uid) if uid else None
        if not u or not secrets.compare_digest(u["password_hash"],pw_hash(o["password"])): return error(401,"unauthenticated")
        token=secrets.token_urlsafe(32); state["tokens"][token]=uid
    return json_response({"user_id":uid,"display_name":u["display_name"],"token":token})

def stub_fields(): return empty_fields()

async def start_build(domain, dossier_id):
    with lock:
        d=state["dossiers"].get(domain)
        if not d or (domain,dossier_id) in active_builds: return
        d["state"]="building"; started=now()
        generation=state.get("generation",0)
        active_builds.add((domain,dossier_id))
    def run_sync():
        try:
            logging.info("build worker started for %s",domain)
            fields, spent, succeeded=asyncio.run(build_dossier(domain))
            with lock:
                d=state["dossiers"].get(domain)
                if generation != state.get("generation",0) or not d or d["dossier_id"]!=dossier_id: return
                d["spent_units"]+=spent
                if succeeded:
                    d.update({"fields":fields,"state":"ready","researched_at":started})
                else: d["state"]="failed"
        except Exception as exc:
            logging.exception("background build failed")
            with lock:
                d=state["dossiers"].get(domain)
                if generation==state.get("generation",0) and d and d["dossier_id"]==dossier_id:
                    d["state"]="failed"
                    d["build_error"]=repr(exc)
        finally:
            with lock: active_builds.discard((domain,dossier_id))
    build_pool.submit(run_sync)

def idem_key(req): return req.headers.get("idempotency-key")

def normalized_body(o): return {k:v for k,v in o.items() if k=="domain"}

def idem_check(uid,key,method,path,body):
    if key is None or key=="": return "missing",None
    if len(key)>255: return "invalid",None
    slot=(uid,key); signature={"method":method,"path":path,"body":body}
    old=state["idem"].get(slot)
    if old:
        if old["signature"]!=signature: return "reuse",None
        return "replay",old["response"]
    return "new",signature

def save_idem(uid,key,sig,response):
    if sig is not None: state["idem"][(uid,key)]={"signature":sig,"response":copy.deepcopy(response)}

def remove_idem(uid,key):
    with lock: state["idem"].pop((uid,key),None)

@app.post("/dossiers")
async def create_dossier(req: Request):
    uid=auth(req)
    if not uid: return error(401,"unauthenticated")
    key=idem_key(req)
    try:o=await body_obj(req)
    except TypeError:return error(400,"malformed_request")
    with lock:
        status,sig=idem_check(uid,key,"POST","/dossiers",normalized_body(o))
        if status=="missing":return error(400,"missing_idempotency_key")
        if status=="invalid":return error(422,"validation_failed")
        if status=="reuse":return error(409,"idempotency_key_reuse")
        if status=="replay":return json_response(sig)
    if "domain" in o and not isinstance(o["domain"],str):
        remove_idem(uid,key); return error(400,"malformed_request")
    if not isinstance(o.get("domain"),str):
        remove_idem(uid,key); return error(422,"validation_failed")
    try: domain=norm_domain(o["domain"])
    except TypeError:return error(400,"malformed_request")
    except Exception:
        remove_idem(uid,key); return error(422,"validation_failed")
    with lock:
        d=state["dossiers"].get(domain)
        if d: result={"dossier_id":d["dossier_id"],"domain":domain,"state":d["state"]}; code=200
        else:
            d={"dossier_id":fresh_id("d"),"domain":domain,"state":"building","researched_at":None,"spent_units":0,"fields":empty_fields()}
            state["dossiers"][domain]=d; result={"dossier_id":d["dossier_id"],"domain":domain,"state":"building"}; code=202
        save_idem(uid,key,sig,result)
    if code==202:
        try: await start_build(domain,result["dossier_id"])
        except Exception as exc:
            with lock:
                state["dossiers"][domain]["state"]="failed"
                remove_idem(uid,key)
            logging.exception("failed to schedule build")
    return json_response(result,code)

@app.get("/dossiers/{domain}")
async def get_dossier(domain: str, req: Request):
    if not auth(req): return error(401,"unauthenticated")
    try: domain=norm_domain(domain)
    except TypeError:return error(400,"malformed_request")
    except Exception:return error(422,"validation_failed")
    with lock:
        d=state["dossiers"].get(domain)
        return json_response(copy.deepcopy(d)) if d else error(404,"not_found")

@app.post("/dossiers/{domain}/refresh")
async def refresh(domain: str, req: Request):
    uid=auth(req)
    if not uid:return error(401,"unauthenticated")
    key=idem_key(req)
    try: o=await body_obj(req,allow_empty=True)
    except TypeError:return error(400,"malformed_request")
    with lock:
        status,sig=idem_check(uid,key,"POST",f"/dossiers/{domain}/refresh",{})
        if status=="missing":return error(400,"missing_idempotency_key")
        if status=="invalid":return error(422,"validation_failed")
        if status=="reuse":return error(409,"idempotency_key_reuse")
        if status=="replay":return json_response(sig)
    try: normalized=norm_domain(domain)
    except TypeError:return error(400,"malformed_request")
    except Exception:return error(422,"validation_failed")
    with lock:
        d=state["dossiers"].get(normalized)
        if not d:
            remove_idem(uid,key)
            return error(404,"not_found")
        result={"dossier_id":d["dossier_id"],"domain":normalized,"state":"building"}
        save_idem(uid,key,sig,result)
        should_start=d["state"]!="building"
    if should_start:
        try: await start_build(normalized,result["dossier_id"])
        except Exception:
            remove_idem(uid,key)
            return error(503,"provider_unavailable")
    return json_response(result,202)

@app.get("/dossiers")
async def list_dossiers(req: Request, q: str|None=None, limit: str="50", offset: str="0"):
    if not auth(req):return error(401,"unauthenticated")
    if not re.fullmatch(r"[0-9]+",limit) or not re.fullmatch(r"[0-9]+",offset):return error(422,"validation_failed")
    lim=int(limit); off=int(offset)
    if not 1<=lim<=200:return error(422,"validation_failed")
    with lock:
        ds=sorted(state["dossiers"].values(),key=lambda d:d["domain"])
        if q is not None:
            q=q.casefold(); ds=[d for d in ds if q in d["domain"].casefold() or (d["fields"]["legal_name"]["value"] and q in str(d["fields"]["legal_name"]["value"]).casefold())]
        page=ds[off:off+lim]
        items=[{"dossier_id":d["dossier_id"],"domain":d["domain"],"state":d["state"],"legal_name":d["fields"]["legal_name"]["value"],"researched_at":d["researched_at"],"spent_units":d["spent_units"]} for d in page]
        return json_response({"dossiers":items,"has_more":off+lim<len(ds)})

@app.post("/_test/export")
@app.get("/_test/export")
async def export_state():
    with lock:
        snap=copy.deepcopy(state)
        # A running build is exported as the last completed snapshot.
        for d in snap["dossiers"].values():
            if d["state"]=="building":d["state"]="ready" if d["researched_at"] else "failed"
        snap["clock"]=state["clock"]
        snap["idem"]=[{"uid":k[0],"key":k[1],**v} for k,v in snap["idem"].items()]
    return json_response({"track":"dossier","format_version":1,"state":snap})

@app.post("/_test/import")
async def import_state(req: Request):
    global state
    try: obj=await body_obj(req)
    except TypeError:return error(400,"malformed_request")
    try:
        if obj.get("track")!="dossier" or obj.get("format_version")!=1 or not isinstance(obj.get("state"),dict):raise ValueError()
        s=obj["state"]
        required=("users","emails","tokens","dossiers","idem","clock")
        if any(k not in s for k in required) or not all(isinstance(s[k],dict) for k in ("users","emails","tokens","dossiers")) or not isinstance(s["idem"],list):raise ValueError()
        imported=copy.deepcopy(s)
        if not isinstance(imported["clock"],(str,type(None))):raise ValueError()
        idem={}
        for it in imported["idem"]:
            idem[(it["uid"],it["key"]) ]={"signature":it["signature"],"response":it["response"]}
        imported["idem"]=idem
        for domain,d in imported["dossiers"].items():
            if norm_domain(domain)!=domain or d["domain"]!=domain or not isinstance(d["fields"],dict) or set(d["fields"])!=set(FIELDS):raise ValueError()
        for uid,u in imported["users"].items():
            if not isinstance(u,dict) or u.get("id")!=uid or not isinstance(u.get("password_hash"),str):raise ValueError()
        if any(not isinstance(t,str) or not isinstance(uid,str) for t,uid in imported["tokens"].items()):raise ValueError()
    except Exception:return error(422,"validation_failed")
    with lock:
        imported["generation"]=state.get("generation",0)+1
        state=imported
    return Response(status_code=204)

# Reset invalidates every outstanding build before replacing any state.
_reset_original=reset
