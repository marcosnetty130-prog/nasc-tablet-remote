"""Resilient public catalog ingestion. No secrets, no private network sources."""
import concurrent.futures,datetime,json,re,subprocess,urllib.request,urllib.parse,ipaddress,socket,xml.etree.ElementTree as ET,shutil
from pathlib import Path
MAX_BYTES=512*1024
MAX_ITEMS=60
# Explicit public origin policy. Extend deliberately after reviewing a new provider.
HOSTS={"iptv-org.github.io","archive.org","www.archive.org","dai.google.com","rnw-rn.otteravision.com","cdn.live.br1.jmvstream.com","github.com","raw.githubusercontent.com","release-assets.githubusercontent.com","objects.githubusercontent.com"}
def safe(url):
    u=urllib.parse.urlsplit(url)
    h=u.hostname or ""
    if u.scheme!="https" or u.username or u.password or u.port not in (None,443) or u.fragment or u.query:raise ValueError("public HTTPS URL without token required")
    if h not in HOSTS and not re.fullmatch(r"ia[0-9]+\.us\.archive\.org",h):raise ValueError("unreviewed origin")
    for a in socket.getaddrinfo(h,443,type=socket.SOCK_STREAM):
        if not ipaddress.ip_address(a[4][0]).is_global:raise ValueError("nonpublic origin")
    return url
class Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        safe(newurl)
        return super().redirect_request(req,fp,code,msg,headers,newurl)
def read(url):
    with urllib.request.build_opener(Redirect()).open(urllib.request.Request(safe(url),headers={"User-Agent":"NASC-Everest-Catalog/1"}),timeout=6) as r:
        b=r.read(MAX_BYTES+1)
        if len(b)>MAX_BYTES:raise ValueError("collection too large")
        return b.decode("utf-8-sig")
def category(c,kind):
    c=c.strip().lower()
    if kind=="channels":return "Canais"
    if "infant" in c or "desenho" in c:return "Infantil"
    if "document" in c:return "Documentários"
    if "lanç" in c or "lanc" in c:return "Lançamentos"
    return "Séries" if "série" in c or "serie" in c else "Filmes"
def item(title,url,kind,cat="",extra=None):
    import hashlib
    safe(url)
    d={"id":"custom_"+hashlib.sha256(url.encode()).hexdigest()[:20],"title":title.strip()[:150] or urllib.parse.unquote(urllib.parse.urlsplit(url).path.rsplit("/",1)[-1]),"category":category(cat,kind),"source":"manual_public","description":"","poster":"","url" if kind=="channels" else "url360":url}
    if extra:
        for k in ("series","season","episode","description","poster","license","rights_reference"):
            if k in extra:d[k]=extra[k]
    if kind=="movies":
        m=re.search(r"(?i)\b[ST](\d{1,2})\s*E(\d{1,3})\b|\b(\d{1,2})x(\d{1,3})\b|\btemporada\s*(\d{1,2})\s*[-: ]*epis[oó]dio\s*(\d{1,3})\b",d["title"])
        if m:
            d.setdefault("series",d["title"][:m.start()].strip(" -._") or d["title"])
            d.setdefault("season",int(m.group(1) or m.group(3) or m.group(5)))
            d.setdefault("episode",int(m.group(2) or m.group(4) or m.group(6)))
        if d.get("series") and d.get("season") is not None and d.get("episode") is not None:
            d["category"]="Séries"
            try:
                d["season"]=int(d["season"]);d["episode"]=int(d["episode"])
                if not (0<=d["season"]<=999 and 0<=d["episode"]<=9999):raise ValueError("episode bounds")
            except (ValueError,TypeError):d.pop("season",None);d.pop("episode",None)
    return d

