"""Translate public media sources to candidates, never overwrite published indexes."""
import argparse, concurrent.futures, hashlib, json, re, urllib.parse, urllib.request
from pathlib import Path
from html.parser import HTMLParser
import xml.etree.ElementTree as ET
import validate_catalog as net
import cine_catalog_store as store

MAX_BYTES=8*1024*1024
MAX_PER_SOURCE=400
ARCHIVE="archive.org"
PUBLIC_LICENSE=re.compile(r"https?://(?:www\.)?creativecommons\.org/(?:licenses/(?:by|by-sa)/[234]\.0|publicdomain/(?:zero|mark)/1\.0)/?")

def fetch(url):
    with urllib.request.build_opener(net.Redirect()).open(urllib.request.Request(net.safe(url),headers={"User-Agent":"NASC-Everest/2"}),timeout=10) as r:
        if r.status!=200:raise ValueError("http_status")
        b=r.read(MAX_BYTES+1)
        if len(b)>MAX_BYTES:raise ValueError("source_size")
        return b.decode("utf-8-sig"),r.geturl()

def direct(url,kind):
    try:
        u=urllib.parse.urlsplit(url)
        return u.scheme in ("http","https") and u.hostname and not (u.username or u.password or u.fragment or u.query) and u.port in (None,80 if u.scheme=="http" else 443) and u.path.lower().endswith(".m3u8" if kind=="tv" else (".mp4",".mkv",".webm",".mov",".m4v",".avi"))
    except (TypeError,ValueError):return False

def row(x,source,kind,base):
    if not isinstance(x,dict):return None
    u=urllib.parse.urljoin(base,str(x.get("url360") or x.get("url") or x.get("stream") or x.get("contentUrl") or ""))
    if not direct(u,kind):return None
    t=store.clean_title(x.get("title") or x.get("name"))
    if not t:return None
    result={k:x[k] for k in ("year","genre","genres","country","series","season","episode","language","audio_language","license","rights_reference","tvg_id","duration") if k in x}
    result.update(id="custom_"+hashlib.sha256(u.encode()).hexdigest()[:20],title=t,kind=kind,source_id=source["id"],source="manual_public",url360=u,description=str(x.get("description") or "")[:450],poster=urllib.parse.urljoin(base,str(x.get("poster") or x.get("image") or x.get("thumb") or "")) if x.get("poster") or x.get("image") or x.get("thumb") else "",category=str(x.get("category") or ("Canais" if kind=="tv" else "Filmes"))[:80])
    if kind=="tv":result["url"]=u
    else:
        result["origin_url"]=u
        result["genre"]=str(x.get("genre") or x.get("genres") or x.get("category") or "Outros")[:200]
        if x.get("series") and x.get("season") is not None and x.get("episode") is not None:
            try:result.update(category="Séries",series=store.clean_title(x["series"]),season=int(x["season"]),episode=int(x["episode"]))
            except (TypeError,ValueError):return None
        else:result["category"]="Filmes"
    if source.get("rights_reference") and not result.get("rights_reference"):result["rights_reference"]=source["rights_reference"]
    return result

def extract_m3u(body,base):
    pending=None
    if "#EXT-X-STREAM-INF" in body:return []
    for line in body.splitlines():
        line=line.strip()
        if line.startswith("#EXTINF:"):
            title,attrs=net.extinf(line)
            pending={"title":title,"poster":attrs.get("tvg-logo",""),"category":attrs.get("group-title",""),"tvg_id":attrs.get("tvg-id",""),"language":attrs.get("tvg-language","")}
        elif line and not line.startswith("#") and pending:
            yield dict(pending,url=urllib.parse.urljoin(base,line))
            pending=None

