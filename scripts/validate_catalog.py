"""Resilient public catalog ingestion. No secrets, no private network sources."""
import concurrent.futures,datetime,json,re,subprocess,urllib.request,urllib.parse,ipaddress,socket,xml.etree.ElementTree as ET,shutil
from pathlib import Path
MAX_BYTES=512*1024
MAX_ITEMS=100
MAX_PROBES=120
MAX_TV_PROBES=500
BR_PLAYLIST="https://iptv-org.github.io/iptv/countries/br.m3u"
SOURCE_AUDIT={}
# Public HTTP(S) only; no domain or language allowlist. CI runs in an isolated UID
# with an egress firewall, including redirects and HLS child requests.
def safe(url):
    u=urllib.parse.urlsplit(url)
    h=u.hostname or ""
    if u.scheme not in ("http","https") or not h or u.username or u.password or u.port not in (None,80 if u.scheme=="http" else 443) or u.fragment:
        raise ValueError("public HTTP(S) URL required")
    if any(re.search(r"(?i)token|password|passwd|secret|signature|auth|session|api[_-]?key",k) for k,v in urllib.parse.parse_qsl(u.query)):
        raise ValueError("credentials must not be published")
    for a in socket.getaddrinfo(h,u.port or (443 if u.scheme=="https" else 80),type=socket.SOCK_STREAM):
        ip=ipaddress.ip_address(a[4][0])
        if not ip.is_global or ip.is_multicast or ip.is_reserved:raise ValueError("nonpublic origin")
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
    if kind=="channels":return c[:60] if c else "Canais"
    if "infant" in c or "desenho" in c:return "Infantil"
    if "document" in c:return "Documentários"
    if "lanç" in c or "lanc" in c:return "Lançamentos"
    return "Séries" if "série" in c or "serie" in c else "Filmes"
def item(title,url,kind,cat="",extra=None):
    import hashlib
    safe(url)
    d={"id":"custom_"+hashlib.sha256(url.encode()).hexdigest()[:20],"title":title.strip()[:150] or urllib.parse.unquote(urllib.parse.urlsplit(url).path.rsplit("/",1)[-1]),"category":category(cat,kind),"source":"manual_public","description":"","poster":"","url" if kind=="channels" else "url360":url}
    if extra:
        for k in ("series","season","episode","description","poster","license","rights_reference","tvg_id"):
            if k in extra:d[k]=extra[k]
    if kind=="channels" and extra and extra.get("tvg_id"):d["tvg_id"]=str(extra["tvg_id"])[:120]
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
def extinf(line):
    attrs=dict(re.findall(r'([\w-]+)="([^"]*)"',line))
    # Separator is the first comma outside double quotes, not a comma in group-title.
    quoted=False;name=""
    for i,ch in enumerate(line):
        if ch=='"':quoted=not quoted
        elif ch==',' and not quoted:name=line[i+1:].strip();break
    return attrs.get("tvg-name") or name,attrs

