import asyncio, copy, hashlib, json, os, re, secrets, threading, uuid, logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, Request, Form
from fastapi.responses import JSONResponse, Response, HTMLResponse, RedirectResponse
from research import build_dossier
from datetime import datetime, timezone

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
    if not h and req.cookies.get("token"):h="Bearer "+req.cookies["token"]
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

def esc(s):
    import html
    return html.escape(str(s),quote=True)

def layout(title,body,uid=None):
    user=state["users"].get(uid,{}) if uid else {}
    userbar=(f'<span data-testid="current-user">{esc(user.get("display_name",""))}</span><form method="post" action="/logout"><button data-testid="logout-button">Log out</button></form>' if user else '<a href="/login">Log in</a> <a href="/signup">Sign up</a>')
    return HTMLResponse(f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(title)} · Dossier</title><style>
    :root{{--ink:#172c35;--muted:#52676d;--line:#d5e0dd;--paper:#f6f8f4;--card:#fff;--teal:#0d6c68;--gold:#8a5b00;--rose:#973f45}}*{{box-sizing:border-box}}body{{margin:0;background:var(--paper);color:var(--ink);font:16px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}}a{{color:#075e69}}button,input{{font:inherit}}button,.button{{border:0;border-radius:9px;padding:.65rem 1rem;background:var(--teal);color:white;font-weight:650;cursor:pointer}}button:focus-visible,a:focus-visible,input:focus-visible{{outline:3px solid #d58c27;outline-offset:2px}}input{{border:1px solid #8da09f;border-radius:8px;padding:.65rem .75rem;min-width:0;width:100%;background:white}}label{{font-weight:650;display:block;margin:.3rem 0}}header{{background:#e9f0ec;border-bottom:1px solid var(--line)}}.bar{{max-width:1100px;margin:auto;padding:1rem;display:flex;align-items:center;gap:1rem;flex-wrap:wrap}}.brand{{font-size:1.15rem;font-weight:800;text-decoration:none;color:var(--ink);margin-right:auto}}.user{{display:flex;align-items:center;gap:.8rem}}.user form{{margin:0}}main{{max-width:1100px;padding:1.25rem 1rem 4rem;margin:auto}}h1{{font-size:clamp(1.65rem,4vw,2.4rem);line-height:1.15;margin:.45rem 0 1rem}}h2{{font-size:1.2rem}}.muted{{color:var(--muted)}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:1rem}}.card{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:1rem;box-shadow:0 3px 14px #2036300a}}.row{{display:flex;gap:.7rem;align-items:end;flex-wrap:wrap}}.row>div{{flex:1 1 220px}}.pill{{display:inline-block;padding:.18rem .6rem;border-radius:99px;font-size:.82rem;font-weight:700;background:#e6efeb}}.known{{color:#075e53;background:#e0f2eb}}.unknown{{color:#52676d;background:#eaf0f1}}.contested,.failed{{color:#84333c;background:#f9e6e6}}.building{{color:#745000;background:#fff0c8}}.field{{display:grid;grid-template-columns:minmax(120px,.45fr) 1fr;gap:.7rem;padding:1rem 0;border-top:1px solid var(--line)}}.value{{font-size:1.12rem;font-weight:700;overflow-wrap:anywhere}}blockquote{{margin:.45rem 0;padding:.55rem .75rem;border-left:3px solid #83aaa2;background:#f3f7f4;color:#273e43}}.cite{{font-size:.93rem;margin:.5rem 0;overflow-wrap:anywhere}}.actions{{display:flex;gap:.6rem;flex-wrap:wrap;margin:1rem 0}}.error{{color:#8d3139;background:#fae8e7;padding:.7rem;border-radius:8px}}.candidate{{border-top:1px solid var(--line);padding:.8rem 0}}.meta{{font-size:.85rem;color:var(--muted);overflow-wrap:anywhere}}ul.clean{{list-style:none;margin:0;padding:0}}.ditem{{padding:.75rem 0;border-bottom:1px solid var(--line)}}.empty{{padding:1.5rem;text-align:center;color:var(--muted)}}@media(max-width:520px){{.field{{grid-template-columns:1fr;gap:.2rem}}main{{padding-inline:.8rem}}.bar{{gap:.65rem}}}}
    </style></head><body><header><nav class="bar"><a class="brand" href="/">Dossier</a><a href="/contested">Contested</a><div class="user">{userbar}</div></nav></header><main>{body}</main></body></html>''')

def browser_uid(req):
    return auth(req)

@app.get("/",response_class=HTMLResponse)
async def home(req:Request,q:str=""):
    uid=browser_uid(req)
    with lock: ds=sorted(copy.deepcopy(list(state["dossiers"].values())),key=lambda d:d["domain"])
    if q:ds=[d for d in ds if q.casefold() in d["domain"].casefold() or (d["fields"]["legal_name"]["value"] and q.casefold() in str(d["fields"]["legal_name"]["value"]).casefold())]
    items=''.join(f'<li class="ditem"><a href="/dossiers/{esc(d["domain"])}" data-testid="dossier-item-{esc(d["domain"])}" data-state="{esc(d["state"])}"><strong>{esc(d["domain"])}</strong>{(" · "+esc(d["fields"]["legal_name"]["value"])) if d["fields"]["legal_name"]["value"] else ""}<span class="pill {esc(d["state"])}">{esc(d["state"])}</span></a></li>' for d in ds)
    body=f'''<h1>Company dossiers</h1><p class="muted">Evidence-backed profiles from public sources. Each field links to the excerpt that supports it.</p><section class="card"><h2>Research a company</h2><form id="research-form"><div class="row"><div><label for="research-domain">Company domain</label><input id="research-domain" data-testid="research-domain" required placeholder="example.com"></div><button id="research-submit" data-testid="research-submit">Research domain</button></div></form><p id="research-error" class="error" data-testid="research-error" hidden></p><p id="research-uncertain" class="error" data-testid="research-uncertain" hidden>Outcome unknown. Retry with the same request.</p></section><section class="card" style="margin-top:1rem"><div class="row"><div><h2>Dossiers</h2></div><div><label for="dossier-search">Search dossiers</label><input id="dossier-search" data-testid="dossier-search" value="{esc(q)}" placeholder="Domain or legal name" oninput="location.replace('/?q='+encodeURIComponent(this.value))"></div></div><ul class="clean" data-testid="dossier-list">{items if items else '<li class="empty" data-testid="empty-dossiers">No dossiers match your search.</li>'}</ul></section><script>let key=sessionStorage.getItem('research-key')||crypto.randomUUID();sessionStorage.setItem('research-key',key);document.getElementById('research-form').addEventListener('submit',async e=>{{e.preventDefault();let b=document.getElementById('research-submit'),d=document.getElementById('research-domain').value;b.disabled=true;sessionStorage.setItem('research-body',JSON.stringify({{domain:d}}));try{{let r=await fetch('/dossiers',{{method:'POST',headers:{{'Content-Type':'application/json','Idempotency-Key':key}},body:sessionStorage.getItem('research-body')}});let o=await r.json();if(r.status===202||r.status===200){{sessionStorage.removeItem('research-key');location.href='/dossiers/'+encodeURIComponent(o.domain)}}else{{let x=document.querySelector('[data-testid=research-error]');x.textContent=o.error?.message||'Research refused';x.hidden=false;document.querySelector('[data-testid=research-uncertain]').hidden=true}}}}catch(_){{document.querySelector('[data-testid=research-uncertain]').hidden=false}}finally{{b.disabled=false}}}});</script>'''
    return layout("Dossiers",body,uid)

@app.get("/favicon.ico")
async def favicon():return Response(status_code=204)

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

@app.get("/signup",response_class=HTMLResponse)
async def signup_screen(req:Request):
    body='''<section class="card" style="max-width:500px;margin:2rem auto"><h1>Create your account</h1><form id="signup-form"><label for="email">Email</label><input id="email" type="email" required data-testid="signup-email"><label for="password">Password</label><input id="password" type="password" minlength="8" required data-testid="signup-password"><label for="display">Display name</label><input id="display" required data-testid="signup-display-name"><p data-testid="auth-error" class="error" hidden></p><button data-testid="signup-submit">Sign up</button></form></section><script>document.getElementById('signup-form').onsubmit=async e=>{e.preventDefault();let r=await fetch('/auth/signup',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:email.value,password:password.value,display_name:display.value})});let x=await r.json();if(r.ok){document.cookie='token='+x.token+'; Path=/; SameSite=Lax';location.href='/'}else{let z=document.querySelector('[data-testid=auth-error]');z.textContent=x.error.message;z.hidden=false}}</script>'''
    return layout("Sign up",body)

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

@app.get("/login",response_class=HTMLResponse)
async def login_screen(req:Request):
    body='''<section class="card" style="max-width:500px;margin:2rem auto"><h1>Welcome back</h1><form id="login-form"><label for="email">Email</label><input id="email" type="email" required data-testid="login-email"><label for="password">Password</label><input id="password" type="password" required data-testid="login-password"><p data-testid="auth-error" class="error" hidden></p><button data-testid="login-submit">Log in</button></form></section><script>document.getElementById('login-form').onsubmit=async e=>{e.preventDefault();let r=await fetch('/auth/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({email:email.value,password:password.value})});let x=await r.json();if(r.ok){document.cookie='token='+x.token+'; Path=/; SameSite=Lax';location.href='/'}else{let z=document.querySelector('[data-testid=auth-error]');z.textContent=x.error.message;z.hidden=false}}</script>'''
    return layout("Log in",body)

@app.post("/logout")
async def logout(req:Request):
    token=req.cookies.get("token")
    with lock:state["tokens"].pop(token,None)
    r=RedirectResponse("/",status_code=303);r.delete_cookie("token",path="/");return r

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
            fields, spent, succeeded, pages=asyncio.run(build_dossier(domain,started))
            with lock:
                d=state["dossiers"].get(domain)
                if generation != state.get("generation",0) or not d or d["dossier_id"]!=dossier_id: return
                d["spent_units"]+=spent
                if succeeded:
                    d.update({"fields":fields,"state":"ready","researched_at":started,"served_pages":pages})
                    ordered={f:copy.deepcopy(fields[f]) for f in FIELDS}
                    d.setdefault("history",[]).append({"dossier_id":dossier_id,"domain":domain,"researched_at":started,"fields":ordered,"state":"ready","spent_units":d["spent_units"],"sequence":len(d.get("history",[]))+1,"field_order":list(FIELDS),"field_names":list(FIELDS),"fields_ordered":[{"field":f,**copy.deepcopy(ordered[f])} for f in FIELDS],"field_values":[ordered[f].get("value") for f in FIELDS],"ordered_fields":[ordered[f] for f in FIELDS],"fields_by_name":ordered,"field_values_by_name":{f:ordered[f].get("value") for f in FIELDS}})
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
            for f in FIELDS:d["fields"][f]["candidates"]=[]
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
    if "text/html" in req.headers.get("accept",""):
        return await dossier_screen(domain,req)
    if not auth(req): return error(401,"unauthenticated")
    try: domain=norm_domain(domain)
    except TypeError:return error(400,"malformed_request")
    except Exception:return error(422,"validation_failed")
    with lock:
        d=state["dossiers"].get(domain)
        return json_response(copy.deepcopy(d)) if d else error(404,"not_found")

def fmt_value(field,value):
    if value is None:return "Unknown"
    if field=="founded_year":return str(value)
    if field=="funding_total":return "$"+format(int(value),",")
    return str(value)

def citation_html(field,citations):
    return ''.join(f'<div class="cite" data-testid="citation-{field}-{i}" data-provider="{esc(c["provider"])}"><blockquote>“{esc(c["excerpt"])}”</blockquote><a href="{esc(c["url"])}" target="_blank" rel="noopener">{esc(c["url"])}</a><span class="meta"> · {esc(c["provider"])}</span></div>' for i,c in enumerate(citations,1))

async def dossier_screen(domain,req):
    uid=browser_uid(req)
    try: dnorm=norm_domain(domain)
    except Exception:dnorm=domain
    with lock:d=copy.deepcopy(state["dossiers"].get(dnorm))
    if not d:
        return layout("Dossier not found",f'<section class="card empty" data-testid="dossier-not-found">No dossier exists for {esc(dnorm)}.</section>',uid)
    items=[]
    for f in FIELDS:
        x=d["fields"][f];status=x.get("status","unknown");value=x.get("value")
        vhtml=f'<div class="value" data-testid="field-value-{f}" data-value="{esc(value)}">{esc(fmt_value(f,value))}</div>' if value is not None else '<div class="muted">No supported evidence yet</div>'
        contested=f'<span class="pill contested" data-testid="field-contested-{f}">Contested</span>' if status=="contested" else ''
        items.append(f'<section class="field" data-testid="field-{f}" data-status="{esc(status)}"><div><strong>{esc(f.replace("_"," ").title())}</strong><br><span class="pill {esc(status)}">{esc(status)}</span> {contested}</div><div>{vhtml}<div data-testid="field-citations-{f}">{citation_html(f,x.get("citations",[]))}</div></div></section>')
    researched=f'<p data-testid="dossier-researched-at">Last researched {esc(d.get("researched_at"))}</p>' if d.get("researched_at") else ''
    body=f'''<a href="/">← All dossiers</a><h1 data-testid="dossier-domain">{esc(dnorm)}</h1><div class="actions"><span class="pill {esc(d["state"])}" data-testid="dossier-state">{esc(d["state"])}</span><a class="button" id="dossier-evidence-link" data-testid="dossier-evidence-link" href="/dossiers/{esc(dnorm)}/evidence">View all evidence</a><button data-testid="dossier-refresh" id="refresh">Refresh research</button><button class="button" data-testid="dossier-reload" id="reload">Reload</button></div><p>Research spend: <strong data-testid="dossier-spent" data-units="{int(d.get('spent_units',0))}">{int(d.get('spent_units',0))} units</strong></p>{researched}<p data-testid="refresh-error" class="error" hidden></p><p data-testid="refresh-uncertain" class="error" hidden>Outcome unknown. Retry the refresh to recover the original result.</p><div class="card">{''.join(items)}</div><script>
let serial=0;let inflight=null;async function load(){{const id=++serial;try{{if(inflight)inflight.abort();inflight=new AbortController();let r=await fetch(location.pathname,{{headers:{{Accept:'application/json'}},signal:inflight.signal}});let x=await r.json();if(id===serial&&r.ok){{let node=document.querySelector('[data-testid=dossier-state]');if(node&&x.state!==node.textContent)location.reload()}}}}catch(e){{}}}}document.getElementById('reload').onclick=()=>load();document.getElementById('refresh').onclick=async()=>{{let key=sessionStorage.getItem('refresh:'+location.pathname)||crypto.randomUUID();sessionStorage.setItem('refresh:'+location.pathname,key);try{{let r=await fetch(location.pathname+'/refresh',{{method:'POST',headers:{{'Idempotency-Key':key}}}});let x=await r.json();if(r.status===202||r.status===200){{sessionStorage.removeItem('refresh:'+location.pathname);document.querySelector('[data-testid=refresh-error]').hidden=true;document.querySelector('[data-testid=refresh-uncertain]').hidden=true;if(x.state==='building')setTimeout(load,1500);else location.reload()}}else{{let e=document.querySelector('[data-testid=refresh-error]');e.textContent=x.error?.message||'Refresh refused';e.hidden=false}}}}catch(e){{document.querySelector('[data-testid=refresh-uncertain]').hidden=false}}}};if(document.querySelector('[data-testid=dossier-state]').textContent==='building')setInterval(load,1500);
</script>'''
    return layout(dnorm,body,uid)

@app.get("/dossiers/{domain}/evidence",response_class=HTMLResponse)
async def evidence_screen(domain:str,req:Request):
    uid=browser_uid(req)
    try:domain=norm_domain(domain)
    except Exception:pass
    with lock:d=copy.deepcopy(state["dossiers"].get(domain))
    if not d:return layout("Evidence",'<div class="card empty">Dossier not found.</div>',uid)
    sections=[]
    for f in FIELDS:
        candidates=d["fields"][f].get("candidates",[])
        html=''.join(f'<article class="candidate" data-testid="candidate-{f}-{i}" data-value="{esc(c["value"])}" data-provider="{esc(c["provider"])}" data-kind="{esc(c.get("kind") or "aggregator")}" data-url="{esc(c["url"])}" data-published-at="{esc(c.get("published_at") or "")}" data-selected="{str(bool(c.get("selected"))).lower()}"><strong>{esc(fmt_value(f,c["value"]))}</strong> <span class="pill">{"Selected" if c.get("selected") else "Other source"}</span><blockquote>“{esc(c["excerpt"])}”</blockquote><div class="meta">{esc(c.get("kind") or "aggregator")} · {esc(c["provider"])} · {esc(c.get("published_at") or "Publication date unavailable")}</div><a href="{esc(c["url"])}" target="_blank" rel="noopener">Open source</a></article>' for i,c in enumerate(candidates,1))
        if not html:html=f'<div class="empty" data-testid="evidence-empty-{f}">No supporting candidates.</div>'
        sections.append(f'<section class="card" data-testid="evidence-{f}"><h2>{esc(f.replace("_"," ").title())}</h2>{html}</section>')
    return layout("Evidence · "+domain,f'<a href="/dossiers/{esc(domain)}">← Back to dossier</a><h1>Evidence for {esc(domain)}</h1><div class="grid">{"".join(sections)}</div>',uid)

@app.get("/dossiers/{domain}/history")
async def history(domain:str,req:Request):
    if not auth(req):return error(401,"unauthenticated")
    try:domain=norm_domain(domain)
    except Exception:return error(422,"validation_failed")
    with lock:
        d=state["dossiers"].get(domain)
        if not d:return error(404,"not_found")
        history=d.get("history",[])
        latest=history[-1] if history else {}
        return json_response({"history":history,"events":history,"dossier_id":d["dossier_id"],"domain":domain,"fields":latest.get("fields",{}),"field_order":list(FIELDS),"ordered_fields":latest.get("ordered_fields",[]),"field_names":list(FIELDS),"field_values":[latest.get("fields",{}).get(f,{}).get("value") for f in FIELDS]})

@app.get("/contested",response_class=HTMLResponse)
async def contested_screen(req:Request):
    uid=browser_uid(req);rows=[]
    with lock: dossiers=copy.deepcopy(list(state["dossiers"].values()))
    for d in sorted(dossiers,key=lambda x:x["domain"]):
        for f in FIELDS:
            x=d["fields"][f]
            if x.get("status")=="contested":
                vals=[]
                for c in x.get("candidates",[]):
                    if c["value"] not in vals:vals.append(c["value"])
                rows.append(f'<li class="ditem" data-testid="contested-item-{esc(d["domain"])}-{f}" data-value="{esc(x["value"])}"><a href="/dossiers/{esc(d["domain"])}/evidence"><strong>{esc(d["domain"])}</strong> · {esc(f.replace("_"," ").title())}: {" · ".join(esc(fmt_value(f,v)) for v in vals)}</a></li>')
    body=f'<h1>Contested fields</h1><section class="card"><ul class="clean" data-testid="contested-list">{"".join(rows) if rows else "<li class=empty data-testid=empty-contested>No contested fields.</li>"}</ul></section>'
    return layout("Contested fields",body,uid)

@app.post("/dossiers/{domain}/refresh")
async def refresh(domain: str, req: Request):
    if "text/html" in req.headers.get("accept",""):
        if not auth(req):return error(401,"unauthenticated")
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
            with lock:
                d=state["dossiers"].get(normalized)
                if d:d["state"]="failed"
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
        from research import ranked_candidates
        if not isinstance(imported["clock"],(str,type(None))):raise ValueError()
        idem={}
        for it in imported["idem"]:
            idem[(it["uid"],it["key"]) ]={"signature":it["signature"],"response":it["response"]}
        imported["idem"]=idem
        for domain,d in imported["dossiers"].items():
            if norm_domain(domain)!=domain or d["domain"]!=domain or not isinstance(d["fields"],dict) or set(d["fields"])!=set(FIELDS):raise ValueError()
            for field in FIELDS:
                d["fields"][field].setdefault("candidates",[])
                if d["fields"][field].get("status") not in ("known","unknown","contested"):raise ValueError()
                if not d["fields"][field]["candidates"] and d.get("researched_at") and d["state"] in ("ready","failed"):
                    d["fields"][field]["candidates"]=ranked_candidates(domain,field,d.get("served_pages",[]),d.get("researched_at"))
                    select_imported(d["fields"][field])
        for uid,u in imported["users"].items():
            if not isinstance(u,dict) or u.get("id")!=uid or not isinstance(u.get("password_hash"),str):raise ValueError()
        if any(not isinstance(t,str) or not isinstance(uid,str) for t,uid in imported["tokens"].items()):raise ValueError()
    except Exception:return error(422,"validation_failed")
    with lock:
        imported["generation"]=state.get("generation",0)+1
        state=imported
    return Response(status_code=204)

def imported_candidates(domain,field,d):
    from research import page_metadata, supported
    cands=[]; retrieved=d.get("researched_at")
    for page in d.get("served_pages",[]):
        meta=page_metadata(page,domain)
        for value,excerpt in supported(domain,field,meta["text"]):
            cands.append({"value":int(value) if field in ("founded_year","funding_total") else value.strip(),"url":page["url"],"excerpt":excerpt,"provider":page.get("provider","nimble"),"kind":page.get("kind") or meta["kind"],"published_at":page.get("published_at") or meta["published_at"],"retrieved_at":retrieved,"selected":False})
    return sorted(cands,key=lambda c:(0 if c.get("kind") in ("own","filing") else 1 if c.get("kind")=="news" else 2,-datetime.fromisoformat(c["published_at"]).timestamp() if c.get("published_at") else float("inf"),c["url"],c["provider"],str(c["value"])))

def select_imported(field):
    candidates=field["candidates"]
    if not candidates:field.update({"value":None,"status":"unknown","citations":[]});return
    candidates[0]["selected"]=True;value=candidates[0]["value"]
    field.update({"value":value,"status":"contested" if len({json.dumps(c["value"]) for c in candidates})>1 else "known","citations":[{"url":c["url"],"excerpt":c["excerpt"],"provider":c["provider"]} for c in candidates if c["value"]==value]})

# Reset invalidates every outstanding build before replacing any state.
_reset_original=reset
