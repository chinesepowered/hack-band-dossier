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
ALL_FIELDS = FIELDS + ("executives","investors")
TITLE_FIELDS={"cfo":("chief financial officer","CFO"),"coo":("chief operating officer","COO"),"cto":("chief technology officer","CTO")}
RANGES = [(1,10),(11,50),(51,200),(201,500),(501,1000),(1001,5000),(5001,10000)]
lock = threading.RLock()
state = {"users": {}, "emails": {}, "tokens": {}, "dossiers": {}, "idem": {}, "clock": None,"feed":[],"next_seq":1,"build_seq":0,"batches":{},"budget_caps":{}}
batch_budget_locks={}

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

def _executive_candidates(domain,pages,retrieved):
    from research import page_metadata, _sentences, prose, _company_name, _words_match, NEG, PHRASES
    out=[]; company=_company_name(domain)
    for page in pages:
        meta=page_metadata(page,domain)
        for title,phrases in TITLE_FIELDS.items():
            for sentence in _sentences(prose(meta["text"])):
                if not (_words_match(sentence,domain) or _words_match(sentence,company)) or any(_words_match(sentence,n) for n in NEG):continue
                if not any(_words_match(sentence,phrase) for phrase in phrases):continue
                prose_sentence=sentence
                for phrase in phrases:
                    # Skip incomplete title-only statements lacking a person name.
                    if re.search(r"(?:[A-Z][a-z]+\s+){1,2}(?:"+re.escape(phrase)+r")",sentence,re.I) or re.search(re.escape(phrase)+r"\s+(?:of\s+)?[A-Z][a-z]+(?:\s+[A-Z][a-z]+)",sentence,re.I):break
                else:continue
                x=re.sub(re.escape(company)," ",sentence,flags=re.I)
                x=re.sub(re.escape(domain)," ",x,flags=re.I)
                for phrase in phrases:x=re.sub(re.escape(phrase)," ",x,flags=re.I)
                for other in PHRASES["ceo"]:
                    if other not in phrases:x=re.sub(re.escape(other)," ",x,flags=re.I)
                x=re.sub(r"\b(?:CEO|chief executive officer|chief executive)\b", " ", x, flags=re.I)
                m=re.search(r"(?<![A-Za-z0-9])(?:[A-Z][a-z]+(?:[-'][A-Z][a-z]+)?\s+){1,2}[A-Z][a-z]+(?:[-'][A-Z][a-z]+)?(?![A-Za-z0-9])",x)
                if not m:continue
                name=m.group().strip()
                # Keep the original sentence as a verbatim, single-sentence citation.
                out.append({"title":title,"value":name,"url":page["url"],"excerpt":" ".join(sentence.split()),"provider":page.get("provider","nimble"),"kind":page.get("kind") or meta["kind"],"published_at":page.get("published_at") or meta["published_at"],"true_from":page.get("true_from") if page.get("true_from") is not None else meta["true_from"],"origin":page.get("origin") or meta.get("origin"),"learned_at":retrieved,"retrieved_at":retrieved,"selected":False})
    return out

def _ranked(candidates):
    from research import AUTHORITY, PROVIDER_ORDER
    def rec(c):
        if not c.get("published_at"):return (1,0)
        d=datetime.fromisoformat(c["published_at"]).astimezone(timezone.utc)
        return (0,d.toordinal()*86400000000+d.hour*3600000000+d.minute*60000000+d.second*1000000+d.microsecond)
    def vkey(v):return (0,int(v)) if isinstance(v,int) else (1,str(v).strip())
    return sorted(candidates,key=lambda c:(AUTHORITY.get(c.get("kind") or "aggregator",2), -rec(c)[1] if not rec(c)[0] else float("inf"),c.get("url",""),PROVIDER_ORDER.get(c.get("provider"),99),vkey(c.get("value"))))