def json_rows(data,ctx=None,depth=0):
    if depth>6:return
    ctx=dict(ctx or {})
    if isinstance(data,list):
        for child in data[:MAX_ITEMS]:yield from json_rows(child,ctx,depth+1)
    elif isinstance(data,dict):
        for key in ("series","season","episode","description","poster","license","rights_reference","category"):
            if key in data and not isinstance(data[key],(dict,list)):ctx[key]=data[key]
        if "seasons" in data or "episodes" in data:ctx.setdefault("series",data.get("title",data.get("name","")))
        for key in ("items","seasons","episodes","movies","channels"):
            rows=data.get(key)
            if isinstance(rows,list):
                for child in rows[:MAX_ITEMS]:
                    info=dict(ctx)
                    if key=="seasons" and isinstance(child,dict):info["season"]=child.get("season",child.get("number",child.get("season_number")))
                    if key=="episodes" and isinstance(child,dict):info["episode"]=child.get("episode",child.get("number",child.get("episode_number")))
                    yield from json_rows(child,info,depth+1)
        if data.get("url") or data.get("url360"):yield dict(ctx,**{k:v for k,v in data.items() if k not in ctx})
def expand(title,url,kind,cat):
    safe(url);p=urllib.parse.urlsplit(url).path.lower()
    if not p.endswith((".m3u",".m3u8",".json",".rss",".xml")):return [item(title,url,kind,cat)]
    body=read(url)
    if "#EXT-X-" in body: # HLS is one stream, not a channel list
        return [item(title,url,kind,cat)]
    out=[]
    if p.endswith((".m3u",".m3u8")):
        name=title;attrs={}
        for line in body.splitlines():
            line=line.strip()
            if line.startswith("#EXTINF:"):
                name=line.rsplit(",",1)[-1].strip()
                attrs=dict(re.findall(r'([\w-]+)="([^"]*)"',line))
                name=attrs.get("tvg-name") or name
            elif line and not line.startswith("#"):
                try:
                    candidate=urllib.parse.urljoin(url,line)
                    if urllib.parse.urlsplit(url).hostname=="iptv-org.github.io" and urllib.parse.urlsplit(candidate).hostname not in {"dai.google.com","sbtnews.maissbt.com","cdn.live.br1.jmvstream.com","rnw-rn.otteravision.com"}:continue
                    out.append(item(name,candidate,kind,attrs.get("group-title",cat),{"poster":attrs.get("tvg-logo",""),"description":attrs.get("description","")}))
                except Exception:print("WARN collection item skipped")
    elif p.endswith(".json"):
        data=json.loads(body);rows=list(json_rows(data))[:MAX_ITEMS]
        for x in rows[:MAX_ITEMS]:
            if not isinstance(x,dict):continue
            try:out.append(item(str(x.get("title",x.get("name",""))),urllib.parse.urljoin(url,x.get("url",x.get("url360",""))),kind,str(x.get("category",cat)),x))
            except Exception:print("WARN JSON item skipped")
    else:
        # Reject DTD/entity input before XML parse.
        if "<!DOCTYPE" in body.upper() or "<!ENTITY" in body.upper():raise ValueError("XML declaration rejected")
        for x in ET.fromstring(body).findall(".//item")[:MAX_ITEMS]:
            en=x.find("enclosure");u=en.get("url","") if en is not None else x.findtext("link","")
            try:out.append(item(x.findtext("title",""),urllib.parse.urljoin(url,u),kind,cat,{"description":x.findtext("description","")[:300]}))
            except Exception:print("WARN RSS item skipped")
    return out[:MAX_ITEMS]
def manual(kind):
    file="minhas_fontes_tv.txt" if kind=="channels" else "minhas_fontes_cine.txt"
    out=[]
    for n,line in enumerate(Path(file).read_text(encoding="utf-8-sig").splitlines()[:100],1):
        if not line.strip() or line.lstrip().startswith("#"):continue
        try:
            p=[x.strip() for x in line.split("|")]
            if kind=="channels":
                if len(p)==1:name,url="",p[0]
                elif len(p)==2:name,url=p
                else:raise ValueError("expected URL or name | URL")
                cat="Canais"
            else:
                if len(p) not in (1,3):raise ValueError("expected URL or URL | type | category")
                url=p[0];name="";cat="Filmes" if len(p)==1 else p[1]+" "+p[2]
                if urllib.parse.urlsplit(url).hostname=="commons.wikimedia.org":continue # handled by cine discovery workflow
                if not url.startswith("https://"):raise ValueError("title awaits licensed source")
            out.extend(expand(name,url,kind,cat))
        except Exception as e:print("WARN",file,"line",n,type(e).__name__,str(e)[:90])
    return out[:MAX_ITEMS]