def archive_rows(url):
    # Open collections/search results are metadata; obtain actual public media
    # from their item records and keep the declared reuse licence.
    u=urllib.parse.urlsplit(url)
    if u.hostname!="archive.org":return None
    if u.path not in ("/advancedsearch.php","/advanced_search.php") and not u.path.startswith("/details/"):return None
    if u.path.startswith("/details/"):
        ident=u.path.split("/")[2]
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,160}",ident):return []
        query="collection:"+ident
    else:
        query=urllib.parse.parse_qs(u.query).get("q",[""])[0][:300]
        if not query:return []
    query="("+query+") AND mediatype:movies"
    params=urllib.parse.urlencode({"q":query,"fl[]":["identifier","title"],"rows":24,"page":1,"output":"json"},doseq=True)
    data=json.loads(read("https://archive.org/advancedsearch.php?"+params))
    out=[]
    for doc in data.get("response",{}).get("docs",[])[:24]:
        ident=str(doc.get("identifier",""))
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,160}",ident):continue
        try:
            meta=json.loads(read("https://archive.org/metadata/"+ident));m=meta.get("metadata",{})
            lic=str(m.get("licenseurl","")).replace("http:","https:",1)
            if not re.fullmatch(r"https://creativecommons\.org/(?:licenses/(?:by|by-sa)/[234]\.0|publicdomain/(?:zero|mark)/1\.0)/?",lic):continue
            files=[f for f in meta.get("files",[]) if str(f.get("name","")).lower().endswith(".mp4") and str(f.get("size","")).isdigit() and int(f["size"])>0]
            if not files:continue
            def score(f):
                try:h=int(f.get("height") or 9999)
                except (TypeError,ValueError):h=9999
                return (0 if h<=360 else 1,int(f["size"]))
            f=min(files,key=score)
            path="https://archive.org/download/"+urllib.parse.quote(ident,safe="")+"/"+urllib.parse.quote(f["name"],safe="")
            description=re.sub(r"<[^>]*>"," ",str(m.get("description","")))[:450]
            row=item(str(m.get("title",doc.get("title",ident))),path,"movies","Filmes",{"license":lic,"rights_reference":"https://archive.org/details/"+ident,"poster":"https://archive.org/services/img/"+ident,"description":description})
            row["source"]="archive_org";out.append(row)
        except Exception:continue
    return out

def expand(title,url,kind,cat,extra=None):
    safe(url);p=urllib.parse.urlsplit(url).path.lower()
    if kind=="movies":
        rows=archive_rows(url)
        if rows is not None:return rows
    if p.endswith((".mp4",".m4v",".ts")):return [item(title,url,kind,cat,extra)]
    if p.endswith((".m3u8",".m3u")):
        body=read(url)
        if "#EXT-X-" in body:return [item(title,url,kind,cat,extra)]
        if not body.lstrip().startswith("#EXTM3U"):raise ValueError("not a playlist")
        return playlist_rows(body,url,kind,cat)
    # API or feed endpoints do not have to end in .json. Parse only explicit
    # public media fields, not arbitrary links or iframe/player internals.
    body=read(url);stripped=body.lstrip()
    out=[]
    if stripped.startswith(("{","[")):
        data=json.loads(body)
        for x in json_rows(data):
            try:
                candidate=urllib.parse.urljoin(url,x.get("url360") or x.get("url") or "")
                if not urllib.parse.urlsplit(candidate).path.lower().endswith((".mp4",".m4v",".m3u8",".ts")):continue
                out.append(item(str(x.get("title",x.get("name",""))),candidate,kind,str(x.get("category",cat)),x))
            except Exception:continue
    elif stripped.startswith("#EXTM3U"):return playlist_rows(body,url,kind,cat)
    elif stripped.startswith("<?xml") or stripped.startswith("<rss"):
        if "<!DOCTYPE" in body.upper() or "<!ENTITY" in body.upper():raise ValueError("XML declaration rejected")
        for x in ET.fromstring(body).findall(".//item"):
            en=x.find("enclosure");u=en.get("url","") if en is not None else ""
            if not u:continue
            try:out.append(item(x.findtext("title",""),urllib.parse.urljoin(url,u),kind,cat,{"description":x.findtext("description","")[:300]}))
            except Exception:continue
    else:
        # Standard HTML media elements only, no torrent or embed resolution.
        from html.parser import HTMLParser
        class Media(HTMLParser):
            def __init__(self):super().__init__();self.depth=0;self.urls=[];self.poster=""
            def handle_starttag(self,tag,attrs):
                d=dict(attrs)
                if tag=="video":
                    self.depth+=1;self.poster=d.get("poster","")
                    if d.get("src"):self.urls.append((d["src"],self.poster))
                if tag=="source" and self.depth and d.get("src"):self.urls.append((d["src"],self.poster))
            def handle_endtag(self,tag):
                if tag=="video":self.depth=max(0,self.depth-1)
        parser=Media();parser.feed(body)
        for u,poster in parser.urls[:MAX_ITEMS]:
            try:
                candidate=urllib.parse.urljoin(url,u)
                if urllib.parse.urlsplit(candidate).path.lower().endswith((".mp4",".m4v",".m3u8",".ts")):
                    out.append(item(title,candidate,kind,cat,{"poster":urllib.parse.urljoin(url,poster) if poster else ""}))
            except Exception:continue
    return out[:MAX_ITEMS]

