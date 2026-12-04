#!/usr/bin/env python3
"""Authorized public HTTPS movie download intake. No credentials, DRM bypass, torrents or arbitrary crawling.
The default mode fetches the configured manifest, ranks candidates and stages receipts only.
"""
import fcntl
import argparse, hashlib, http.client, ipaddress, json, os, re, shutil, socket, ssl, subprocess, tempfile, time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit
CONFIG="https://raw.githubusercontent.com/marcosnetty130-prog/nasc-tablet-remote/main/catalog/custom_sources.json"
BASE=Path.home()/"nasc-twist"
CAP=2*1024**3
RESERVE=4*1024**3
MAX_INPUT=900*1024**2
MAX_CONFIG=512*1024
MEDIA=(".mp4",".mkv",".m4v",".mov",".webm")
PT={"pt","pt-br","por","pob","portuguese","portugues","português"}
ID=re.compile(r"^[a-z0-9_-]{1,60}$")
def atomic(p,obj):
    p.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix=".nasc-",dir=p.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(obj,f,ensure_ascii=False,indent=2);f.flush();os.fsync(f.fileno())
        os.replace(tmp,p)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def clean(v,n=250):
    return re.sub(r"\s+"," ",str(v or "")).strip()[:n]
def normlang(v):
    return str(v or "").strip().lower().replace("_","-")
def public_url(value,hosts):
    u=urlsplit(value)
    if u.scheme!="https" or u.username or u.password or u.fragment or u.query or u.port not in (None,443) or not u.hostname:
        raise ValueError("https_public_url_required")
    h=u.hostname.lower().rstrip(".")
    if h not in hosts or not re.fullmatch(r"[a-z0-9.-]+",h):raise ValueError("host_not_allowed")
    if any(c.isspace() or ord(c)<32 for c in value):raise ValueError("invalid_url")
    return u,h
class Pinned(http.client.HTTPSConnection):
    def __init__(self,host,ip,timeout=10):
        super().__init__(host,443,timeout=timeout,context=ssl.create_default_context())
        self.ip=ip
    def connect(self):
        sock=socket.create_connection((self.ip,443),self.timeout)
        try:self.sock=self._context.wrap_socket(sock,server_hostname=self.host)
        except Exception:sock.close();raise
def connection(url,hosts):
    u,h=public_url(url,hosts)
    ips=list(dict.fromkeys(x[4][0] for x in socket.getaddrinfo(h,443,type=socket.SOCK_STREAM)))
    if not ips or any(not ipaddress.ip_address(ip).is_global for ip in ips):raise ValueError("non_public_dns")
    for ip in ips:
        c=Pinned(h,ip)
        try:c.connect();return c,u
        except OSError:c.close()
    raise OSError("connection_failed")
def get(url,hosts,limit,dst=None,deadline=20,progress=None):
    started=time.monotonic()
    for _ in range(4):
        c,u=connection(url,hosts)
        try:
            c.request("GET",urlunsplit(("","",u.path or "/","","")),headers={"User-Agent":"NASC-Authorized-Ingest/1","Accept-Encoding":"identity"})
            r=c.getresponse()
            if r.status in (301,302,303,307,308):
                target=r.getheader("Location")
                if not target:raise ValueError("redirect_missing")
                url=urljoin(url,target);public_url(url,hosts);continue
            if r.status!=200:raise ValueError("http_"+str(r.status))
            length=r.getheader("Content-Length")
            if length and (not length.isdigit() or int(length)>limit):raise ValueError("size_limit")
            typ=(r.getheader("Content-Type") or "").lower().split(";")[0]
            if dst and typ not in ("video/mp4","video/x-matroska","video/webm","video/quicktime","application/octet-stream","binary/octet-stream"):
                raise ValueError("not_video_content_type")
            count=0;parts=[];digest=hashlib.sha256()
            f=dst.open("wb") if dst else None
            try:
                while True:
                    if time.monotonic()-started>deadline:raise TimeoutError("download_deadline")
                    b=r.read(min(65536,limit-count+1))
                    if not b:break
                    count+=len(b)
                    if count>limit:raise ValueError("size_limit")
                    if progress:progress(count)
                    digest.update(b)
                    if f:f.write(b)
                    else:parts.append(b)
                if length and count!=int(length):raise ValueError("incomplete_download")
                if f:f.flush();os.fsync(f.fileno())
            finally:
                if f:f.close()
            return (b"".join(parts) if not dst else {"bytes":count,"sha256":digest.hexdigest()}),typ,url
        finally:c.close()
    raise ValueError("redirect_limit")