def _select_field(candidates,field):
    if field=="investors":
        ranked=_ranked(copy.deepcopy(candidates))
        names=sorted({c["value"] for c in ranked if c.get("kind") in ("own","filing") or len({x.get("origin") for x in ranked if x.get("value")==c.get("value") and x.get("origin")})>=2})
        for c in ranked:c["selected"]=c.get("value") in names
        cites=[{"url":c["url"],"excerpt":c["excerpt"],"provider":c["provider"]} for name in names for c in ranked if c.get("value")==name]
        dates=[min((c.get("true_from") for c in ranked if c.get("value")==name and c.get("true_from")),default=None) for name in names]
        origins=sorted({c.get("origin") for c in ranked if c.get("value") in names and c.get("origin")})
        return {"value":names or None,"status":"known" if names else "unknown","true_from":max(dates) if dates and all(dates) else None,"learned_at":max((c.get("learned_at") for c in ranked if c.get("selected")),default=None),"citations":cites,"candidates":ranked,"origins":origins,"corroborated":bool(names) and all(len({c.get("origin") for c in ranked if c.get("value")==n and c.get("origin")})>=2 for n in names),"corroborated_since":None}
    if field=="investors":
        ranked=_ranked(copy.deepcopy(candidates));names=sorted({c["value"] for c in ranked if c.get("kind") in ("own","filing") or len({x.get("origin") for x in ranked if x.get("value")==c.get("value") and x.get("origin")})>=2})
        members=names or None
        for c in ranked:c["selected"]=c.get("value") in names
        cites=[{"url":c["url"],"excerpt":c["excerpt"],"provider":c["provider"]} for name in names for c in ranked if c.get("value")==name]
        dates=[min((c.get("true_from") for c in ranked if c.get("value")==name and c.get("true_from")),default=None) for name in names]
        return {"value":members,"status":"known" if names else "unknown","true_from":max(dates) if dates and all(dates) else None,"learned_at":max((c.get("learned_at") for c in ranked if c.get("selected")),default=None),"citations":cites,"candidates":ranked,"origins":sorted({c.get("origin") for c in ranked if c.get("value") in names and c.get("origin")}),"corroborated":bool(names) and all(len({c.get("origin") for c in ranked if c.get("value")==n and c.get("origin")})>=2 for n in names),"corroborated_since":None}
    if field!="executives":
        ranked=_ranked(copy.deepcopy(candidates))
        for c in ranked:c["selected"]=False
        if not ranked:return {"value":None,"status":"unknown","true_from":None,"learned_at":None,"citations":[],"candidates":[]}
        ranked[0]["selected"]=True;value=ranked[0]["value"]
        cites=[{"url":c["url"],"excerpt":c["excerpt"],"provider":c["provider"]} for c in ranked if c["value"]==value]
        return {"value":value,"status":"contested" if len({json.dumps(c["value"],ensure_ascii=False) for c in ranked})>1 else "known","true_from":ranked[0].get("true_from"),"learned_at":ranked[0].get("learned_at"),"citations":cites,"candidates":ranked}
    ranked=[];members=[];citations=[];contested=False;true_dates=[]
    for title in ("cfo","coo","cto"):
        group=_ranked([copy.deepcopy(c) for c in candidates if c.get("title")==title])
        if not group:continue
        for c in group:c["selected"]=False
        group[0]["selected"]=True;ranked.extend(group)
        vals={json.dumps(c["value"]) for c in group};contested|=len(vals)>1
        members.append({"title":title,"name":group[0]["value"]})
        citations.extend({"url":c["url"],"excerpt":c["excerpt"],"provider":c["provider"]} for c in group if c["value"]==group[0]["value"])
        true_dates.append(group[0].get("true_from"))
    return {"value":members or None,"status":"unknown" if not members else "contested" if contested else "known","true_from":max(true_dates) if true_dates and all(true_dates) else None,"learned_at":max((c.get("learned_at") for c in ranked if c.get("selected")),default=None),"citations":citations,"candidates":ranked}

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

def persist_state():
    path=os.environ.get("DOSSIER_STATE_PATH","/data/dossier-state.json")
    try:
        directory=os.path.dirname(path) or "."
        os.makedirs(directory,exist_ok=True)
        tmp=path+".tmp"
        serial=copy.deepcopy(state)
        caps=serial.get("budget_caps",{})
        for b in serial.get("batches",{}).values():
            cap=caps.get(b.get("batch_id"),{})
            if cap:b["spent_units"]=min(b.get("budget_units",cap.get("used",0)),cap.get("used",0))
        if isinstance(serial.get("idem"),dict):serial["idem"]=[{"uid":k[0],"key":k[1],**v} for k,v in serial["idem"].items()]
        with open(tmp,"w",encoding="utf-8") as f:json.dump(serial,f,separators=(",",":"),ensure_ascii=False)
        os.replace(tmp,path)
    except Exception:logging.exception("state persistence failed")

def load_state():
    global state
    path=os.environ.get("DOSSIER_STATE_PATH","/data/dossier-state.json")
    try:
        with open(path,encoding="utf-8") as f:loaded=json.load(f)
        if isinstance(loaded,dict) and all(k in loaded for k in ("users","emails","tokens","dossiers","idem")):
            if isinstance(loaded["idem"],list):loaded["idem"]={(i["uid"],i["key"]):{"signature":i["signature"],"response":i["response"]} for i in loaded["idem"]}
            loaded.setdefault("feed",[]);loaded.setdefault("next_seq",len(loaded["feed"])+1);loaded.setdefault("build_seq",0)
            state=loaded
    except FileNotFoundError:pass
    except Exception:logging.exception("state load failed")

@app.on_event("startup")
async def load_persisted_state():load_state()