def playlist_rows(body,base,kind,cat):
    out=[];name="";attrs={};pending=False
    for line in body.splitlines():
        line=line.strip()
        if line.startswith("#EXTINF:"):name,attrs=extinf(line);pending=True
        elif line and not line.startswith("#"):
            if not pending:continue
            try:
                candidate=urllib.parse.urljoin(base,line)
                out.append(item(name,candidate,kind,attrs.get("group-title",cat),{"poster":attrs.get("tvg-logo",""),"description":attrs.get("description",""),"tvg_id":attrs.get("tvg-id","")}))
            except Exception:pass
            name="";attrs={};pending=False
    return out[:MAX_TV_PROBES if kind=="channels" else MAX_ITEMS]

def registry_inputs(kind,path="sources.json"):
    """Explicitly enabled, typed public sources only; no embed or torrent resolution."""
    p=Path(path)
    if not p.is_file():return [],[]
    audit=[];out=[]
    try:
        if p.stat().st_size>65536:raise ValueError("registry size")
        doc=json.loads(p.read_text(encoding="utf-8-sig"))
        if doc.get("schema")!=2:raise ValueError("registry schema")
        key="tv_sources" if kind=="channels" else "movie_sources"
        rows=doc.get(key,[])
        if not isinstance(rows,list) or len(rows)>100:raise ValueError("registry entries")
    except (OSError,ValueError,TypeError,AttributeError):
        return [],[{"line":-1,"status":"registry_invalid"}]
    ids=set()
    for i,x in enumerate(rows,1):
        line=-100-i
        try:
            if not isinstance(x,dict):raise ValueError("entry")
            ident=x.get("id","")
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}",ident) or ident in ids:raise ValueError("id")
            ids.add(ident)
            if x.get("enabled") is not True:
                audit.append({"line":line,"status":"registry_disabled","source_id":ident});continue
            typ=x.get("type")
            url=x.get("url","")
            u=urllib.parse.urlsplit(url)
            if u.scheme not in ("http","https") or not u.hostname or u.username or u.password or u.fragment:raise ValueError("url")
            if typ not in (("m3u","json","rss","hls") if kind=="channels" else ("json","rss","mp4")):raise ValueError("type")
            # Existing Brazil discovery is already configured in the TV importer.
            # New sources require a declared rights reference; this is not independent proof.
            if not (kind=="channels" and url==BR_PLAYLIST):
                rights=urllib.parse.urlsplit(x.get("rights_reference",""))
                if rights.scheme!="https" or not rights.hostname or rights.username or rights.password or rights.query or rights.fragment:
                    audit.append({"line":line,"status":"registry_rights_review","source_id":ident});continue
            filters=x.get("filters",[])
            if not isinstance(filters,list) or len(filters)>50 or any(not isinstance(f,str) or not f.strip() or len(f)>100 for f in filters):raise ValueError("filters")
            out.append((line,ident,url,"Canais" if kind=="channels" else "Filmes",{"_registry_filters":filters}))
        except (ValueError,TypeError,AttributeError):
            audit.append({"line":line,"status":"registry_invalid_entry"})
    return out,audit

