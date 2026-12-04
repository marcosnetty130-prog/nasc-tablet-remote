"""Metadata-only discovery; verified playback is a separate receipt."""
import argparse, hashlib, json, re, math, concurrent.futures as F, urllib.parse as U, urllib.request as R
from pathlib import Path
BAD=re.compile(r"\b(trailer|teaser|gameplay|podcast|clipe|videoclipe|show|vlog|karaoke|ao vivo|live stream|compila[cç][aã]o)\b",re.I)
IDENT=re.compile(r"[A-Za-z0-9_.-]{1,180}")
PT={"pt","por","pt-br","portuguese","português","portugues"}
def atom(path,obj):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix(".incoming")
    temp.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding="utf-8")
    temp.replace(path)
def fetch(url):
    with R.urlopen(R.Request(url,headers={"User-Agent":"NASC catalog/1"}),timeout=12) as r:
        return r.read(8000000)
def get_json(url):return json.loads(fetch(url))
def strings(value):
    return value if isinstance(value,list) else [value] if value is not None else []
def _duration(value):
    try:
        s=str(value).strip()
        if ":" in s:
            n=0
            for x in s.split(":"):n=n*60+float(x)
            return n
        return float(s)
    except (ValueError,TypeError):return 0
def duration(value):
    n=_duration(value)
    return n if math.isfinite(n) and 0<n<86400 else 0
def stable_id(prefix,s):return prefix+"_"+hashlib.sha256(s.encode()).hexdigest()[:20]
def permitted(url,suffixes):
    try:
        p=U.urlsplit(url);host=p.hostname or ""
        return p.scheme=="https" and p.port in (None,443) and not(p.username or p.password or p.fragment or p.query) and any(host==s or host.endswith("."+s) for s in suffixes)
    except ValueError:return False
def publisher_domains(cfg,source_id="iptv_org_br"):
    sources=cfg.get("sources",[])
    if sources:
        src=next((s for s in sources if s["id"]==source_id and s.get("enabled")),None)
        if not src or src.get("policy")!="publisher_review":return []
        return src.get("allowed_domains",[])
    return cfg["tv"]["publisher_suffixes"] if source_id=="iptv_org_br" else []
def m3u(body):
    meta=None
    for line in body.decode("utf-8-sig").splitlines():
        if line.startswith("#EXTINF:"):
            a=dict(re.findall(r'([\w-]+)="([^"]*)"',line))
            meta=dict(tvg_id=a.get("tvg-id","").split("@")[0].lower(),title=re.split(r',(?=(?:[^"]*"[^"]*")*[^"]*$)',line,maxsplit=1)[-1],logo=a.get("tvg-logo",""),category=a.get("group-title","TV"))
        elif meta and line.startswith(("https://","http://")):
            yield dict(meta,url=line.strip());meta=None
def tv_index(cfg):
    tv=cfg["tv"];br=list(m3u(fetch(tv["roots"][0])));pt={r["tvg_id"] for r in m3u(fetch(tv["roots"][1]))}
    found={}
    # Generated country playlist can omit alternate origins for the same channel.
    # Join the upstream stream directory against the BR/PT metadata by stable ID.
    meta={x["tvg_id"]:x for x in br if x["logo"]}
    for root in tv.get("alternate_roots",[]):
        try:
            for x in m3u(fetch(root)):
                if x["tvg_id"] in meta:
                    br.append(dict(meta[x["tvg_id"]],url=x["url"]))
        except Exception as e:print("TV_ALT_ERROR",type(e).__name__,flush=True)
    for x in br:
        i=x["tvg_id"]
        if not i.endswith(".br") or i not in pt or not x["logo"]:continue
        # A directory listing alone does not authorize retransmission.
        if not permitted(x["url"],publisher_domains(cfg)):continue
        row=found.setdefault(i,dict(id=stable_id("tv",i),kind="tv",source_id="iptv_org_br",country="BR",language="pt-BR",language_evidence="BR/PT directory",title=re.sub(r"\s*\(\d+p\).*","",x["title"]),logo=x["logo"],category=x["category"],resolver="tv",urls=[],state="metadata_only",authorization="official_publisher_candidate"))
        if x["url"] not in row["urls"]:row["urls"].append(x["url"])
    rows=sorted(found.values(),key=lambda x:(not any(p.casefold() in x["title"].casefold() for p in tv["priority"]),x["title"]))
    return [dict(r,source_type="iptv",source_ref=r["urls"][0]) for r in rows[:cfg["limits"]["tv"]]],len(br),len(pt)
def licensed(meta,cfg):
    return any(str(v).replace("http://","https://",1).startswith(tuple(cfg["cine"]["license_prefixes"])) for v in strings(meta.get("licenseurl")))
def archive_meta(i):
    if not IDENT.fullmatch(i):raise ValueError("invalid archive id")
    return get_json("https://archive.org/metadata/"+U.quote(i,safe=""))
def media_files(doc):
    out=[]
    for f in doc.get("files",[]):
        name=f.get("name","")
        if not isinstance(name,str) or not name or name.startswith("/") or ".." in name.split("/"):continue
        if Path(name).suffix.lower() not in (".mp4",".mkv",".ogv",".avi"):continue
        out.append(f)
    return sorted(out,key=lambda f:(Path(f["name"]).suffix.lower()!=".mp4",not any(s in str(f.get("format","")).lower() for s in ("h.264","h264","mpeg4")),int(f.get("height") or 9999) if str(f.get("height","")).isdigit() else 9999))
