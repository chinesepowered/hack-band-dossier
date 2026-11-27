import asyncio, json, os, re, time, threading
from urllib.parse import urlsplit
from datetime import datetime, timezone

FIELDS=("legal_name","hq_city","ceo","founded_year","headcount_range","funding_total")
RANGES=((1,10,"1-10"),(11,50,"11-50"),(51,200,"51-200"),(201,500,"201-500"),(501,1000,"501-1000"),(1001,5000,"1001-5000"),(5001,10000,"5001-10000"),(10001,10**30,"10001+"))
PHRASES={"legal_name":("legal name","registered name","registered as","registered company","legal entity","name of record"),"hq_city":("headquartered in","headquarters in","head office in","based in","registered office in","registered seat in"),"ceo":("chief executive officer","chief executive","CEO"),"founded_year":("founded","founding","established","incorporated"),"headcount_range":("employs","employees","staff","people","headcount","workforce"),"funding_total":("raised","funding","invested","investment"),"investors":("investor","investors","led by","backed by","participated")}
NEG=("in talks to","plans to","planning to","wants to","expects to","hopes to","aims to","seeking","could","would","might","reportedly","rumoured","former","formerly","will become","not")
LEGAL=("Inc.","Corp.","LLC","LLP","L.P.","Ltd","Limited","Pty Ltd","plc","PLC","GmbH","AG","KG","SE","AS","A/S","ASA","AB","Oy","Oyj","B.V.","N.V.","S.A.","S.A.S.","S.L.","S.r.l.","S.p.A.","s.r.o.","a.s.","K.K.")
def _words_match(text, phrase):
    return re.search(r"(?<![A-Za-z0-9])"+re.sub(r"\\ ",r"\\s",re.escape(phrase))+r"(?![A-Za-z0-9])",text,re.I) is not None

def _sentences(text):
    lines=text.splitlines() or [text]; out=[]
    legal_pattern=r"(?:Inc|Corp|L\.P|B\.V|N\.V|S\.A|S\.A\.S|S\.L|S\.r\.l|S\.p\.A|s\.r\.o|a\.s|K\.K)\."
    for line in lines:
        line=line.strip()
        if not line:continue
        start=0
        for m in re.finditer(r"[.!?](?:[\"”’)])*(?=\s|$)",line):
            if m.group().startswith(".") and re.search(legal_pattern+r"$",line[max(0,m.start()-12):m.start()+1],re.I): continue
            piece=line[start:m.end()].strip()
            if piece:out.append(piece)
            start=m.end()
        if line[start:].strip():out.append(line[start:].strip())
    return out

def prose(text):
    # Header exists only when the first line is a Name: value header.
    lines=text.splitlines()
    if not lines:return ""
    if not re.fullmatch(r"[A-Z][A-Za-z-]*:.*",lines[0]):return text
    i=0
    while i<len(lines) and re.fullmatch(r"[A-Z][A-Za-z-]*:.*",lines[i]):i+=1
    if i<len(lines) and not lines[i].strip():i+=1
    return "\n".join(lines[i:])

def _company_name(domain):return domain.split(".")[0].replace("-"," ")
def _amounts(s):
    num=r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
    forms=re.finditer(r"(?<![A-Za-z0-9])(?:US\$|USD\s*|\$)\s*"+num+r"(?:\s*(?:mn|bn|k|m)|\s+(?:thousand|million|billion))?(?![A-Za-z0-9])|(?<![A-Za-z0-9])"+num+r"(?:\s+(?:thousand|million|billion))?\s+(?:US\s+)?dollars(?![A-Za-z0-9])",s,re.I)
    vals=[]
    for m in forms:
        x=m.group(); n=re.search(num,x).group().replace(",",""); val=float(n)
        scale=re.search(r"(mn|bn|k|m|thousand|million|billion)\s*(?:dollars)?$",x,re.I)
        if scale: val*= {"k":1000,"thousand":1000,"m":1e6,"mn":1e6,"million":1e6,"bn":1e9,"billion":1e9}[scale.group(1).lower()]
        if val.is_integer(): vals.append(int(val))
    return vals