def manual(kind):
    file="minhas_fontes_tv.txt" if kind=="channels" else "minhas_fontes_cine.txt"
    inputs=[];pending=None;audit=[]
    for n,line in enumerate(Path(file).read_text(encoding="utf-8-sig").splitlines(),1):
        line=line.strip()
        if line.startswith("#EXTINF:"):
            pending=extinf(line);continue
        if not line or line.startswith("#"):continue
        p=[x.strip() for x in line.split("|")]
        name="";extra={};cat="Canais" if kind=="channels" else "Filmes"
        try:
            if kind=="channels":
                if len(p)==1:url=p[0]
                elif len(p)==2:name,url=p
                else:raise ValueError("invalid line format")
                if pending:
                    pname,attrs=pending;name=name or pname;cat=attrs.get("group-title",cat)
                    extra={"poster":attrs.get("tvg-logo",""),"tvg_id":attrs.get("tvg-id",""),"description":attrs.get("description","")}
            else:
                if len(p) not in (1,2,3):raise ValueError("invalid line format")
                if len(p)==2:name,url=p
                else:url=p[0]
                if len(p)==3:cat=p[1]+" "+p[2]
                if urllib.parse.urlsplit(url).hostname=="commons.wikimedia.org" and urllib.parse.urlsplit(url).path.startswith("/wiki/Category:"):
                    audit.append({"line":n,"status":"collection_discovery"});continue
            inputs.append((n,name,url,cat,extra))
        except Exception:audit.append({"line":n,"status":"invalid_format"})
        finally:pending=None
    registry,registry_audit=registry_inputs(kind)
    inputs.extend(registry);audit.extend(registry_audit)
    # No implicit playlist; only the configured inputs.
    # Manual direct sources take priority over the broad default collection.
    inputs.sort(key=lambda x:0 if x[4].get("tvg_id") or urllib.parse.urlsplit(x[2]).path.lower().endswith((".m3u8",".mp4")) else 1)
    unique={};out=[]
    def work(entry):
        n,name,url,cat,extra=entry
        try:
            u=urllib.parse.urlsplit(url)
            # Metadata APIs are not playback URLs; public catalog records may
            # be queried, but private credentials and unverified torrent/embed
            # resolution are not part of this streaming adapter.
            if kind=="movies" and any(t in cat.casefold() for t in ("torrent","embed","yts","thetvdb","descoberta","tendências","top avaliad","em cartaz","séries em emissão","séries top")) and not u.path.lower().endswith((".mp4",".m3u8")):
                return [],"metadata_or_no_direct_media"
            rows=expand(name,url,kind,cat,extra)
            filters=extra.get("_registry_filters",[])
            if filters:rows=[row for row in rows if any(f.casefold() in row.get("title","").casefold() for f in filters)]
            return rows,"discovered" if rows else "no_direct_media"
        except Exception as exc:
            return [],("http_"+str(exc.code) if isinstance(exc,urllib.error.HTTPError) else type(exc).__name__)
    # Repeated URLs are fetched once, not relabeled as distinct channels.
    for entry in inputs:
        n,name,url,cat,extra=entry
        if url in unique:
            audit.append({"line":n,"status":"duplicate_url","original_line":unique[url]});continue
        unique[url]=n
    selected=[e for e in inputs if unique[e[2]]==e[0]]
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        for entry,(rows,status) in zip(selected,pool.map(work,selected)):
            audit.append({"line":entry[0],"status":status,"discovered":len(rows)})
            out.extend(dict(row,_source_line=entry[0]) for row in rows)
    SOURCE_AUDIT[kind]=sorted(audit,key=lambda x:x["line"])
    return out

def compatible_variant(url):
    # Select a small AVC rendition from a master playlist before decoding.
    if not urllib.parse.urlsplit(url).path.lower().endswith(".m3u8"):return url
    try:
        body=read(url)
        lines=body.splitlines();variants=[]
        for i,line in enumerate(lines[:-1]):
            if not line.startswith("#EXT-X-STREAM-INF:"):continue
            m=re.search(r"RESOLUTION=(\d+)x(\d+)",line)
            if not m:continue
            w,h=map(int,m.groups())
            if not (0<w<=640 and 0<h<=360):continue
            if "CODECS=" in line and "avc1.42" not in line.lower():continue
            child=lines[i+1].strip()
            if not child or child.startswith("#"):continue
            variants.append((w*h,safe(urllib.parse.urljoin(url,child))))
        if variants:return min(variants)[1]
    except Exception:pass
    return url