def validate_config(d):
    if not isinstance(d,dict) or d.get("schema")!=1 or not isinstance(d.get("sources"),list) or len(d["sources"])>20:raise ValueError("schema")
    out=[]
    for src in d["sources"]:
        if not isinstance(src,dict):raise ValueError("source_type")
        if not src.get("enabled"):continue
        ident=src.get("id","")
        if not ID.fullmatch(ident) or src.get("kind")!="cine" or src.get("authorization")!="authorized_download" or not clean(src.get("rights_reference"),500):
            raise ValueError("authorization_or_source_id")
        hosts=src.get("allowed_hosts",[])
        if not isinstance(hosts,list) or not 1<=len(hosts)<=12 or any(not isinstance(x,str) or not re.fullmatch(r"[a-z0-9.-]+",x) for x in hosts):raise ValueError("allowed_hosts")
        if src.get("language")!="pt-BR":raise ValueError("language_required")
        public_url(src["url"],hosts)
        out.append(src)
    return out
class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.meta={};self.links=[];self.ld=[];self.inside=False;self.raw=[]
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=="meta":
            k=a.get("property") or a.get("name")
            if k and a.get("content"):self.meta[k.lower()]=a["content"]
        if tag in ("a","source","video"):
            u=a.get("href") or a.get("src")
            if u and len(self.links)<30:self.links.append({"url":u,"label":a.get("title","") or a.get("download",""),"height":a.get("data-height"),"language":a.get("data-language")})
        if tag=="script" and a.get("type","").lower()=="application/ld+json":
            self.inside=True;self.raw=[]
    def handle_data(self,data):
        if self.inside and sum(map(len,self.raw))<MAX_CONFIG:self.raw.append(data)
    def handle_endtag(self,tag):
        if tag=="script" and self.inside:
            self.inside=False
            try:self.ld.append(json.loads("".join(self.raw)))
            except ValueError:pass
def entries(obj):
    if isinstance(obj,list):
        for x in obj[:100]:
            if isinstance(x,dict):yield x
    elif isinstance(obj,dict):
        if isinstance(obj.get("items"),list):yield from entries(obj["items"])
        elif isinstance(obj.get("@graph"),list):yield from entries(obj["@graph"])
        else:yield obj
def item_rows(raw,typ,page,src):
    if typ=="application/json" or raw.lstrip().startswith((b"{",b"[")):
        yield from entries(json.loads(raw));return
    p=Page();p.feed(raw.decode("utf-8",errors="replace"))
    for item in p.ld:
        for x in entries(item):
            t=x.get("@type")
            if t not in ("Movie","VideoObject","TVEpisode"):continue
            v=x.get("encoding") or []
            if isinstance(v,dict):v=[v]
            if x.get("contentUrl"):v=list(v)+[{"url":x["contentUrl"],"language":x.get("inLanguage")}]
            if v:
                yield {"title":x.get("name"),"description":x.get("description"),"poster":x.get("thumbnailUrl") or x.get("image"),"year":str(x.get("datePublished") or "")[:4],"genres":x.get("genre"),"language":x.get("inLanguage"),"variants":v}
                return
    yield {"title":p.meta.get("og:title"),"description":p.meta.get("og:description"),"poster":p.meta.get("og:image"),"language":p.meta.get("og:locale"),"variants":p.links}
def integer(x):
    try:return max(0,int(x))
    except (TypeError,ValueError):return 0