def values_for(field,s,domain):
    company=_company_name(domain)
    if not (_words_match(s,domain) or _words_match(s,company)):return []
    if not any(_words_match(s,p) for p in PHRASES[field]) or (field!="investors" and any(_words_match(s,p) for p in NEG)):return []
    if field=="investors":
        if not any(_words_match(s,p) for p in PHRASES[field]):return []
        names=[];x=s
        x=re.sub(re.escape(domain)," ",x,flags=re.I)
        x=re.sub(re.escape(company)," ",x,count=1,flags=re.I)
        for phrase in PHRASES[field]:
            if phrase not in ("led by","backed by"):x=re.sub(re.escape(phrase)," ",x,flags=re.I)
        pattern=r"(?<![A-Za-z0-9])(?:[A-Z][a-z]+(?:[-'][A-Z][a-z]+)?)(?:\s+(?:[A-Z][a-z]+(?:[-'][A-Z][a-z]+)?))*(?![A-Za-z0-9])"
        allowed={"Ventures","Capital","Partners","Fund","Investments","Holdings","Equity"}
        has_amount=bool(_amounts(s))
        for m in re.finditer(pattern,x):
            words=m.group().split()
            if len(words)>=2 and words[-1] in allowed:names.append(m.group())
        if has_amount:
            for p in ("led by","backed by"):
                for m in re.finditer(re.escape(p)+r"\s+("+pattern+r")",s,re.I):
                    candidate=m.group(1).strip()
                    if len(candidate.split())>=2:names.append(candidate)
        return list(dict.fromkeys(names))
    if field=="founded_year":
        amt=re.compile(r"(?<![A-Za-z0-9])(?:US\$|USD\s*|\$)\s*\d[\d,.]*(?:\s*(?:mn|bn|k|m)|\s+(?:thousand|million|billion))?(?![A-Za-z0-9])",re.I)
        years=[int(m.group()) for m in re.finditer(r"(?<![A-Za-z0-9])(?:18|19|20)\d{2}(?![A-Za-z0-9])",s) if not any(x.start()<=m.start()<x.end() for x in amt.finditer(s))]
        return years
    if field=="headcount_range":
        out=[]
        for phrase in PHRASES[field]:
            for p in re.finditer(re.escape(phrase),s,re.I):
                if phrase=="headcount":
                    nmatch=re.search(r"\bof\s+(\d[\d,]*)",s[p.end():],re.I)
                else:nmatch=None
                if nmatch:
                    n=int(nmatch.group(1).replace(",",""));ranges=RANGES+((10001,10**30,"10001+"),)
                    for lo,hi,label in ranges:
                        if lo<=n<=hi:out.append(label);break
                m=re.search(r"(?<![A-Za-z0-9,.])(?:\d{1,3}(?:,\d{3})+|\d+)(?![A-Za-z0-9,.])",s[p.end():])
                if not m:continue
                n=int(m.group().replace(",",""));ranges=RANGES+((10001,10**30,"10001+"),)
                for lo,hi,label in ranges:
                    if lo<=n<=hi:out.append(label);break
        return out
    if field=="investors":
        if not any(_words_match(s,p) for p in PHRASES[field]):return []
        names=[];rest=s
        rest=re.sub(re.escape(domain)," ",rest,flags=re.I);rest=re.sub(re.escape(company)," ",rest,count=1,flags=re.I)
        for p in PHRASES[field]:
            if p not in ("led by","backed by"):rest=re.sub(re.escape(p)," ",rest,flags=re.I)
        patt=r"(?<![A-Za-z0-9])(?:[A-Z][a-z]+(?:[-'][A-Z][a-z]+)?)(?:\s+[A-Z][a-z]+(?:[-'][A-Z][a-z]+)?)*(?![A-Za-z0-9])"
        allowed={"Ventures","Capital","Partners","Fund","Investments","Holdings","Equity"}
        for m in re.finditer(patt,rest):
            words=m.group().split()
            if len(words)>=2 and words[-1] in allowed:names.append(m.group())
        if _amounts(s):
            for phrase in ("led by","backed by"):
                for m in re.finditer(re.escape(phrase)+r"\s+("+patt+r")",s,re.I):
                    if len(m.group(1).split())>=2:names.append(m.group(1))
        return list(dict.fromkeys(names))
    if field=="funding_total":return _amounts(s)
    if field=="hq_city":
        out=[]
        for p in PHRASES[field]:
            for phrase in re.finditer(re.escape(p),s,re.I):
                m=re.match(r"\s+((?:[A-Z][a-z]+(?:[-'][A-Z][a-z]+)?)(?:[ -](?:[A-Z][a-z]+(?:[-'][A-Z][a-z]+)?))*)",s[phrase.end():])
                if m:out.append(m.group(1))
        return out
    if field=="ceo":
        # Remove company-name and CEO phrases, then identify two/three capitalized tokens.
        x=re.sub(re.escape(company)," ",s,flags=re.I)
        for p in PHRASES[field]:x=re.sub(re.escape(p)," ",x,flags=re.I)
        return [m.group() for m in re.finditer(r"(?<![A-Za-z0-9])(?:[A-Z][a-z]+(?:[-'][A-Z][a-z]+)?\s+){1,2}[A-Z][a-z]+(?:[-'][A-Z][a-z]+)?(?![A-Za-z0-9])",x)]
    if not any(_words_match(s,p) for p in PHRASES["legal_name"]):return []
    # Legal name text begins with the company identifier; extract its legal-form value.
    out=[]
    # Values start at a company identifier and are bounded by the legal-name
    # statement phrase. Prefer the longest matching legal entity within this span.
    for m in re.finditer(re.escape(company),s,re.I):
        tail=s[m.end():]
        words=re.match(r"(?:\s+(?:[A-Z][a-z]+|[A-Z]{2,}))*",tail)
        for suffix in sorted(LEGAL,key=len,reverse=True):
            sm=re.match(r"\s+"+re.escape(suffix)+r"(?![A-Za-z0-9])",tail,re.I)
            if sm:
                words=re.match(r"(?:\s+(?:[A-Z][a-z]+|[A-Z]{2,}))*",tail[:sm.start()])
                break
        if words.end()>0 and re.search(r"[A-Z]$",words.group()):
            # A legal suffix may be adjacent to the identifier's following space;
            # longest company-word matching can only consume it if it is itself a word.
            pass
        base=s[m.start():m.end()+words.end()]
        remaining=tail[words.end():]
        suffix_match=None
        for suffix in sorted(LEGAL,key=len,reverse=True):
            pattern=r"(?:,\s|\s)"+re.escape(suffix)+r"(?![A-Za-z0-9])"
            sm=re.match(pattern,remaining,re.I)
            if sm:suffix_match=sm;break
        if suffix_match:
            candidate=(base+suffix_match.group()).strip()
            if candidate not in out:out.append(candidate)
        elif not any(v.startswith(base) for v in out):out.append(base.strip())
    return out