def reviewed_cinema(row):
    # Validate independent item metadata automatically, not a hand-maintained reviewed_works map.
    try:
        url=row.get("url360") or row.get("origin_url")
        u=urllib.parse.urlsplit(url)
        if u.hostname!="archive.org" or not u.path.startswith("/download/"):return None
        ident=urllib.parse.unquote(u.path.split("/")[2])
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,160}",ident):return None
        data=json.loads(read("https://archive.org/metadata/"+ident))
        m=data.get("metadata",{})
        lic=str(m.get("licenseurl","")).replace("http:","https:",1)
        if not re.fullmatch(r"https://(?:www\.)?creativecommons\.org/(?:licenses/(?:by|by-sa)/[234]\.0|publicdomain/(?:zero|mark)/1\.0)/?",lic):return None
        if m.get("mediatype")!="movies":return None
        from cine_catalog_store import portuguese,clean_title
        langs=m.get("language",[])
        if not isinstance(langs,list):langs=[langs]
        if not any(portuguese(x) for x in langs):return None
        coll=m.get("collection",[])
        if not isinstance(coll,list):coll=[coll]
        title=clean_title(m.get("title"))
        year=re.match(r"((?:18|19|20)\d{2})",str(m.get("date") or m.get("year") or ""))
        if not title or not year:return None
        name=urllib.parse.unquote(u.path.split("/",3)[3])
        if not any(f.get("name")==name for f in data.get("files",[])):return None
        ep=bool(row.get("series") and type(row.get("season")) is int and type(row.get("episode")) is int and row["episode"]>0)
        if ep:
            if not set(coll)&{"classic_tv","television"}:return None
        elif "feature_films" not in coll:return None
        x=dict(row,title=title,year=year[1],genres=str(m.get("subject",""))[:300],license=lic,rights_reference="https://archive.org/details/"+ident,category="Séries" if ep else "Filmes",work_type="episode" if ep else "film",metadata_evidence="archive_item_collection_language_license")
        poster="https://archive.org/services/img/"+ident
        x.update(check_poster(poster));x["poster_origin"]=poster;x["poster"]=poster
        return x
    except Exception:return None
def check_poster(url):
    # Called inside isolated public-only network validation. Bound bytes and decode one frame.
    import tempfile
    if not isinstance(url,str) or not url.startswith("https://"):raise ValueError("poster_url")
    with urllib.request.build_opener(Redirect()).open(urllib.request.Request(safe(url),headers={"User-Agent":"NASC-Everest-Catalog/1"}),timeout=6) as r:
        if r.status!=200 or r.headers.get_content_type() not in ("image/jpeg","image/png","image/webp"):raise ValueError("poster_http")
        b=r.read(2097153)
    if not 0<len(b)<=2097152:raise ValueError("poster_size")
    if b.startswith(b"\xff\xd8"):suffix=".jpg"
    elif b.startswith(b"\x89PNG\r\n\x1a\n"):suffix=".png"
    elif b.startswith(b"RIFF") and b[8:12]==b"WEBP":suffix=".webp"
    else:raise ValueError("poster_format")
    with tempfile.TemporaryDirectory() as d:
        p=Path(d)/("poster"+suffix);p.write_bytes(b)
        q=subprocess.run(["ffprobe","-v","error","-select_streams","v:0","-show_entries","stream=width,height","-of","json",str(p)],capture_output=True,text=True,timeout=5,check=True)
        v=json.loads(q.stdout)["streams"][0];w,h=int(v["width"]),int(v["height"])
        if not (64<=w<=1600 and 64<=h<=1600):raise ValueError("poster_dimensions")
        subprocess.run(["ffmpeg","-nostdin","-v","error","-i",str(p),"-frames:v","1","-f","null","-"],capture_output=True,timeout=5,check=True)
    if len(b)>262144:raise ValueError("installed_proxy_poster_limit")
    return {"poster_validation":"http200_decoded_image","poster_verified_url":url,"poster_width":w,"poster_height":h,"poster_bytes":len(b)}