def candidate(x,page,hosts):
    if not isinstance(x,dict):return None
    u=urljoin(page,str(x.get("url") or x.get("contentUrl") or ""))
    try:parsed,_=public_url(u,hosts)
    except (ValueError,TypeError):return None
    if not parsed.path.lower().endswith(MEDIA):return None
    lang=normlang(x.get("language") or x.get("inLanguage") or x.get("audio_language"))
    if lang and lang not in PT and lang!="und":return None
    height=integer(x.get("height"));label=clean(x.get("label"),120)
    if not height:
        match=re.search(r"(?<!\d)(360|480|540|576|720|1080|2160)p(?!\w)",label+" "+parsed.path,re.I)
        height=int(match.group(1)) if match else 0
    size=integer(x.get("bytes") or x.get("filesize"))
    if size>MAX_INPUT or height>1080:return None
    codec=clean(x.get("codec") or x.get("video_codec"),40).lower()
    container=Path(parsed.path).suffix.lower()
    # Metadata ranks only; a local ffprobe is mandatory before any promotion.
    quality=0 if height in (360,480) else 1 if height and height<=720 else 2 if not height else 3
    rank=(0 if lang in PT else 1,quality,0 if codec in ("h264","avc","avc1") else 1,0 if container==".mp4" else 1,size or MAX_INPUT+1,u)
    return {"url":u,"height_hint":height,"size_hint":size,"language_hint":lang,"rank":rank}
def plan(row,src,page):
    title=clean(row.get("title") or row.get("name"))
    if not title:return None
    lang=normlang(row.get("language") or row.get("inLanguage") or row.get("audio_language"))
    # A configured source's language does not establish each item's language.
    evidence=clean(row.get("language_evidence"),300)
    if lang not in PT and not evidence:return None
    vals=row.get("variants") or row.get("files") or []
    if not isinstance(vals,list):return None
    seen={}
    for x in vals[:30]:
        c=candidate(x,page,src["allowed_hosts"])
        if c:seen.setdefault(c["url"],c)
    if not seen:return None
    year=integer(str(row.get("year") or "")[:4]);genres=row.get("genres") or row.get("genre") or []
    if isinstance(genres,str):genres=[genres]
    if not isinstance(genres,list):genres=[]
    poster=row.get("poster") or row.get("image") or ""
    if isinstance(poster,list):poster=poster[0] if poster else ""
    if not isinstance(poster,str):poster=""
    poster=urljoin(page,poster) if poster else ""
    if poster:
        try:public_url(poster,src["allowed_hosts"])
        except ValueError:poster=""
    identity=src["id"]+"|"+title.casefold()+"|"+str(year)
    return {"work_type":"film","id":"custom_"+hashlib.sha256(identity.encode()).hexdigest()[:20],"source_id":src["id"],"title":title,"description":clean(row.get("description"),800),"year":year,"genres":[clean(x,80) for x in genres[:12]],"poster":poster,"language":lang,"language_evidence":evidence or ("source_item_language:"+lang),"rights_reference":clean(src["rights_reference"],500),"candidates":sorted(seen.values(),key=lambda x:x["rank"])}
def probe(path,item):
    p=subprocess.run(["ffprobe","-v","error","-protocol_whitelist","file","-show_streams","-show_format","-of","json",str(path)],capture_output=True,timeout=20)
    if p.returncode or p.stderr:raise ValueError("ffprobe_error")
    d=json.loads(p.stdout);v=next((x for x in d["streams"] if x.get("codec_type")=="video" and not x.get("disposition",{}).get("attached_pic")),None)
    aud=[x for x in d["streams"] if x.get("codec_type")=="audio"]
    a=next((x for x in aud if normlang(x.get("tags",{}).get("language")) in PT),None)
    if a is None and not item.get("require_tagged_audio") and len(aud)==1 and normlang(aud[0].get("tags",{}).get("language")) in ("","und") and item["language"] in PT:a=aud[0]
    if not v or not a:raise ValueError("missing_pt_audio_or_video")
    dur=float(d["format"].get("duration",0))
    if not (900 if item.get("work_type")=="episode" else 3000)<=dur<=21600:raise ValueError("duration")
    sample=subprocess.run(["ffmpeg","-nostdin","-v","error","-xerror","-protocol_whitelist","file","-i",str(path),"-map","0:"+str(v["index"]),"-map","0:"+str(a["index"]),"-t","3","-f","null","-"],capture_output=True,timeout=30)
    if sample.returncode:raise ValueError("decode_sample")
    return {"video_index":v["index"],"audio_index":a["index"],"duration":dur,"video":v.get("codec_name"),"audio":a.get("codec_name"),"height":v.get("height"),"audio_language":normlang(a.get("tags",{}).get("language")) or "und","sample_decoded":True}