def dated_page_candidates(domain,pages,retrieved_at):
    from research import ranked_candidates, page_metadata, norm_host
    enriched=copy.deepcopy(pages)
    by_url={p.get("url"):p for p in enriched}
    def origin(page,depth=0,visited=None):
        from urllib.parse import urlsplit
        visited=set() if visited is None else visited
        meta=page_metadata(page,domain)
        if meta.get("first_published_by"):return meta["first_published_by"]
        canonical=meta.get("canonical")
        if canonical and canonical!=page.get("url"):
            if depth>=3 or canonical in visited:return norm_host(urlsplit(canonical).hostname or "")
            original=by_url.get(canonical)
            if original:return origin(original,depth+1,visited|{page.get("url")})
            return norm_host(urlsplit(canonical).hostname or "")
        if meta.get("lookalike"):return domain
        return meta.get("registrant") or norm_host(urlsplit(page.get("url","")).hostname or "")
    for p in enriched:
        meta=page_metadata(p,domain);p.update({"kind":meta["kind"],"published_at":meta["published_at"],"true_from":meta["true_from"],"registrant":meta["registrant"],"origin":origin(p)})
    data={f:ranked_candidates(domain,f,enriched,retrieved_at) for f in FIELDS}
    for f in FIELDS:
        data[f]=_select_field(data[f],f)
        data[f].setdefault("origins",[]);data[f].setdefault("corroborated",False);data[f].setdefault("corroborated_since",None)
    data["executives"]=_ranked(_executive_candidates(domain,enriched,retrieved_at))
    from research import supported
    investors=[]
    for p in enriched:
        meta=page_metadata(p,domain)
        for name,excerpt in supported(domain,"investors",meta["text"]):
            investors.append({"value":name,"url":p["url"],"excerpt":excerpt,"provider":p.get("provider","nimble"),"kind":meta["kind"],"published_at":meta["published_at"],"true_from":meta["true_from"],"origin":p.get("origin"),"learned_at":retrieved_at,"retrieved_at":retrieved_at,"selected":False})
    data["investors"]=_ranked(investors)
    data["investors"]=_select_field(data["investors"],"investors")
    for f in ALL_FIELDS:
        field=data.get(f,{})
        candidates=field.get("candidates",[])
        if f in FIELDS:
            names=sorted({c.get("origin") for c in candidates if c.get("origin") and c.get("value")==field.get("value")})
            field.update({"origins":names,"corroborated":len(names)>=2,"corroborated_since":retrieved_at if len(names)>=2 else None})
        data[f]=field
    return data

def add_corroboration(field_obj,standing=None,since=None):
    cands=field_obj.get("candidates",[]);value=field_obj.get("value")
    if value is None:
        field_obj.update({"origins":[],"corroborated":False,"corroborated_since":None});return field_obj
    matching=[c for c in cands if c.get("value")==value]
    origins=sorted({c.get("origin") or c.get("registrant") or "" for c in matching if c.get("origin") or c.get("registrant")})
    field_obj["origins"]=origins;field_obj["corroborated"]=len(origins)>=2;field_obj["corroborated_since"]=since if len(origins)>=2 else None
    for c in cands:
        c.setdefault("origin",c.get("registrant") or "")
    if field_obj.get("value") is not None and not field_obj["origins"]:
        field_obj["origins"]=sorted({c.get("origin") for c in cands if c.get("selected") and c.get("origin")})
        field_obj["corroborated"]=len(field_obj["origins"])>=2
    return field_obj

def history_value(field_obj):
    if not isinstance(field_obj,dict):
        return {"value":None,"true_from":None,"learned_at":None,"citations":[]}
    return {"value":field_obj.get("value"),"true_from":field_obj.get("true_from"),"learned_at":field_obj.get("learned_at"),"citations":copy.deepcopy(field_obj.get("citations",[]))}