def supported(domain, field, text):
    company=_company_name(domain)
    result=[]
    for sentence in _sentences(prose(text)):
        normalized=" ".join(sentence.split())
        vals=values_for(field,normalized,domain)
        if field=="investors" and vals:
            result.extend((v,normalized) for v in vals)
            continue
        if vals and len(set(map(str,vals)))==1:
            result.append((str(vals[0]),normalized))
        elif field in ("headcount_range","funding_total") and vals:
            ph=[m for p in PHRASES[field] for m in re.finditer(re.escape(p),normalized,re.I)]
            after=[]
            for phrase in ph:
                num_pattern=r"(?<![A-Za-z0-9,.])(?:\$\s*)?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:\s*(?:k|m|mn|bn)|\s+(?:thousand|million|billion)\s+dollars?)?(?![A-Za-z0-9,.])"
                for match in re.finditer(num_pattern,normalized[phrase.end():],re.I):
                    raw=match.group()
                    if field=="headcount_range":
                        n=int(raw.replace(",","")); value=next((label for lo,hi,label in RANGES if lo<=n<=hi),None)
                    else:
                        span_start=phrase.end()+match.start();span_end=phrase.end()+match.end()
                        suffix=normalized[span_end:]
                        amt=re.match(r"\s*(?:(?:k|m|mn|bn)|(?:thousand|million|billion)\s+dollars?|dollars|US dollars)?",suffix,re.I)
                        raw_amount=normalized[span_start:span_end]+(amt.group() if amt else "")
                        matches=_amounts(raw_amount)
                        value=matches[0] if matches else None
                    if value is not None and value in vals:after.append((phrase.end()+match.start(),value))
            if after:result.append((str(sorted(after,key=lambda z:z[0])[0][1]),normalized))
        elif field=="legal_name" and vals:
            phrase_hits=[m for p in PHRASES[field] for m in re.finditer(re.escape(p),normalized,re.I)]
            post=[]
            for val in vals:
                for hit in phrase_hits:
                    target=val
                    if val.lower()==company.lower():
                        suffix=re.search(r"(?:,\s|\s)(?:"+"|".join(re.escape(x) for x in LEGAL)+r")$",normalized[:normalized.lower().find(val.lower(),hit.end())+len(val)],re.I)
                        if not suffix:continue
                    idx=normalized.lower().find(target.lower(),hit.end())
                    if idx<0 or idx-hit.end()>=80 or (idx and normalized[idx-1].isalnum()):continue
                    end=idx+len(val); after=normalized[end:end+1]
                    # A legal suffix may end in a period; do not mistake the company's
                    # short identifier elsewhere in the sentence for the asserted name.
                    if after and after not in " ,.!?":continue
                    post.append(val);break
            if post:
                longest=max(post,key=len)
                result.append((longest,normalized))
        elif field=="founded_year" and vals:
            chosen=[]
            for hit in [m for p in PHRASES[field] for m in re.finditer(re.escape(p),normalized,re.I)]:
                after=normalized[hit.end():]
                match=re.search(r"(?<![A-Za-z0-9])(?:18|19|20)\d{2}(?![A-Za-z0-9])",after)
                if match:
                    y=int(match.group())
                    if y in vals:chosen.append(str(y))
            if chosen:result.append((chosen[0],normalized))
    return result