def probe(row,kind):
    try:
        url=safe(row.get("url" if kind=="channels" else "url360",""))
        p=subprocess.run(["ffprobe","-v","error","-rw_timeout","5000000","-analyzeduration","2500000","-probesize","524288","-show_streams","-show_format","-of","json",url],capture_output=True,text=True,timeout=15,check=True)
        d=json.loads(p.stdout);v=next(s for s in d["streams"] if s["codec_type"]=="video");a=next(s for s in d["streams"] if s["codec_type"]=="audio")
        if not (v.get("codec_name")=="h264" and "Baseline" in v.get("profile","") and v.get("width",9999)<=640 and v.get("height",9999)<=360 and v.get("pix_fmt")=="yuv420p" and a.get("codec_name")=="aac"):return None,"not_baseline_360p_aac"
        q=subprocess.run(["ffmpeg","-nostdin","-v","info","-rw_timeout","5000000","-i",url,"-t","4","-vf","blackdetect=d=2:pix_th=0.10","-af","silencedetect=n=-50dB:d=2","-f","null","-"],capture_output=True,text=True,timeout=18,check=True)
        if "black_start:" in q.stderr or "silence_start:" in q.stderr:return None,"black_or_silent_sample"
        x=dict(row,validation="runner_probe",width=v["width"],height=v["height"],profile=v["profile"],video_codec="h264",audio_codec="aac",audio_sample_rate=a.get("sample_rate"))
        # Archive.org metadata is used only for the actual item, never invented translations.
        if row.get("source")=="archive_org":
            m=re.match(r"https://archive.org/download/([^/]+)/",url)
            if m:
                try:
                    meta=json.loads(read("https://archive.org/metadata/"+m.group(1))).get("metadata",{})
                    x["description"]=str(meta.get("description",row.get("description","")))[:450]
                    x["poster"]="https://archive.org/services/img/"+m.group(1)
                except Exception:pass
        return x,"ok"
    except Exception as e:return None,type(e).__name__
def main():
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):raise SystemExit("FFmpeg missing; preserving all catalogs")
    for kind in ("channels","movies"):
        dest=Path(kind+"_validated.json")
        try:previous=json.loads(dest.read_text())
        except Exception:previous={}
        rows=json.loads(Path(kind+".json").read_text())["items"]+manual(kind)
        rows=list({r.get("id"):r for r in rows if r.get("id")}.values())[:MAX_ITEMS]
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:results=list(ex.map(lambda x:probe(x,kind),rows))
        fresh={x["id"]:x for x,s in results if x is not None}
        rejected=[{"id":r["id"],"reason":s} for r,(x,s) in zip(rows,results) if x is None]
        for old in previous.get("items",[]):
            if old.get("validation") in ("runner_probe","last_known_good") and old.get("id") not in fresh:
                fresh[old["id"]]=dict(old,validation="last_known_good")
        payload={"schema":1,"generated_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"status":"ready" if fresh else "no_compatible_sources","items":sorted(fresh.values(),key=lambda x:(str(x.get("series",x.get("title",""))).casefold(),int(x.get("season") or 0) if str(x.get("season") or 0).isdigit() else 0,int(x.get("episode") or 0) if str(x.get("episode") or 0).isdigit() else 0)),"rejected":rejected}
        temp=dest.with_suffix(".tmp");temp.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n");temp.replace(dest)
        print(kind,"approved or last known good",len(fresh),"rejected",len(rejected))
if __name__=="__main__":main()