def record_build_transition(d,old_fields,new_fields,build_time,first_ready=False):
    hist=d.setdefault("field_history",{f:[] for f in ALL_FIELDS})
    for field in ALL_FIELDS:
        if field in ("executives","investors") and not old_fields.get(field,{}).get("value") and not new_fields.get(field,{}).get("value"):
            continue
        before=old_fields.get(field,{"value":None,"true_from":None,"learned_at":None,"citations":[]})
        after=new_fields.get(field,{"value":None,"true_from":None,"learned_at":None,"citations":[]})
        if first_ready:
            if after.get("value") is not None:hist[field].append({**history_value(after),"type":"initial"})
            continue
        if before.get("value")==after.get("value"):continue
        initial=not hist[field]
        typ="initial" if initial else "change"
        if field=="investors" and before.get("value") is not None and after.get("value") is not None:
            old=set(before["value"]);new=set(after["value"]);diff=old.symmetric_difference(new)
            old_dates={c["value"]:c.get("true_from") for c in before.get("candidates",[])};new_dates={c["value"]:c.get("true_from") for c in after.get("candidates",[])}
            correction=bool(diff) and all(name in old and name in new and old_dates.get(name) is not None and new_dates.get(name) is not None and new_dates[name]<=old_dates[name] for name in diff)
            if not initial:typ="correction" if correction else "change"
        elif field=="executives" and before.get("value") and after.get("value"):
            old={m["title"]:m["name"] for m in before["value"]};new={m["title"]:m["name"] for m in after["value"]}
            diffs=[t for t in ("cfo","coo","cto") if old.get(t)!=new.get(t)]
            correction=bool(diffs) and all(t in old and t in new and (of:=_executive_true(before,t)) is not None and (nf:=_executive_true(after,t)) is not None and nf<=of for t in diffs)
            if not initial:typ="correction" if correction else "change"
        elif before.get("value") is not None and after.get("value") is not None and not initial:
            a=before.get("true_from");b=after.get("true_from");typ="correction" if a is not None and b is not None and b<=a else "change"
        entry={**history_value(after),"type":typ}
        hist[field].append(entry)
        if not initial:
            item={"seq":state["next_seq"],"domain":d["domain"],"field":field,"type":typ,"from":before.get("value"),"to":after.get("value"),"true_from":after.get("true_from"),"learned_at":build_time}
            state["next_seq"]+=1;state["feed"].append(item)
    # Update standing sources and corroboration transition timestamps after each ready build.
    for field in ALL_FIELDS:
        cur=new_fields.get(field,{})
        if cur.get("value") is None:
            cur.update({"origins":[],"corroborated":False,"corroborated_since":None});continue
        old=old_fields.get(field,{})
        same=(old.get("value")==cur.get("value"))
        prior=d.setdefault("standing_origins",{}).get(field,{}) if same else {}
        cands=cur.get("candidates",[])
        if field in FIELDS:
            selected=[c for c in cands if c.get("value")==cur.get("value")]
            origins=set(prior.get("origins",[]))|{c.get("origin") for c in selected if c.get("origin")}
            is_corroborated=len(origins)>=2
        elif field=="executives":
            origins_by_title=copy.deepcopy(prior.get("origins_by_title",{}))
            members=cur.get("value") or []
            for member in members:
                title=member["title"]; names={c.get("origin") for c in cands if c.get("title")==title and c.get("value")==member["name"] and c.get("origin")}
                origins_by_title[title]=sorted(set(origins_by_title.get(title,[]))|names)
            origins=set(o for x in origins_by_title.values() for o in x);is_corroborated=bool(members) and all(len(origins_by_title.get(m["title"],[]))>=2 for m in members)
            prior["origins_by_title"]=origins_by_title
        else:
            members=cur.get("value") or [];names=set(members)
            origins_by_name=copy.deepcopy(prior.get("origins_by_name",{}))
            for name in names:origins_by_name[name]=sorted(set(origins_by_name.get(name,[]))|{c.get("origin") for c in cands if c.get("value")==name and c.get("origin")})
            origins=set(o for x in origins_by_name.values() for o in x);is_corroborated=bool(members) and all(len(origins_by_name.get(n,[]))>=2 for n in members);prior["origins_by_name"]=origins_by_name
        since=prior.get("corroborated_since") if same and prior.get("corroborated_since") else (build_time if is_corroborated else None)
        cur.update({"origins":sorted(origins),"corroborated":is_corroborated,"corroborated_since":since})
        d.setdefault("standing_origins",{})[field]={**prior,"origins":sorted(origins),"corroborated_since":since}
    inv=new_fields.get("investors",{})
    if inv.get("value") is not None:
        standing=d.setdefault("standing_origins",{}).get("investors",{});by_name=copy.deepcopy(standing.get("origins_by_name",{}))
        for name in inv["value"]:
            by_name[name]=sorted(set(by_name.get(name,[]))|{c.get("origin") for c in inv.get("candidates",[]) if c.get("value")==name and c.get("origin")})
        corroborated=bool(inv["value"]) and all(len(by_name.get(name,[]))>=2 for name in inv["value"])
        since=standing.get("corroborated_since") or (build_time if corroborated else None)
        inv.update({"origins":sorted({o for xs in by_name.values() for o in xs}),"corroborated":corroborated,"corroborated_since":since})
        d.setdefault("standing_origins",{})["investors"]={"origins_by_name":by_name,"corroborated_since":since}

def _executive_true(field_obj,title):
    for c in field_obj.get("candidates",[]):
        if c.get("title")==title and c.get("selected"):return c.get("true_from")
    return None

def selected_at_true_at(domain,field,builds,true_at,as_of_build_order=None):
    versions=[]
    for b in builds:
        if b.get("outcome")!="ready" or as_of_build_order is not None and b.get("order",0)>as_of_build_order:continue
        pages={p.get("url"):p for p in b.get("pages",[])}
        candidates=b.get("fields",{}).get(field,{}).get("candidates",[])
        urls=set(pages)|{c.get("url") for c in candidates if c.get("url")}
        for url in urls:
            page=pages.get(url,{})
            group=[c for c in candidates if c.get("url")==url]
            meta=page
            date=meta.get("true_from")
            if date is None and group:date=group[0].get("true_from")
            versions.append({"order":b.get("order",0),"date":date,"url":url,"candidates":group})
    versions.sort(key=lambda v:(v["order"],v["url"]))
    active=[]
    for i,v in enumerate(versions):
        if v["date"] is None or v["date"]>true_at:continue
        end=None
        for later in versions[i+1:]:
            if later["url"]!=v["url"]:continue
            if later["date"] is None or later["date"]>=v["date"]:end=later["date"]
        if end is None or true_at<end:active.extend(v["candidates"])
    chosen=_select_field(active,field)
    return chosen