def extract_json(obj,ctx=None,depth=0):
    if depth>7:return
    ctx=dict(ctx or {})
    if isinstance(obj,list):
        for v in obj[:MAX_PER_SOURCE]:yield from extract_json(v,ctx,depth+1)
    elif isinstance(obj,dict):
        data=dict(ctx,**obj)
        if any(data.get(k) for k in ("url","url360","stream","contentUrl")) and (data.get("title") or data.get("name")):yield data
        for k in ("items","data","movies","channels","results","series","seasons","episodes","@graph"):
            if isinstance(obj.get(k),(list,dict)):
                sub=dict(ctx)
                for a in ("series","season","episode","category","genre","language","license","rights_reference"):
                    if a in obj and not isinstance(obj[a],(list,dict)):sub[a]=obj[a]
                if k=="seasons":sub["series"]=obj.get("title",obj.get("name",sub.get("series","")))
                if k=="episodes":sub["season"]=obj.get("season",obj.get("number",sub.get("season")))
                yield from extract_json(obj[k],sub,depth+1)

def extract_rss(body,base):
    if "<!DOCTYPE" in body.upper() or "<!ENTITY" in body.upper():raise ValueError("xml_unsafe")
    root=ET.fromstring(body)
    for node in root.iter():
        if node.tag.split("}")[-1] not in ("item","entry"):continue
        d={}
        for c in node.iter():
            name=c.tag.split("}")[-1]
            if name in ("title","description","language","license"):d[name]=c.text or ""
            elif name in ("enclosure","content","link") and (c.get("url") or c.get("href")):
                u=c.get("url") or c.get("href")
                if c.get("rel") in (None,"enclosure") and urllib.parse.urlsplit(u).path.lower().endswith((".mp4",".m3u8",".mkv",".webm",".mov",".m4v",".avi")):d["url"]=u
            elif name in ("thumbnail","image"):d["poster"]=c.get("url") or c.text or ""
        if d.get("url"):yield d

class MediaHTML(HTMLParser):
    def __init__(self):super().__init__();self.rows=[];self.meta={};self.depth=0;self.video={};self.jsonld=[];self.in_json=False
    def handle_starttag(self,tag,attrs):
        d=dict(attrs)
        if tag=="meta":
            k=d.get("property") or d.get("name");v=d.get("content")
            if k and v:self.meta[k]=v
        if tag=="video":
            self.depth+=1;self.video={"poster":d.get("poster","")}
            if d.get("src"):self.rows.append(dict(self.video,url=d["src"]))
        elif tag=="source" and self.depth and d.get("src"):self.rows.append(dict(self.video,url=d["src"]))
        elif tag=="script" and d.get("type")=="application/ld+json":self.in_json=True
    def handle_data(self,data):
        if self.in_json:self.jsonld.append(data)
    def handle_endtag(self,tag):
        if tag=="video":self.depth=max(0,self.depth-1)
        elif tag=="script":self.in_json=False

def extract_html(body,base):
    parser=MediaHTML();parser.feed(body)
    for d in parser.rows:
        yield dict(d,title=parser.meta.get("og:title",""),description=parser.meta.get("og:description",""),poster=d.get("poster") or parser.meta.get("og:image",""),language=parser.meta.get("og:locale",""))
    for raw in parser.jsonld:
        try:yield from extract_json(json.loads(raw))
        except ValueError:continue

def archive_item(ident,required_url=None):
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,160}",str(ident)):return []
    data=json.loads(fetch("https://archive.org/metadata/"+ident)[0]);m=data.get("metadata",{})
    lic=m.get("licenseurl","")
    if not PUBLIC_LICENSE.fullmatch(str(lic)) or m.get("mediatype")!="movies":return []
    langs=m.get("language",[]);langs=langs if isinstance(langs,list) else [langs]
    if not langs or not all(store.portuguese(x) for x in langs):return []
    title=store.clean_title(m.get("title"))
    year=re.search(r"\b(?:18|19|20)\d{2}\b",str(m.get("date") or m.get("year") or ""))
    if not title or not year:return []
    files=[]
    for f in data.get("files",[]):
        name=str(f.get("name",""))
        if not name.lower().endswith((".mp4",".mkv",".webm",".mov",".m4v",".avi")):continue
        try:
            h=int(f.get("height") or 0);w=int(f.get("width") or 0);dur=float(f.get("length") or 0)
            if dur and dur<900:continue
            files.append((0 if name.lower().endswith(".mp4") and 0<h<=360 else 1 if name.lower().endswith(".mp4") and 0<h<=480 else 2,int(f.get("size") or 0),name))
        except (TypeError,ValueError):continue
    result=[]
    for _,__,name in (sorted(files) if required_url else sorted(files)[:3]):
        result.append({"title":title,"year":year.group(),"url":"https://archive.org/download/"+urllib.parse.quote(ident,safe="")+"/"+urllib.parse.quote(name,safe=""),"poster":"https://archive.org/services/img/"+ident,"description":str(m.get("description",""))[:450],"genre":str(m.get("subject",""))[:200],"language":"por","creator":str(m.get("creator") or "")[:250],"license":lic,"rights_reference":"https://archive.org/details/"+ident})
    return [x for x in result if x["url"]==required_url] if required_url else result