def encode(input_path,output_path,q,budget):
    """Convert one verified audio track, letterbox without cropping, and reject truncated output."""
    cmd=["ffmpeg","-nostdin","-v","error","-xerror","-y","-threads","1","-filter_threads","1","-protocol_whitelist","file","-i",str(input_path),"-map","0:"+str(q["video_index"]),"-map","0:"+str(q["audio_index"]),"-sn","-dn","-vf","scale=854:480:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=854:480:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=24","-c:v","libx264","-profile:v","baseline","-level:v","3.0","-pix_fmt","yuv420p","-preset","ultrafast","-threads","1","-b:v","650k","-maxrate","850k","-bufsize","1500k","-c:a","aac","-profile:a","aac_low","-ar","44100","-ac","2","-b:a","96k","-movflags","+faststart","-fs",str(budget),str(output_path)]
    proc=subprocess.run(cmd,capture_output=True,timeout=3*3600)
    if proc.returncode:raise ValueError("encode_failed")
    r=subprocess.run(["ffprobe","-v","error","-protocol_whitelist","file","-show_streams","-show_format","-of","json",str(output_path)],capture_output=True,timeout=20)
    if r.returncode or r.stderr:raise ValueError("output_probe")
    d=json.loads(r.stdout);v=next(x for x in d["streams"] if x["codec_type"]=="video");a=next(x for x in d["streams"] if x["codec_type"]=="audio")
    duration=float(d["format"]["duration"])
    if not (v["codec_name"]=="h264" and str(v.get("profile")) in ("Constrained Baseline","Baseline","578") and v["level"]<=30 and v["pix_fmt"]=="yuv420p" and (v["width"],v["height"])==(854,480) and a["codec_name"]=="aac" and str(a.get("profile")) in ("LC","1") and a["sample_rate"]=="44100" and a["channels"]==2 and abs(duration-q["duration"])<=max(1.0,q["duration"]*.01)):
        raise ValueError("output_profile_or_duration")
    t=subprocess.run(["ffmpeg","-nostdin","-v","error","-xerror","-protocol_whitelist","file","-i",str(output_path),"-t","3","-f","null","-"],capture_output=True,timeout=30)
    if t.returncode:raise ValueError("output_decode")
    return {"duration":duration,"bytes":output_path.stat().st_size,"profile":"H.264 Constrained Baseline L3.0 / AAC-LC 44100 stereo","width":854,"height":480,"sample_decoded":True}
def used(root):
    return sum(p.stat().st_size for p in root.glob("*.mp4") if p.is_file())
def _stage_one(item,src,base,convert=False):
    # Intentionally stage-only: no catalog or source_ledger mutation until the actual site adapter is reviewed.
    root=base/"cache/everest_preconvert";root.mkdir(parents=True,exist_ok=True,mode=0o700)
    stage=base/"catalog/custom_ingest";stage.mkdir(parents=True,exist_ok=True,mode=0o700)
    if convert and (root/(item["id"]+".staged.mp4")).is_file():return None
    if convert and list(root.glob("*.part.mp4")):return None
    for c in item["candidates"][:3]:
        try:
            budget=min(MAX_INPUT,CAP-used(root),shutil.disk_usage(root).free-RESERVE)
            if budget<64*1024**2:raise ValueError("storage_limit")
            with tempfile.TemporaryDirectory(prefix="custom-",dir=root) as td:
                p=Path(td)/"input.media"
                def progress(n):
                    if used(root)+n>CAP or shutil.disk_usage(root).free<RESERVE:raise ValueError("storage_limit")
                if c.get("hls"):
                    from txt_ingest import hls_download
                    import sys
                    receipt,_,_=hls_download(c["url"],src["allowed_hosts"],budget,p,sys.modules[__name__],progress)
                else:receipt,_,_=get(c["url"],src["allowed_hosts"],budget,p,deadline=900,progress=progress)
                q=probe(p,item)
                # Keep only a receipt. The site-specific integration must explicitly select/convert the verified file.
                result={"id":item["id"],"source_id":src["id"],"selected_url_sha256":hashlib.sha256(c["url"].encode()).hexdigest(),"download":receipt,"probe":q,"checked_at":time.time(),"promoted":False}
                if convert:
                    # This manual staging mode must run only while the normal preconversion worker is idle.
                    # Both input and output must fit in the existing 2 GiB storage budget.
                    reserve=min(CAP-used(root)-p.stat().st_size,shutil.disk_usage(root).free-RESERVE)
                    if reserve<64*1024**2:raise ValueError("conversion_budget")
                    out=Path(td)/"converted.mp4"
                    result["converted"]=encode(p,out,q,reserve)
                    final=root/(item["id"]+".staged.mp4")
                    if used(root)+out.stat().st_size>CAP or shutil.disk_usage(root).free<RESERVE:raise ValueError("storage_limit")
                    os.replace(out,final)
                atomic(stage/(item["id"]+".json"),result)
                return result
        except Exception as e:
            print("CUSTOM_CANDIDATE_REJECTED",item["id"],type(e).__name__,flush=True)
    return None