@app.get("/changes")
async def get_changes(req:Request,since:str="0",limit:str="50"):
    if not auth(req):return error(401,"unauthenticated")
    if not re.fullmatch(r"[0-9]+",since) or not re.fullmatch(r"[0-9]+",limit) or not 1<=int(limit)<=200:return error(422,"validation_failed")
    with lock:
        rows=[x for x in state["feed"] if x["seq"]>int(since)]; page=rows[:int(limit)]
    return json_response({"changes":page,"has_more":len(rows)>len(page)})

@app.post("/batches")
async def create_batch(req:Request):
    uid=auth(req)
    if not uid:return error(401,"unauthenticated")
    key=idem_key(req)
    try:o=await body_obj(req)
    except TypeError:return error(400,"malformed_request")
    domains=o.get("domains");budget=o.get("budget_units")
    # Batch validation has explicit 422 semantics for every missing/wrongly typed item.
    if not isinstance(domains,list) or not domains or len(domains)>50 or not isinstance(budget,int) or isinstance(budget,bool) or not 1<=budget<=100000:return error(422,"validation_failed")
    try:normed=[norm_domain(x) for x in domains]
    except Exception:return error(422,"validation_failed")
    if len(set(normed))!=len(normed):return error(422,"validation_failed")
    body={"domains":domains,"budget_units":budget}
    with lock:
        status,sig=idem_check(uid,key,"POST","/batches",body)
        if status=="missing":return error(400,"missing_idempotency_key")
        if status=="invalid":return error(422,"validation_failed")
        if status=="reuse":return error(409,"idempotency_key_reuse")
        if status=="replay":return json_response(sig)
        bid=fresh_id("b");entries=[];to_build=[]
        for domain in normed:
            d=state["dossiers"].get(domain)
            if not d:
                fields=empty_fields()
                for f in FIELDS:fields[f].update({"candidates":[],"true_from":None,"learned_at":None,"origins":[],"corroborated":False,"corroborated_since":None})
                fields["executives"]={"value":None,"status":"unknown","true_from":None,"learned_at":None,"citations":[],"candidates":[]}
                fields["investors"]={"value":None,"status":"unknown","true_from":None,"learned_at":None,"citations":[],"candidates":[],"origins":[],"corroborated":False,"corroborated_since":None}
                d={"dossier_id":fresh_id("d"),"domain":domain,"state":"building","researched_at":None,"spent_units":0,"fields":fields,"builds":[],"field_history":{f:[] for f in ALL_FIELDS},"history":[]}
                d["standing_origins"]={f:{} for f in ALL_FIELDS}
                state["dossiers"][domain]=d;to_build.append(domain);entries.append({"domain":domain,"state":"building"})
            else:entries.append({"domain":domain,"state":d["state"]})
        batch={"batch_id":bid,"owner":uid,"state":"running" if to_build else "done","budget_units":budget,"spent_units":0,"dossiers":entries,"pending":len(to_build)}
        state.setdefault("batches",{})[bid]=batch
        cap={"limit":budget,"used":0};state.setdefault("budget_caps",{})[bid]=cap;batch_budget_locks[bid]=threading.Lock()
        state.setdefault("dossier_batch",{})
        for domain in to_build:state["dossier_batch"][domain]=bid
        result={k:batch[k] for k in ("batch_id","state","budget_units","spent_units","dossiers")};save_idem(uid,key,sig,result);persist_state()
    for domain in to_build:await start_build(domain,state["dossiers"][domain]["dossier_id"])
    return json_response(result,202)