def archive_row(i,doc,cfg):
    m=doc.get("metadata",{});t=m.get("title","")
    if not isinstance(t,str) or not t.strip() or BAD.search(t) or m.get("mediatype")!="movies" or not licensed(m,cfg):return None
    explicit=any(str(v).casefold().strip() in PT for v in strings(m.get("language")))
    evidence=" ".join([t]+[str(v) for k in ("subject","collection","description") for v in strings(m.get(k))])
    if not explicit and not re.search(r"(?i)\b(?:dublado em portugu[eê]s|dublagem brasileira|[aá]udio (?:em )?portugu[eê]s|pt-br|cinema brasileiro)\b",evidence):return None
    # An individual episode needs explicit episode identity; no entire-season bundles.
    series=m.get("series");season=m.get("season");episode=m.get("episode")
    if not series and not season and not episode:
        ep=re.search(r"(?i)\bS(\d{1,2})\s*E(\d{1,3})\b|\b(\d{1,2})x(\d{1,3})\b|\btemporada\s*(\d{1,2})\s*[-: ]*epis[oó]dio\s*(\d{1,3})\b",t)
        if ep:
            series=t[:ep.start()].strip(" -._")
            season=ep.group(1) or ep.group(3) or ep.group(5)
            episode=ep.group(2) or ep.group(4) or ep.group(6)
    if series or season or episode:
        try:season=int(season);episode=int(episode)
        except (TypeError,ValueError):return None
        if not series or season<0 or episode<1:return None
        category="Séries";work="episode";minimum=900
    else:
        if re.search(r"\b(epis[oó]dio|temporada|season|episode|seriado|s[0-9]+e[0-9]+)\b",t,re.I):return None
        category="Filmes";work="film";minimum=3000
    files=media_files(doc)
    eligible=[f for f in files if duration(f.get("length") or f.get("duration") or m.get("runtime"))>=minimum]
    if not eligible:return None
    row=dict(id=stable_id("ia",i),kind="cine",title=t.strip(),poster="https://archive.org/services/img/"+U.quote(i,safe=""),category=category,work_type=work,duration=duration(eligible[0].get("length") or eligible[0].get("duration") or m.get("runtime")),language="pt-BR",language_evidence="archive language field" if explicit else "archive Portuguese textual evidence",archive_identifier=i,source_type="archive",source_ref=i,resolver="archive",state="metadata_only",authorization="item_license_declared",licenseurl=m.get("licenseurl"))
    if work=="episode":row.update(series=series,season=season,episode=episode)
    return row
def cine_index(cfg):
    c=cfg["cine"];ids={};rows=[];errors=0
    # Collect pages fairly across queries, then resolve metadata in small batches.
    for page in range(1,min(3,int(c.get("search_pages",1)))+1):
        for q in c["queries"]:
            try:
                url=c["search_endpoint"]+"?"+U.urlencode({"q":q,"fl[]":["identifier"],"rows":min(500,int(c.get("search_rows",300))),"page":page,"output":"json"},doseq=True)
                for x in get_json(url)["response"]["docs"]:
                    i=x.get("identifier","")
                    if IDENT.fullmatch(i):ids.setdefault(i,None)
            except Exception:errors+=1
    seen=set()
    def inspect(i):
        try:return archive_row(i,archive_meta(i),cfg),False
        except Exception:return None,True
    pending=list(ids)[:c["max_metadata"]]
    with F.ThreadPoolExecutor(max_workers=4) as pool:
        for offset in range(0,len(pending),16):
            for row,failed in pool.map(inspect,pending[offset:offset+16]):
                errors+=failed
                if row:
                    identity=(re.sub(r"\W+","",row["title"].casefold()),row.get("series"),row.get("season"),row.get("episode"))
                    if identity not in seen:rows.append(row);seen.add(identity)
                if len(rows)>=cfg["limits"]["cine"]:break
            if len(rows)>=cfg["limits"]["cine"]:break
    return rows,len(ids),errors
def resolve(row,cfg):
    if row.get("resolver")=="tv":
        return [u for u in row.get("urls",[]) if permitted(u,publisher_domains(cfg,row.get("source_id","iptv_org_br")))]
    if row.get("resolver")=="archive":
        i=row["archive_identifier"];doc=archive_meta(i)
        valid=archive_row(i,doc,cfg)
        if not valid or valid["work_type"]!=row["work_type"]:return []
        minimum=900 if valid["work_type"]=="episode" else 3000
        return ["https://archive.org/download/"+U.quote(i,safe="")+"/"+U.quote(f["name"],safe="/") for f in media_files(doc) if duration(f.get("length") or f.get("duration") or doc["metadata"].get("runtime"))>=minimum][:3]
    return []
def main():
    p=argparse.ArgumentParser();p.add_argument("--config",type=Path,required=True);p.add_argument("--output",type=Path,required=True);p.add_argument("--tv-only",action="store_true");a=p.parse_args()
    cfg=json.loads(a.config.read_text());tv,br,pt=tv_index(cfg)
    print("LAZY_TV",len(tv),"BR",br,"PT",pt,flush=True)
    old=json.loads(a.output.read_text()) if a.output.exists() else {"items":[]}
    cine=[x for x in old["items"] if x["kind"]=="cine"]
    if not a.tv_only:
        new,found,errors=cine_index(cfg);print("LAZY_CINE",len(new),"DISCOVERED",found,"ERRORS",errors,flush=True)
        if new:cine=new
    if not tv:tv=[x for x in old["items"] if x["kind"]=="tv"]
    atom(a.output,{"schema":1,"state":"metadata_only","items":tv+cine})
if __name__=="__main__":main()