def stage_one(item,src,base,convert=False,promotion=False):
    root=base/"cache/everest_preconvert";root.mkdir(parents=True,exist_ok=True,mode=0o700)
    with (root/".preconvert.lock").open("a") as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return None
        if promotion:
            from custom_promotion import promote,local_receipt,read
            row={"id":item["id"],"authorization":"authorized_download","resolver":"custom_cache","language":"pt-BR","custom_source_id":src["id"]}
            if local_receipt(base,row):return None
            staged=root/(item["id"]+".staged.mp4")
            receipt=base/"catalog/custom_ingest"/(item["id"]+".json")
            result=read(receipt) if staged.is_file() else _stage_one(item,src,base,True)
            if result and staged.is_file():
                promote(base,item,src,staged,result)
                print("CUSTOM_PROMOTION_PASS",item["id"],flush=True)
                return result
            return None
        return _stage_one(item,src,base,convert)
def main():
    p=argparse.ArgumentParser();p.add_argument("--base",type=Path,default=BASE);p.add_argument("--config-file",type=Path);p.add_argument("--probe-one",action="store_true");p.add_argument("--convert-one",action="store_true");p.add_argument("--promote",action="store_true");a=p.parse_args()
    os.umask(0o077);raw=a.config_file.read_bytes() if a.config_file else get(CONFIG,["raw.githubusercontent.com"],MAX_CONFIG)[0]
    if len(raw)>MAX_CONFIG:raise ValueError("config_size")
    config=json.loads(raw);sources=validate_config(config);plans=[];promoted=False
    for src in sources:
        try:
            raw,typ,page=get(src["url"],src["allowed_hosts"],MAX_CONFIG)
            for row in item_rows(raw,typ,page,src):
                item=plan(row,src,page)
                if not item:continue
                if a.promote and not promoted:promoted=bool(stage_one(item,src,a.base,True,True))
                elif a.probe_one or a.convert_one:stage_one(item,src,a.base,a.convert_one)
                plans.append({k:v for k,v in item.items() if k!="candidates"}|{"candidate_count":len(item["candidates"]),"candidate_hints":[{k:c[k] for k in ("height_hint","size_hint","language_hint")} for c in item["candidates"]]})
                if len(plans)>=100:break
                if a.probe_one or a.convert_one:break
        except Exception as e:print("CUSTOM_SOURCE_REJECTED",src["id"],type(e).__name__,flush=True)
    atomic(a.base/"catalog/custom_ingest_plan.json",{"schema":1,"checked_at":time.time(),"enabled_sources":len(sources),"plans":plans,"promotion_enabled":a.promote})
    print("CUSTOM_PLAN_OK",len(sources),len(plans),flush=True)
    if a.config_file is None and not (a.probe_one or a.convert_one):
        import sys
        from txt_ingest import run as run_txt
        run_txt(a.base,config,sys.modules[__name__],a.promote,promoted)
if __name__=="__main__":main()