@app.get("/batches/{batch_id}")
async def get_batch(batch_id:str,req:Request):
    uid=auth(req)
    if not uid:return error(401,"unauthenticated")
    with lock:
        b=state.get("batches",{}).get(batch_id)
        if not b or b.get("owner")!=uid:return error(404,"not_found")
        return json_response({k:b[k] for k in ("batch_id","state","budget_units","spent_units","dossiers")})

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
            state.update({"users":{},"emails":{},"tokens":{},"dossiers":{},"idem":{},"clock":t,"feed":[],"next_seq":1,"build_seq":0})
            state["generation"]=generation
            for u in users: seed_user(u)
            persist_state()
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
        persist_state()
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
        persist_state()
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
        persist_state()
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
            budget_cap=None
            with lock:
                batch_id=state.get("dossier_batch",{}).get(domain)
                if batch_id:budget_cap=state.get("budget_caps",{}).get(batch_id)
            fields, spent, succeeded, pages=asyncio.run(build_dossier(domain,started,budget_cap=budget_cap))
            with lock:
                d=state["dossiers"].get(domain)
                if generation != state.get("generation",0) or not d or d["dossier_id"]!=dossier_id: return
                current_order=state["build_seq"]
                d["spent_units"]+=spent
                if budget_cap is not None:
                    batch=state.get("batches",{}).get(batch_id)
                    if batch:batch["spent_units"]=budget_cap.get("used",0)
                if succeeded:
                    old=copy.deepcopy(d.get("fields",{}))
                    if not old:
                        old={f:{"value":None,"status":"unknown","true_from":None,"learned_at":None,"citations":[],"candidates":[]} for f in ALL_FIELDS}
                    new_fields=copy.deepcopy(fields)
                    new_fields.setdefault("investors",_select_field([],"investors"))
                    # Learn candidates on first acquisition by field/value/page/provider.
                    prior_candidates=[c for f in ALL_FIELDS for c in d.get("fields",{}).get(f,{}).get("candidates",[])]
                    for f in FIELDS:new_fields[f].setdefault("true_from",new_fields[f].get("candidates",[{}])[0].get("true_from") if new_fields[f].get("candidates") else None)
                    for c in new_fields.get("executives",{}).get("candidates",[]):
                        prior=next((x for x in prior_candidates if x.get("title")==c.get("title") and x.get("value")==c.get("value") and x.get("url")==c.get("url") and x.get("provider")==c.get("provider")),None)
                        c["learned_at"]=prior.get("learned_at") if prior else started
                    for c in new_fields.get("investors",{}).get("candidates",[]):
                        prior=next((x for x in prior_candidates if x.get("value")==c.get("value") and x.get("url")==c.get("url") and x.get("provider")==c.get("provider")),None)
                        c["learned_at"]=prior.get("learned_at") if prior else started
                    new_fields["executives"]=_select_field(new_fields.get("executives",{}).get("candidates",[]),"executives")
                    for f in FIELDS:
                        for c in new_fields[f].get("candidates",[]):
                            prior=next((x for x in prior_candidates if x.get("value")==c.get("value") and x.get("url")==c.get("url") and x.get("provider")==c.get("provider")),None)
                            c["learned_at"]=prior.get("learned_at") if prior else started
                            if c.get("true_from") is None:c["true_from"]=None
                        selected=_select_field(new_fields[f].get("candidates",[]),f)
                        selected["candidates"]=new_fields[f].get("candidates",[])
                        new_fields[f]=selected
                    selected_investors=_select_field(new_fields.get("investors",{}).get("candidates",[]),"investors")
                    selected_investors["candidates"]=new_fields.get("investors",{}).get("candidates",[])
                    new_fields["investors"]=selected_investors
                    for f in ("executives","investors"):
                        selected=_select_field(new_fields.get(f,{}).get("candidates",[]),f)
                        selected["candidates"]=new_fields.get(f,{}).get("candidates",[])
                        new_fields[f]=selected
                    # Stage 4 investor field must be present for every dossier snapshot.
                    new_fields.setdefault("investors",_select_field([],"investors"))
                    first_ready=not any(b.get("outcome")=="ready" for b in d.get("builds",[]))
                    state["build_seq"]+=1
                    build={"order":state["build_seq"],"time":started,"outcome":"ready","spent_units":spent,"pages":copy.deepcopy(pages),"fields":copy.deepcopy(new_fields)}
                    d.setdefault("builds",[]).append(build)
                    record_build_transition(d,old,new_fields,started,first_ready=first_ready)
                    for field in ALL_FIELDS:
                        add_corroboration(new_fields[field],d.get("standing_origins",{}).get(field),new_fields[field].get("corroborated_since"))
                    d.update({"fields":new_fields,"state":"ready","researched_at":started,"served_pages":pages})
                    ordered={f:copy.deepcopy(new_fields[f]) for f in ALL_FIELDS}
                    d.setdefault("history",[]).append({"dossier_id":dossier_id,"domain":domain,"researched_at":started,"fields":ordered,"state":"ready","spent_units":d["spent_units"],"sequence":len(d.get("history",[]))+1,"field_order":list(FIELDS),"field_names":list(FIELDS),"fields_ordered":[{"field":f,**copy.deepcopy(ordered[f])} for f in FIELDS],"field_values":[ordered[f].get("value") for f in FIELDS],"ordered_fields":[ordered[f] for f in FIELDS],"fields_by_name":ordered,"field_values_by_name":{f:ordered[f].get("value") for f in FIELDS}})
                    persist_state()
                    update_batch_build(domain,spent,"ready")
                else:
                    d["state"]="failed"
                    state["build_seq"]+=1;d.setdefault("builds",[]).append({"order":state["build_seq"],"time":started,"outcome":"failed","spent_units":spent,"pages":[]})
                    persist_state()
                    update_batch_build(domain,spent,"failed")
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

def update_batch_build(domain,spent,outcome):
    with lock:
        batch_id=state.get("dossier_batch",{}).get(domain)
        if not batch_id:return
        batch=state.get("batches",{}).get(batch_id)
        if not batch:return
        batch["spent_units"]=min(batch["budget_units"],max(batch.get("spent_units",0),state.get("budget_caps",{}).get(batch_id,{}).get("used",0)))
        entry=next((x for x in batch.get("dossiers",[]) if x["domain"]==domain),None)
        if entry:entry["state"]="ready" if outcome=="ready" else "failed"
        if not any(x.get("state")=="building" for x in batch.get("dossiers",[])):batch["state"]="done"
        persist_state()