def _field_empty():return {f:{"value":None,"status":"unknown","citations":[]} for f in FIELDS}

def _empty_stage4_fields():
    fields=_field_empty()
    for f in FIELDS:fields[f].update({"true_from":None,"learned_at":None,"candidates":[],"origins":[],"corroborated":False,"corroborated_since":None})
    fields["executives"]={"value":None,"status":"unknown","true_from":None,"learned_at":None,"citations":[],"candidates":[],"origins":[],"corroborated":False,"corroborated_since":None}
    fields["investors"]={"value":None,"status":"unknown","true_from":None,"learned_at":None,"citations":[],"candidates":[],"origins":[],"corroborated":False,"corroborated_since":None}
    return fields

AUTHORITY={"own":0,"filing":0,"news":1,"aggregator":2}
PROVIDER_ORDER={"nimble":0,"tavily":1,"kernel":2,"browserbase":3}

def page_metadata(page,domain):
    text=page.get("text","");headers={}
    lines=text.splitlines();i=0
    if lines and re.fullmatch(r"[A-Z][A-Za-z-]*:.*",lines[0]):
        while i<len(lines) and re.fullmatch(r"[A-Z][A-Za-z-]*:.*",lines[i]):
            k,v=lines[i].split(":",1);headers[k]=v.strip();i+=1
        if i<len(lines) and not lines[i].strip():i+=1
    url_host=urlsplit(page.get("url","" )).hostname or ""
    try:url_host=norm_host(url_host)
    except Exception:pass
    page_host=norm_host(url_host)
    registrant=headers.get("Registrant")
    try:registrant=norm_host(registrant) if registrant else page_host
    except Exception:registrant=page_host
    canonical=headers.get("Canonical")
    first_published=headers.get("First-Published-By")
    try:first_published=norm_host(first_published) if first_published else None
    except Exception:first_published=None
    try:canonical_host=norm_host(urlsplit(canonical).hostname or "") if canonical else None
    except Exception:canonical_host=None
    kind=headers.get("Kind")
    if kind not in AUTHORITY:kind="own" if url_host==domain else "aggregator"
    lookalike=(kind=="own" and registrant!=page_host)
    if kind=="own" and registrant!=domain:kind="aggregator"
    published=None
    if headers.get("Published"):
        try:
            d=datetime.fromisoformat(headers["Published"].replace("Z","+00:00"))
            if d.tzinfo is not None:published=d.isoformat()
        except Exception:pass
    effective=headers.get("Effective")
    true_from=None
    if effective and re.fullmatch(r"\d{4}-\d{2}-\d{2}",effective):
        try:true_from=datetime.strptime(effective,"%Y-%m-%d").date().isoformat()
        except Exception:true_from=None
    if true_from is None and published:true_from=datetime.fromisoformat(published).astimezone(timezone.utc).date().isoformat()
    origin=first_published or (domain if lookalike else registrant)
    return {"kind":kind,"published_at":published,"true_from":true_from,"text":"\n".join(lines[i:]) if headers else text,"registrant":registrant,"canonical":canonical,"canonical_host":canonical_host,"first_published_by":first_published,"lookalike":lookalike,"origin":origin}