def probe(row,kind):
    try:
        if kind=="movies":
            row=reviewed_cinema(row)
            if row is None:return None,"work_or_poster_not_reviewed"
        key="url" if kind=="channels" else "url360"
        url=compatible_variant(safe(row.get(key,"")))
        p=subprocess.run(["ffprobe","-v","error","-protocol_whitelist","http,https,tcp,tls,crypto","-rw_timeout","5000000","-analyzeduration","2500000","-probesize","524288","-show_streams","-show_format","-of","json",url],capture_output=True,text=True,timeout=8 if kind=="channels" else 15,check=True)
        d=json.loads(p.stdout);v=next(s for s in d["streams"] if s["codec_type"]=="video");a=next(s for s in d["streams"] if s["codec_type"]=="audio")
        from cine_catalog_store import portuguese
        if not portuguese(a.get("tags",{}).get("language","und")):return None,"audio_language_not_portuguese"
        if kind=="movies":
            duration=float(d.get("format",{}).get("duration",0))
            if not __import__("math").isfinite(duration) or duration<(1080 if row.get("category")=="Séries" else 3000):return None,"duration_below_cinema_minimum"
            if row.get("category")=="Séries" and not (row.get("series") and isinstance(row.get("season"),int) and isinstance(row.get("episode"),int) and row["episode"]>0):return None,"episode_hierarchy_missing"
        if kind=="movies":
            codec_ok=(v.get("profile") in ("Baseline","Constrained Baseline","Main") and 0<v.get("width",9999)<=854 and 0<v.get("height",9999)<=480 and a.get("codec_name") in ("aac","mp3"))
        else:
            codec_ok=("Baseline" in v.get("profile","") and 0<v.get("width",9999)<=640 and 0<v.get("height",9999)<=360 and a.get("codec_name")=="aac")
        if not (v.get("codec_name")=="h264" and v.get("pix_fmt")=="yuv420p" and codec_ok):return None,"incompatible_native_codec"
        q=subprocess.run(["ffmpeg","-nostdin","-v","info","-protocol_whitelist","http,https,tcp,tls,crypto","-rw_timeout","5000000","-i",url,"-t","4","-vf","blackdetect=d=2:pix_th=0.10","-af","silencedetect=n=-50dB:d=2","-f","null","-"],capture_output=True,text=True,timeout=18,check=True)
        if "black_start:" in q.stderr or "silence_start:" in q.stderr:return None,"black_or_silent_sample"
        w,h=int(v["width"]),int(v["height"])
        if w<=0 or h<=0 or not 0.2<=w/h<=5:return None,"invalid_aspect_ratio"
        if not re.search(r"frame=\s*[1-9]\d*",q.stderr):return None,"no_decoded_frames"
        x=dict(row,validation="runner_probe",width=w,height=h,profile=v["profile"],video_codec="h264",audio_codec=a["codec_name"],audio_sample_rate=a.get("sample_rate"))
        if kind=="channels":x["selected_url"]=url
        else:x[key]=url;x["duration"]=duration
        x["display_aspect_ratio"]=v.get("display_aspect_ratio","")
        x["audio_language"]=a.get("tags",{}).get("language","und")
        if kind=="movies" and urllib.parse.urlsplit(url).path.lower().endswith(".mp4"):
            x["origin_url"]=url
            x["poster_origin"]=x.get("poster","")
            x["direct_stream"]=True
        # Archive.org metadata is used only for the actual item, never invented translations.
        if row.get("source")=="archive_org" and kind!="movies":
            m=re.match(r"https://archive.org/download/([^/]+)/",url)
            if m:
                try:
                    meta=json.loads(read("https://archive.org/metadata/"+m.group(1))).get("metadata",{})
                    x["description"]=str(meta.get("description",row.get("description","")))[:450]
                    x["poster"]="https://archive.org/services/img/"+m.group(1)
                except Exception:pass
        return x,"ok"
    except Exception as e:return None,type(e).__name__