def save_idem(uid,key,sig,response):
    if sig is not None:
        state["idem"][(uid,key)]={"signature":sig,"response":copy.deepcopy(response)}
        persist_state()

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
            initial=empty_fields()
            for f in FIELDS:initial[f].update({"candidates":[],"true_from":None,"learned_at":None})
            initial["executives"]={"value":None,"status":"unknown","true_from":None,"learned_at":None,"citations":[],"candidates":[]}
            d={"dossier_id":fresh_id("d"),"domain":domain,"state":"building","researched_at":None,"spent_units":0,"fields":initial,"builds":[],"field_history":{f:[] for f in ALL_FIELDS}}
            for f in FIELDS:d["fields"][f].update({"candidates":[],"true_from":None,"learned_at":None})
            d["fields"]["executives"]={"value":None,"status":"unknown","true_from":None,"learned_at":None,"citations":[],"candidates":[]}
            d["builds"]=[];d["field_history"]={f:[] for f in ALL_FIELDS}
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
        as_of=req.query_params.get("as_of")
        if as_of is not None:
            try:
                instant=datetime.fromisoformat(as_of.replace("Z","+00:00"))
                if re.search(r"(?:Z|[+-]\d\d:\d\d)$",as_of) is None:raise ValueError()
            except Exception:return error(422,"validation_failed")
            if not d:return error(404,"not_found")
            ready=[b for b in d.get("builds",[]) if b.get("outcome")=="ready" and datetime.fromisoformat(b["time"])<=instant]
            if not ready:return error(404,"not_found")
            b=max(ready,key=lambda x:x["order"])
            spend=sum(x.get("spent_units",0) for x in d.get("builds",[]) if datetime.fromisoformat(x["time"])<=instant)
            snap=copy.deepcopy(d);snap.update({"state":"ready","fields":copy.deepcopy(b["fields"]),"researched_at":b["time"],"spent_units":spend})
            snap["fields"].setdefault("executives",{"value":None,"status":"unknown","true_from":None,"learned_at":None,"citations":[],"candidates":[]})
            return json_response(snap)
        if not d:return error(404,"not_found")
        result=copy.deepcopy(d)
        result["fields"].setdefault("executives",{"value":None,"status":"unknown","true_from":None,"learned_at":None,"citations":[],"candidates":[]})
        for f in FIELDS:
            if f in result["fields"]:
                result["fields"][f].setdefault("true_from",None);result["fields"][f].setdefault("learned_at",None)
        if result.get("history"):
            first=result["history"][0]
            for field in ALL_FIELDS:
                if field in result.get("fields",{}) and result["fields"][field].get("value") is not None:
                    result["fields"][field]["learned_at"]=next((e.get("learned_at") for e in result.get("field_history",{}).get(field,[]) if e.get("value")==result["fields"][field].get("value")),result["fields"][field].get("learned_at"))
        if result.get("history") and result["history"] and not result.get("field_history"):
            result["fields"]={}
            for f in ALL_FIELDS:
                entries=[]
                for h in result["history"]:
                    snapshot=h.get("fields",{}).get(f)
                    if snapshot and snapshot.get("value") is not None:entries.append(snapshot)
                result["fields"][f]=entries[-1] if entries else {"value":None,"status":"unknown","true_from":None,"learned_at":None,"citations":[],"candidates":[]}
        return json_response(result)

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

@app.get("/dossiers/{domain}/values")
async def temporal_values(domain:str,req:Request,true_at:str|None=None,as_of:str|None=None):
    if not auth(req):return error(401,"unauthenticated")
    try:domain=norm_domain(domain)
    except Exception:return error(422,"validation_failed")
    if true_at is None or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",true_at):return error(422,"validation_failed")
    try:datetime.strptime(true_at,"%Y-%m-%d")
    except Exception:return error(422,"validation_failed")
    at=now() if as_of is None else as_of
    try:
        when=datetime.fromisoformat(at.replace("Z","+00:00"))
        if as_of is not None and re.search(r"(?:Z|[+-]\d\d:\d\d)$",as_of) is None:raise ValueError()
    except Exception:return error(422,"validation_failed")
    with lock:
        d=state["dossiers"].get(domain)
        if not d:return error(404,"not_found")
        builds=[b for b in d.get("builds",[]) if b.get("outcome")=="ready" and datetime.fromisoformat(b["time"])<=when]
        if not builds:return error(404,"not_found")
        result={f:selected_at_true_at(domain,f,builds,true_at) for f in ALL_FIELDS}
    fields={f:{"value":x.get("value"),"true_from":x.get("true_from"),"citations":x.get("citations",[])} for f,x in result.items()}
    return json_response({"domain":domain,"true_at":true_at,"as_of":at,"fields":fields})