def norm_host(host):
    x=host.strip().lower().removesuffix(".")
    return x[4:] if x.startswith("www.") else x

def ranked_candidates(domain,field,pages,retrieved_at):
    candidates=[]
    for page in pages:
        meta=page_metadata(page,domain)
        support_values=supported(domain,field,meta["text"])
        if field=="investors":
            support_values=supported(domain,field,meta["text"])
        for value,excerpt in support_values:
            candidates.append({"value":int(value) if field in ("founded_year","funding_total") else value.strip(),"url":page["url"],"excerpt":excerpt,"provider":page.get("provider","nimble"),"kind":page.get("kind") or meta["kind"],"published_at":page.get("published_at") or meta["published_at"],"true_from":page.get("true_from") if page.get("true_from") is not None else meta["true_from"],"origin":page.get("origin") or meta["origin"],"learned_at":page.get("learned_at") or retrieved_at,"retrieved_at":retrieved_at,"selected":False})
    def valkey(v):return (0,v) if isinstance(v,int) else (1,str(v).strip())
    from datetime import timezone
    def recency(c):
        if not c.get("published_at"):return (1,0)
        t=datetime.fromisoformat(c["published_at"]);return (0,t.astimezone(timezone.utc).toordinal()*86400000000+t.hour*3600000000+t.minute*60000000+t.second*1000000+t.microsecond)
    candidates.sort(key=lambda c:(AUTHORITY.get(c.get("kind") or "aggregator",2),-recency(c)[1] if recency(c)[0]==0 else float("inf"),c["url"],PROVIDER_ORDER.get(c["provider"],99),valkey(c["value"])))
    if candidates:candidates[0]["selected"]=True
    return candidates