def archive_search(url,page=1):
    u=urllib.parse.urlsplit(url)
    if u.path.startswith("/details/"):return archive_item(urllib.parse.unquote(u.path.split("/")[2]))
    q=urllib.parse.parse_qs(u.query).get("q",[""])[0]
    if not q:return []
    q="("+q+") AND mediatype:movies AND licenseurl:*creativecommons.org*"
    params=urllib.parse.urlencode({"q":q,"fl[]":"identifier","rows":80,"page":page,"output":"json","sort[]":"identifier asc"})
    data=json.loads(fetch("https://archive.org/advancedsearch.php?"+params)[0])
    response=data.get("response")
    if not isinstance(response,dict) or not isinstance(response.get("docs"),list):raise ValueError("archive_search_invalid_response")
    ids=[x["identifier"] for x in response["docs"] if x.get("identifier")]
    def work(i):
        try:return archive_item(i)
        except Exception:return []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:return [r for group in ex.map(work,ids) for r in group]

def discover(source,kind,page=1):
    url=source["url"];u=urllib.parse.urlsplit(url)
    if kind=="cine" and u.hostname=="archive.org" and (u.path.startswith("/details/") or "advancedsearch" in u.path):
        raw=archive_search(url,page);base=url
    else:
        if direct(url,kind):raw=[dict(source,title=source.get("title") or u.path.rsplit("/",1)[-1],url=url)];base=url
        else:
            body,base=fetch(url);start=body.lstrip()
            if start.startswith("#EXTM3U"):raw=extract_m3u(body,base)
            elif start.startswith(("{","[")):raw=extract_json(json.loads(body))
            elif start.startswith(("<?xml","<rss","<feed")):raw=extract_rss(body,base)
            else:raw=extract_html(body,base)
    out={}
    for x in raw:
        r=row(x,source,kind,base)
        if r:out.setdefault(r["id"],r)
        if len(out)>=MAX_PER_SOURCE:break
    return list(out.values())

def main():
    ap=argparse.ArgumentParser();ap.add_argument("--output",default="translated_candidates.json");ap.add_argument("--state",default="translator_state.json");ap.add_argument("--recovery",default="recovery_candidates.json");a=ap.parse_args()
    cfg=json.loads(Path("sources.json").read_text(encoding="utf-8"));state=store.load(a.state) if Path(a.state).exists() else {"schema":1,"items":[]}
    pages={x["id"]:x["page"] for x in state["items"]}
    candidates={};audit=[]
    for key,kind in (("tv_sources","tv"),("movie_sources","cine")):
        for source in cfg.get(key,[])[:100]:
            if source.get("enabled",True) is False:continue
            ident=source["id"];page=pages.get(ident,1)
            try:
                rows=discover(source,kind,page);candidates.update({x["id"]:x for x in rows})
                if urllib.parse.urlsplit(source["url"]).hostname=="archive.org":pages[ident]=page+1 if rows else 1
                audit.append({"source_id":ident,"status":"discovered","count":len(rows)})
            except Exception as e:audit.append({"source_id":ident,"status":type(e).__name__,"count":0})
    if Path(a.recovery).exists():
        for x in store.load(a.recovery)["items"]:
            if isinstance(x,dict) and x.get("id"):candidates.setdefault(x["id"],x)
    store.write(a.output,{"schema":1,"items":list(candidates.values()),"audit":audit})
    store.write(a.state,{"schema":1,"items":[{"id":k,"page":v} for k,v in pages.items()]})
    print("TRANSLATED_CANDIDATES",len(candidates),audit,flush=True)
if __name__=="__main__":main()