@app.get("/dossiers/{domain}/history")
async def dossier_history(domain:str,req:Request):
    if not auth(req):return error(401,"unauthenticated")
    try:domain=norm_domain(domain)
    except Exception:return error(422,"validation_failed")
    with lock:
        d=state["dossiers"].get(domain)
        if not d:return error(404,"not_found")
        hist=copy.deepcopy(d.get("field_history",{f:[] for f in ALL_FIELDS}))
        if not d.get("builds") and d.get("researched_at"):
            for f in ALL_FIELDS:
                x=d.get("fields",{}).get(f,{})
                if x.get("value") is not None and not hist.get(f):hist[f]=[{"type":"initial","value":x["value"],"true_from":x.get("true_from"),"learned_at":x.get("learned_at") or d.get("researched_at"),"citations":x.get("citations",[])}]
    for f in ALL_FIELDS:hist.setdefault(f,[])
    return json_response({"domain":domain,"fields":hist})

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

@app.get("/changes")
async def get_changes(req:Request,since:str="0",limit:str="50"):
    if not auth(req):return error(401,"unauthenticated")
    if not re.fullmatch(r"[0-9]+",since) or not re.fullmatch(r"[0-9]+",limit) or not 1<=int(limit)<=200:return error(422,"validation_failed")
    with lock:
        rows=[x for x in state.get("feed",[]) if x["seq"]>int(since)]; page=rows[:int(limit)]
    return json_response({"changes":page,"has_more":len(rows)>len(page)})

@app.post("/_test/export")
@app.get("/_test/export")
async def export_state():
    with lock:
        snap=copy.deepcopy(state)
        # A running build is exported as the last completed snapshot.
        for d in snap["dossiers"].values():
            if d["state"]=="building":d["state"]="ready" if d["researched_at"] else "failed"
        snap["clock"]=state["clock"]
        if isinstance(snap.get("idem"),dict):snap["idem"]=[{"uid":k[0],"key":k[1],**v} for k,v in snap["idem"].items()]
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
        imported.setdefault("feed",[]);imported.setdefault("next_seq",len(imported["feed"])+1);imported.setdefault("build_seq",0)
        from research import ranked_candidates
        if isinstance(imported.get("idem"),dict):
            imported["idem"]=[{"uid":k[0],"key":k[1],**v} for k,v in imported["idem"].items()]
        if not isinstance(imported.get("idem"),list):raise ValueError()
        if not isinstance(imported["clock"],(str,type(None))):raise ValueError()
        idem={}
        for it in imported["idem"]:
            idem[(it["uid"],it["key"]) ]={"signature":it["signature"],"response":it["response"]}
        imported["idem"]=idem
        for domain,d in imported["dossiers"].items():
            if norm_domain(domain)!=domain or d["domain"]!=domain or not isinstance(d["fields"],dict) or not set(FIELDS).issubset(d["fields"]):raise ValueError()
            d["fields"].setdefault("executives",{"value":None,"status":"unknown","true_from":None,"learned_at":None,"citations":[],"candidates":[]})
            for field in FIELDS:
                d["fields"][field].setdefault("candidates",[])
                if d["fields"][field].get("status") not in ("known","unknown","contested"):raise ValueError()
                if not d["fields"][field]["candidates"] and d.get("researched_at") and d["state"] in ("ready","failed"):
                    d["fields"][field]["candidates"]=ranked_candidates(domain,field,d.get("served_pages",[]),d.get("researched_at"))
                    select_imported(d["fields"][field])
            if "builds" not in d:
                if d.get("researched_at"):
                    pages=d.get("served_pages",[])
                    learned=d["researched_at"]
                    for field in FIELDS:
                        for c in d["fields"][field].get("candidates",[]):
                            c.setdefault("true_from",None);c.setdefault("learned_at",c.get("retrieved_at") or learned)
                    d["fields"].setdefault("executives",{"value":None,"status":"unknown","true_from":None,"learned_at":None,"citations":[],"candidates":[]})
                    for c in d["fields"].get("executives",{}).get("candidates",[]):c.setdefault("true_from",None);c.setdefault("learned_at",learned)
                d["builds"]=[{"order":1,"time":learned,"outcome":"ready","spent_units":d.get("spent_units",0),"pages":pages,"fields":copy.deepcopy(d["fields"])}]
                d["field_history"]={f:[] for f in ALL_FIELDS}
                for f in ALL_FIELDS:
                    x=d["fields"].get(f,{"value":None,"true_from":None,"learned_at":None,"citations":[]})
                    if x.get("value") is not None:d["field_history"][f]=[{"value":x["value"],"true_from":x.get("true_from"),"learned_at":x.get("learned_at") or learned,"citations":x.get("citations",[]),"type":"initial"}]
                    imported["build_seq"]=max(imported["build_seq"],1)
                else:d["builds"]=[]
            d.setdefault("field_history",{f:[] for f in ALL_FIELDS})
            for field in ALL_FIELDS:d["field_history"].setdefault(field,[])
        for uid,u in imported["users"].items():
            if not isinstance(u,dict) or u.get("id")!=uid or not isinstance(u.get("password_hash"),str):raise ValueError()
        if any(not isinstance(t,str) or not isinstance(uid,str) for t,uid in imported["tokens"].items()):raise ValueError()
    except Exception:return error(422,"validation_failed")
    with lock:
        imported["generation"]=state.get("generation",0)+1
        state=imported
        persist_state()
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