async def build_dossier(domain,retrieved_at=None,budget_cap=None):
    """Research only through WebRouter; best-effort and strictly bounded to 80 units."""
    try:
        from web_router import WebRouter
    except Exception:return _field_empty(),0,False
    start=time.monotonic(); spend=0; successful=0; evidence=[]; claims=[]
    budget_lock=threading.Lock()
    try:
        router=WebRouter("nimble")
    except Exception:
        try:router=WebRouter("auto")
        except Exception:return _empty_stage4_fields(),0,False,[]
    def call_sync(fn,*args,**kwargs):
        cost=kwargs.pop("_cost",0)
        nonlocal spend,successful
        shared_lock=budget_lock if budget_cap is None else budget_cap.get("lock",budget_lock)
        with shared_lock:
            if spend+cost>80 or budget_cap is not None and budget_cap["used"]+cost>budget_cap["limit"]:return None
            spend+=cost
            if budget_cap is not None:budget_cap["used"]+=cost
        try:
            r=fn(*args,**kwargs)
            if _provider_error(r):
                with budget_lock:
                    spend-=cost
                    if budget_cap is not None:budget_cap["used"]-=cost
                return None
            with budget_lock: successful+=1
            return r
        except Exception as e:
            if "429" in str(e) or "rate limit" in str(e).lower():
                time.sleep(1.05)
                try:
                    r=fn(*args,**kwargs)
                    if not _provider_error(r):
                        with budget_lock:successful+=1
                        return r
                except Exception:pass
                with budget_lock:
                    spend-=cost
                    if budget_cap is not None:budget_cap["used"]-=cost
            elif not (isinstance(e,(TimeoutError,ConnectionError)) or "connect" in str(e).lower() or "timeout" in str(e).lower()):
                with budget_lock:
                    spend-=cost
                    if budget_cap is not None:budget_cap["used"]-=cost
            return None
    async def call(fn,*args,**kwargs):
        cost=kwargs.pop("_cost",0)
        try:
            result=await asyncio.wait_for(asyncio.get_running_loop().run_in_executor(None,lambda:call_sync(fn,*args,**kwargs,_cost=cost)),timeout=max(30,300-(time.monotonic()-start)))
        except asyncio.TimeoutError:
            return None
        if result is None:
            # Failed/refused calls do not cost; timeouts/connection failures are charged.
            # WebRouter wraps transport failures, but provider refusal returns structured errors.
            pass
        return result
    # Establish the required one successful exact-domain search, with full pages preferred.
    search=getattr(router,"search",None)
    research=getattr(router,"research",None)
    extract=getattr(router,"extract",None)
    res=None
    if search:
        for _ in range(4):
            res=await call(search,query=domain,provider="nimble",search_depth="lite",max_results=10,_cost=1)
            if res is not None:break
            await asyncio.sleep(1.05)
        if res is None:
            for provider in ("tavily",):
                res=await call(search,query=domain,provider=provider,search_depth="fast",max_results=10,_cost=16)
                if res is not None:evidence.extend(_pages(res,provider));break
        if res is not None:evidence.extend(_pages(res,"nimble"))
        nimble_pages=_pages(res,"nimble") if res is not None else []
        if not nimble_pages and search and spend+16<=80:
            # Nimble answered the mandatory exact-domain query but offered no
            # results. Tavily may supplement evidence; absence remains optional.
            tavily=await call(search,query=domain,provider="tavily",search_depth="fast",max_results=10,_cost=16)
            if tavily is not None:evidence.extend(_pages(tavily,"tavily"))
    if extract and evidence:
        present={p.get("url") for p in evidence};canonicals=[]
        for p in evidence:
            canonical=page_metadata(p,domain).get("canonical")
            if canonical and canonical!=p.get("url") and canonical not in present:canonicals.append(canonical)
        for url in list(dict.fromkeys(canonicals))[:max(0,80-spend)]:
            original=await call(extract,urls=[url],provider="nimble",_cost=1)
            if original is not None:evidence.extend(_pages(original,"nimble"));present.add(url)
    # Make at most one six-field research run when the initial exact-domain
    # search yields no supported field at all. Its citation pages are gathered.
    have_supported={f for f in FIELDS if any(supported(domain,f,p.get("text","")) for p in evidence)}
    if research and not have_supported and spend+25<=80:
        fields_schema={"legal_name":{"type":"string"},"hq_city":{"type":"string"},"ceo":{"type":"string"},"founded_year":{"type":"integer"},"headcount_range":{"type":"string"},"funding_total":{"type":"integer"}}
        query=f"Research {domain}. Identify legal_name, hq_city, ceo, founded_year, headcount_range and funding_total. Provide cited claims for supported values."
        res=await call(research,query=query,provider="nimble",output_schema={"type":"object","properties":fields_schema},timeout=300,_cost=25)
        if res is not None:
            claims.extend(_claims(res))
            evidence.extend(_pages(res,"nimble"))
            try: citations=res.model_dump().get("citations",[])
            except Exception: citations=[]
            cite_urls=list(dict.fromkeys(c.get("url") for c in citations if isinstance(c,dict) and c.get("url")))
            cite_urls=cite_urls[:max(0,80-spend)]
            if extract and cite_urls:
                extracted=await call(extract,urls=cite_urls,provider="nimble",_cost=len(cite_urls))
                if extracted is not None:evidence.extend(_pages(extracted,"nimble"))
    # A second company-naming search discovers pages omitted by the exact-domain
    # top-ten ranking; never suppress it based on incidental text in earlier pages.
    if search and spend+5<=80:
        extra=await call(search,query=f"{_company_name(domain)} company legal name headquarters CEO staff funding",provider="nimble",search_depth="fast",max_results=10,_cost=5)
        if extra is not None:evidence.extend(_pages(extra,"nimble"))
    # Resolve returned URLs to full text; browser rendering returns the required
    # user-visible page text before any controls are activated.
    urls=list(dict.fromkeys(p["url"] for p in evidence if p.get("url")))
    if extract and urls:
        remaining=max(0,80-spend)
        urls=list(dict.fromkeys(urls))[:min(remaining//3,10)]
        if urls:
            res=await call(extract,urls=urls,provider="nimble",provider_options={"render":True},_cost=3*len(urls))
            if res is not None:evidence.extend(_pages(res,"nimble"))
    # Re-extract only missing canonical originals, preserving a strict hop budget.
    if extract:
        pages_by={p.get("url"):p for p in evidence};pending=[]
        for page in list(evidence):
            meta=page_metadata(page,domain);canonical=meta.get("canonical")
            if canonical and canonical!=page.get("url") and canonical not in pages_by:pending.append(canonical)
        for url in list(dict.fromkeys(pending))[:max(0,80-spend)]:
            extra=await call(extract,urls=[url],provider="nimble",_cost=1)
            if extra is not None:
                newly=_pages(extra,"nimble");evidence.extend(newly);pages_by.update({p.get("url"):p for p in newly})
    # Gather source pages for all distinct claims, even when the claims will later
    # fail the independent support parser.
    claim_urls=list(dict.fromkeys(rc.get("url") for c in claims for rc in c.get("citations",[]) if rc.get("url")))
    existing={p.get("url") for p in evidence}
    claim_urls=[u for u in claim_urls if u not in existing][:max(0,80-spend)]
    if extract and claim_urls:
        extracted=await call(extract,urls=claim_urls,provider="nimble",_cost=len(claim_urls),provider_options={"render":True})
        if extracted is not None:evidence.extend(_pages(extracted,"nimble"))
    fields=_empty_stage4_fields()
    retrieved_at=retrieved_at or datetime.now(timezone.utc).isoformat()
    for f in FIELDS:
        candidates=ranked_candidates(domain,f,evidence,retrieved_at)
        # Read every page cited by research even if the claim itself is unsupported;
        # only the page's own prose can yield a candidate.
        # Research claims are metadata pointers only; the cited pages have been
        # gathered into `evidence` and candidates come exclusively from page prose.
        if candidates:
            chosen=candidates[0]["value"]
            cites=[]
            for c in candidates:
                if c["value"]==chosen:cites.append({"url":c["url"],"excerpt":c["excerpt"],"provider":c["provider"]})
            distinct={json.dumps(c["value"],ensure_ascii=False) for c in candidates}
            fields[f]={"value":chosen,"status":"contested" if len(distinct)>1 else "known","citations":cites,"candidates":candidates}
        else:fields[f]["candidates"]=[]
    from app import _executive_candidates, _select_field, ALL_FIELDS
    exec_candidates=_executive_candidates(domain,evidence,retrieved_at)
    fields["executives"]=_select_field(exec_candidates,"executives")
    try:
        logs=router.log_spend()
        if isinstance(logs,(int,float)):spend=max(spend,int(round(logs*1000)))
    except Exception:pass
    for f in FIELDS:
        fields[f]["candidates"]=fields[f].get("candidates",[])
    fields["investors"]=_select_field(ranked_candidates(domain,"investors",evidence,retrieved_at),"investors")
    return fields,spend,successful>0,evidence

def _provider_error(obj):
    if hasattr(obj,"model_dump"):obj=obj.model_dump()
    elif hasattr(obj,"dict"):obj=obj.dict()
    if isinstance(obj,dict):
        status=obj.get("status_code") or obj.get("status")
        if isinstance(status,int) and status>=400:return True
        if obj.get("error") or obj.get("is_error"):return True
        return any(_provider_error(v) for v in obj.values() if isinstance(v,(dict,list)))
    if isinstance(obj,list):return any(_provider_error(v) for v in obj)
    return False

def _pages(obj,provider):
    pages=[]
    def add(item):
        if isinstance(item,dict):
            url=item.get("url") or item.get("link"); text=item.get("text") or item.get("raw_content") or item.get("content") or item.get("snippet") or item.get("description")
            if item.get("content")=="" and isinstance(item.get("description"),str):text=item["description"]
            if isinstance(item.get("content"),list):text="\n".join(str(x.get("text","")) for x in item["content"] if isinstance(x,dict))
            if not text and isinstance(item.get("snippet"),str):text=item["snippet"]
            if url and isinstance(text,str):
                p={"url":url,"text":text,"provider":provider}
                meta=page_metadata(p,urlsplit(url).hostname or "")
                p.update({"kind":meta["kind"],"published_at":meta["published_at"],"true_from":meta["true_from"],"text":meta["text"]})
                pages.append(p)
            for key in ("results","data","pages","items","citations","sources"): 
                if isinstance(item.get(key),list):
                    for x in item[key]:add(x)
            for key in ("structured","answer","content"):
                if isinstance(item.get(key),dict):add(item[key])
        elif isinstance(item,list):
            for x in item:add(x)
    if hasattr(obj,"model_dump"):obj=obj.model_dump()
    elif hasattr(obj,"dict"):obj=obj.dict()
    add(obj);return pages

def _claims(obj):
    if hasattr(obj,"model_dump"):obj=obj.model_dump()
    elif hasattr(obj,"dict"):obj=obj.dict()
    out=[]
    def rec(x):
        if isinstance(x,dict):
            if isinstance(x.get("citations"),list):
                for citation in x["citations"]:
                    if isinstance(citation,dict):
                        excerpt=citation.get("snippet")
                        if not excerpt and isinstance(citation.get("extra"),dict):
                            ex=citation["extra"].get("excerpts")
                            if isinstance(ex,list) and ex:excerpt=ex[0]
                        citation["excerpt"]=excerpt
            if isinstance(x.get("answer"),dict):
                for f in FIELDS:
                    if x["answer"].get(f) is not None:
                        cites=[c for c in x.get("citations",[]) if c.get("field") in (f,"$."+f)]
                        out.append({"field":f,"value":x["answer"][f],"citations":cites})
            for f in FIELDS:
                if f in x and x[f] is not None:out.append({"field":f,"value":x[f],"citations":x.get("citations",[])})
            for v in x.values():rec(v)
        elif isinstance(x,list):
            for v in x:rec(v)
    rec(obj);return out