def fair_candidates(base,manual_rows,key,limit):
    # Keep base entries first, then round-robin across registered sources.
    from collections import deque
    groups={}
    seen=set()
    output=[]
    def add(row):
        u=row.get(key)
        if not u or not row.get("id") or u in seen or len(output)>=limit:return
        seen.add(u)
        output.append({k:v for k,v in row.items() if k!="_source_line"})
    for row in base:add(row)
    for row in manual_rows:
        groups.setdefault(row.get("_source_line",0),deque()).append(row)
    active=deque(groups.values())
    while active and len(output)<limit:
        group=active.popleft()
        add(group.popleft())
        if group:active.append(group)
    return output

def main():
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):raise SystemExit("FFmpeg missing; preserving all catalogs")
    for kind in ("channels","movies"):
        dest=Path(kind+"_validated.json")
        try:previous=json.loads(dest.read_text())
        except Exception:previous={}
        base_rows=json.loads(Path(kind+".json").read_text())["items"]
        key="url" if kind=="channels" else "url360"
        rows=fair_candidates(base_rows,manual(kind),key,MAX_TV_PROBES if kind=="channels" else MAX_PROBES)
        health={}
        if kind=="channels":
            from tv_health_check import bounded
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
                health=dict(zip([r["id"] for r in rows],ex.map(bounded,[r["url"] for r in rows])))
        def checked(row):
            h=health.get(row["id"],{})
            if h.get("status")=="QUARANTINE":return None,h["reason"]
            return probe(row,kind)
        with concurrent.futures.ThreadPoolExecutor(max_workers=12 if kind=="channels" else 8) as ex:results=list(ex.map(checked,rows))
        if kind=="channels":
            quarantine=[{"id":r["id"],"title":r.get("title",""),"reason":reason,"status":"QUARANTINE"} for r,(x,reason) in zip(rows,results) if x is None]
            # Source entries remain untouched; no credentials or raw URLs are copied into the report.
            quarantine.extend({"source_line":a["line"],"status":"QUARANTINE","reason":a["status"]} for a in SOURCE_AUDIT.get(kind,[]) if a["status"] not in ("discovered","duplicate_url"))
            Path("quarantine.json").write_text(json.dumps({"schema":1,"generated_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"items":quarantine},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        from cine_catalog_store import curate_tv
        fresh={x["id"]:x for x,s in results if x is not None}
        if kind=="channels":
            fresh={x["id"]:x for x in curate_tv(fresh.values())}
        else:
            from cine_catalog_store import curate_cine
            fresh={x["id"]:x for x in curate_cine(fresh.values())}
        # The tablet accepts at most 100 channel rows and 60 movie rows.
        fresh=dict(list(fresh.items())[:(100 if kind=="channels" else 60)])
        rejected=[{"id":r["id"],"reason":s} for r,(x,s) in zip(rows,results) if x is None]
        payload={"schema":1,"generated_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"status":"ready" if fresh else "no_compatible_sources","items":sorted(fresh.values(),key=lambda x:(str(x.get("series",x.get("title",""))).casefold(),int(x.get("season") or 0) if str(x.get("season") or 0).isdigit() else 0,int(x.get("episode") or 0) if str(x.get("episode") or 0).isdigit() else 0)),"rejected":rejected,"source_audit":SOURCE_AUDIT.get(kind,[]),"probe_count":len(rows)}
        temp=dest.with_suffix(".tmp");temp.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n");temp.replace(dest)
        print(kind,"approved or last known good",len(fresh),"rejected",len(rejected))
if __name__=="__main__":main()
