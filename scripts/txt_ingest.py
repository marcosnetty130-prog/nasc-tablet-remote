"""Bounded TXT intake. A URL is a candidate, never evidence of redistribution rights."""
import argparse,hashlib,json,os,re,time
from pathlib import Path
from urllib.parse import urlsplit,urljoin,unquote
FILES={"cine":"minhas_fontes_cine.txt","tv":"minhas_fontes_tv.txt"}
ROOT="https://raw.githubusercontent.com/marcosnetty130-prog/nasc-tablet-remote/main/"
MEDIA=(".mp4",".mkv",".m4v",".mov",".webm",".ts")
MAX_LINES=1000
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def hint(url):
    path=urlsplit(url).path.lower()
    if path.endswith(MEDIA):return "media"
    if path.endswith(".m3u8"):return "hls"
    if path.endswith(".m3u"):return "m3u"
    if path.endswith(".json"):return "json"
    return "page"
def parse_txt(raw,api):
    seen=set();out=[];bad=[]
    for no,line in enumerate(raw.decode("utf-8-sig").splitlines(),1):
        if no>MAX_LINES:raise ValueError("txt_line_limit")
        u=line.strip()
        if not u or u.startswith("#"):continue
        try:
            h=urlsplit(u).hostname
            api.public_url(u,[h])
        except Exception:bad.append({"line":no,"status":"invalid_public_https"});continue
        if u not in seen:
            seen.add(u);out.append((no,u))
    return out,bad
def rules(config,api):
    out=[]
    for src in config.get("sources",[])+config.get("txt_authorizations",[]):
        if not isinstance(src,dict) or src.get("enabled") is not True:continue
        if src.get("kind") not in FILES or src.get("authorization")!=("authorized_download" if src.get("kind")=="cine" else "authorized_stream"):continue
        if not api.ID.fullmatch(src.get("id","")) or not api.clean(src.get("rights_reference"),500):continue
        hosts=src.get("allowed_hosts")
        if not isinstance(hosts,list) or not 1<=len(hosts)<=12:continue
        if any(not isinstance(h,str) or not re.fullmatch(r"[a-z0-9.-]+",h) for h in hosts):continue
        if src.get("language")!="pt-BR":continue
        try:api.public_url(src["url"],hosts)
        except Exception:continue
        out.append(src)
    return out
def source_for(url,kind,approved,api):
    for src in approved:
        if src["kind"]!=kind:continue
        if url==src["url"]:return src
        # Explicit opt-in for other URLs on approved origins. Never infer permission from domain alone.
        if src.get("allow_txt_urls_on_hosts") is True:
            try:api.public_url(url,src["allowed_hosts"]);return src
            except ValueError:pass
    return None
def display_name(url):
    p=urlsplit(url)
    return (unquote(Path(p.path).stem).replace("_"," ").replace("-"," ").strip() or p.hostname or "Media")[:180]
def direct(url,meta=None,media_type=None):
    meta=meta or {}
    return dict(meta,title=meta.get("title") or display_name(url),variants=[{"url":url,"language":meta.get("language"),"height":meta.get("height"),"type":media_type}])
def m3u_rows(raw,page):
    lines=raw.decode("utf-8-sig").splitlines()
    if any(x.startswith("#EXT-X-") for x in lines):
        yield direct(page,media_type="hls");return
    meta={}
    for line in lines:
        line=line.strip()
        if line.startswith("#EXTINF:"):
            attrs=dict(re.findall(r'([\w-]+)="([^"]*)"',line))
            title=re.split(r',(?=(?:[^"]*"[^"]*")*[^"]*$)',line,maxsplit=1)[-1]
            meta={"title":title,"poster":attrs.get("tvg-logo"),"category":attrs.get("group-title"),"tvg_id":attrs.get("tvg-id"),"language":attrs.get("tvg-language")}
        elif line and not line.startswith("#"):
            yield direct(urljoin(page,line),meta);meta={}
def normalized_rows(raw,typ,page,api):
    if raw.lstrip().startswith(b"#EXTM3U") or typ in ("application/vnd.apple.mpegurl","application/x-mpegurl","audio/x-mpegurl"):
        yield from m3u_rows(raw,page);return
    def json_rows(obj,depth=0):
        if depth>5:return
        if isinstance(obj,list):
            for x in obj[:100]:yield from json_rows(x,depth+1)
        elif isinstance(obj,dict):
            if any(k in obj for k in ("variants","files","url","stream_url","contentUrl","encoding")):yield obj
            else:
                for k in ("items","videos","channels","entries","results","data","@graph"):
                    if k in obj:yield from json_rows(obj[k],depth+1)
    is_json=typ=="application/json" or raw.lstrip().startswith((b"{",b"["))
    for row in (json_rows(json.loads(raw)) if is_json else api.item_rows(raw,typ,page,{})):
        if not isinstance(row,dict):continue
        row=dict(row)
        if not row.get("variants") and not row.get("files") and isinstance(row.get("encoding"),(list,dict)):
            row["variants"]=row["encoding"] if isinstance(row["encoding"],list) else [row["encoding"]]
        if not row.get("variants") and not row.get("files"):
            url=row.get("url") or row.get("stream_url") or row.get("contentUrl")
            if isinstance(url,str):row["variants"]=[{"url":url,"language":row.get("language")}]
        vals=row.get("variants") or row.get("files")
        if isinstance(vals,list):row["variants"]=[{"url":x} if isinstance(x,str) else x for x in vals[:30]]
        yield row
def resolve_archive(url,src,api):
    """Metadata-only named extractor; no generic crawling, cookies, login, or DRM bypass."""
    import subprocess
    u=urlsplit(url)
    if u.hostname!="archive.org" or not re.fullmatch(r"/details/[A-Za-z0-9._-]{1,120}/?",u.path):return []
    api.public_url(url,src["allowed_hosts"])
    # Verify the public endpoint using the same pinned policy before invoking the fixed extractor.
    c,_=api.connection(url,src["allowed_hosts"]);c.close()
    p=subprocess.run(["yt-dlp","--ignore-config","--no-cookies","--no-cache-dir","--no-playlist","--no-warnings","--socket-timeout","5","--retries","0","--extractor-retries","0","--use-extractors","archive.org","--skip-download","--dump-single-json",url],capture_output=True,timeout=22)
    if p.returncode or len(p.stdout)>4*1024**2:return []
    d=json.loads(p.stdout)
    if d.get("extractor")!="archive.org" or d.get("_type") in ("playlist","multi_video"):return []
    variants=[]
    for f in d.get("formats",[])[:100]:
        if not isinstance(f,dict) or f.get("has_drm"):continue
        v=f.get("url","")
        try:api.public_url(v,src["allowed_hosts"])
        except (ValueError,TypeError):continue
        if hint(v)!="media":continue
        if f.get("vcodec")=="none" or f.get("acodec")=="none":continue
        variants.append({"url":v,"height":f.get("height"),"codec":f.get("vcodec"),"language":f.get("language"),"bytes":f.get("filesize")})
    if not variants:return []
    return [{"title":d.get("title"),"description":d.get("description"),"language":d.get("language"),"year":str(d.get("release_date") or d.get("upload_date") or "")[:4],"variants":variants}]
def resolve(url,src,api):
    hosts=src["allowed_hosts"];api.public_url(url,hosts)
    if src["kind"]=="cine" and urlsplit(url).hostname=="archive.org":
        try:
            rows=resolve_archive(url,src,api)
            if rows:return rows,url
        except Exception:pass
    if hint(url)=="media":return [direct(url,media_type="media")],url
    # HEAD can detect extensionless direct media without loading a movie into memory.
    if hint(url)=="page":
        c,u=api.connection(url,hosts)
        try:
            c.request("HEAD",u.path or "/",headers={"User-Agent":"NASC-Authorized-Ingest/1","Accept-Encoding":"identity"})
            r=c.getresponse();ct=(r.getheader("Content-Type") or "").lower().split(";")[0]
            if r.status==200 and ct in ("video/mp4","video/x-matroska","video/webm","video/quicktime"):
                return [direct(url,media_type="media")],url
        finally:c.close()
    raw,typ,page=api.get(url,hosts,api.MAX_CONFIG)
    return list(normalized_rows(raw,typ,page,api))[:100],page
def cine_plan(row,src,page,api):
    row=dict(row);vals=row.get("variants") or row.get("files") or []
    if not isinstance(vals,list):return None
    candidates=[]
    for x in vals[:30]:
        if not isinstance(x,dict):continue
        url=urljoin(page,str(x.get("url") or x.get("contentUrl") or ""))
        try:api.public_url(url,src["allowed_hosts"])
        except (ValueError,TypeError):continue
        if hint(url)=="hls" or x.get("type")=="hls":
            candidates.append({"url":url,"height_hint":0,"size_hint":0,"language_hint":api.normlang(x.get("language")),"rank":(3,url),"hls":True})
        elif hint(url)=="media" or x.get("type")=="media":
            c=api.candidate(x,page,src["allowed_hosts"])
            if not c and x.get("type")=="media" and hint(url)=="page":c={"url":url,"height_hint":0,"size_hint":0,"language_hint":"","rank":(2,url)}
            if c:c["rank"]=(0,)+c["rank"];candidates.append(c)
    if not candidates:return None
    title=api.clean(row.get("title") or row.get("name") or display_name(candidates[0]["url"]))
    lang=api.normlang(row.get("language") or row.get("audio_language"))
    explicit=lang in api.PT and bool(row.get("language_evidence") or row.get("language"))
    # Only a Portuguese audio tag can admit a bare URL unless item-specific evidence exists.
    item=dict(id="custom_"+digest(src["id"]+"|"+candidates[0]["url"])[:20],source_id=src["id"],title=title,description=api.clean(row.get("description"),800),year=api.integer(str(row.get("year") or "")[:4]),genres=[],poster="",language="pt-br",language_evidence=api.clean(row.get("language_evidence"),300) if explicit else "Portuguese audio tag required",require_tagged_audio=not explicit,rights_reference=src["rights_reference"],work_type="film",candidates=sorted(candidates,key=lambda c:c["rank"]))
    if row.get("series") and type(row.get("season")) is int and type(row.get("episode")) is int:
        item.update(work_type="episode",series=api.clean(row["series"]),season=row["season"],episode=row["episode"])
    return item
def hls_download(url,hosts,limit,dst,api,progress=None):
    """Finite clear MPEG-TS VOD only; no keys, DRM, remote FFmpeg protocols or arbitrary redirects."""
    started=time.monotonic()
    for _ in range(3):
        raw,_,page=api.get(url,hosts,api.MAX_CONFIG)
        lines=[x.strip() for x in raw.decode("utf-8-sig").splitlines() if x.strip()]
        if not lines or lines[0]!="#EXTM3U":raise ValueError("hls_manifest")
        if any(x.startswith(("#EXT-X-SESSION-KEY","#EXT-X-MAP","#EXT-X-BYTERANGE","#EXT-X-DISCONTINUITY","#EXT-X-MEDIA:")) or (x.startswith("#EXT-X-KEY:") and x!="#EXT-X-KEY:METHOD=NONE") for x in lines):raise ValueError("hls_requires_review")
        variants=[]
        for i,line in enumerate(lines[:-1]):
            if line.startswith("#EXT-X-STREAM-INF:") and not lines[i+1].startswith("#"):
                m=re.search(r"RESOLUTION=\d+x(\d+)",line);h=int(m[1]) if m else 0
                b=re.search(r"BANDWIDTH=(\d+)",line)
                variants.append((0 if 0<h<=480 else 1,int(b[1]) if b else 999999999,urljoin(page,lines[i+1])))
        if variants:
            url=min(variants)[2];api.public_url(url,hosts);continue
        if "#EXT-X-ENDLIST" not in lines:raise ValueError("live_hls_not_cinema")
        seg=[urljoin(page,x) for x in lines if not x.startswith("#")]
        if not 1<=len(seg)<=2500:raise ValueError("segment_count")
        total=0;sha=hashlib.sha256()
        with dst.open("wb") as f:
            for u in seg:
                if time.monotonic()-started>900:raise TimeoutError("hls_deadline")
                api.public_url(u,hosts)
                b,_,_=api.get(u,hosts,min(8*1024**2,limit-total))
                if len(b)<188 or b[0]!=0x47 or len(b)%188:raise ValueError("non_ts_segment")
                total+=len(b)
                if total>limit:raise ValueError("storage_limit")
                if progress:progress(total)
                sha.update(b);f.write(b)
            f.flush();os.fsync(f.fileno())
        return {"bytes":total,"sha256":sha.hexdigest()},"video/mp2t",page
    raise ValueError("hls_master_depth")
def tv_row(row,src,page,api,cfg,existing):
    import lazy_catalog as lc
    vals=row.get("variants") or row.get("files") or []
    if not isinstance(vals,list):return None
    urls=[]
    for x in vals[:30]:
        if not isinstance(x,dict):continue
        u=urljoin(page,str(x.get("url") or x.get("contentUrl") or ""))
        try:
            api.public_url(u,src["allowed_hosts"])
            if hint(u) not in ("media","hls") and x.get("type") not in ("media","hls"):continue
            if not lc.permitted(u,lc.publisher_domains(cfg)):continue
            c,_=api.connection(u,src["allowed_hosts"]);c.close()
            urls.append(u)
        except Exception:continue
    if not urls:return None
    for old in existing:
        if old.get("kind")=="tv" and set(old.get("urls",[]))&set(urls):return old
    # Existing live bridge only trusts its reviewed publisher domains, not arbitrary TXT hosts.
    return dict(id="tv_"+digest(urls[0])[:20],kind="tv",source_id="iptv_org_br",country="BR",language="pt-BR",language_evidence="",title=api.clean(row.get("title") or display_name(urls[0])),category=api.clean(row.get("category") or "TV Aberta"),logo="",resolver="tv",urls=urls,state="metadata_only",authorization="official_publisher_candidate",rights_reference=src["rights_reference"])
def run(base,config,api,promote=False,conversion_done=False,raw_files=None):
    import batch_validate_catalog as v
    approved=rules(config,api);report=[];eligible=[]
    existing=v.read(base/"catalog_index.json",{"items":[]})["items"]
    cfg=v.read(base/"catalog_sources.json",{"sources":[]})
    for kind,name in FILES.items():
        try:
            raw=raw_files[kind] if raw_files is not None else api.get(ROOT+name,["raw.githubusercontent.com"],api.MAX_CONFIG)[0]
            entries,bad=parse_txt(raw,api)
            report.extend(dict(x,kind=kind) for x in bad)
            for no,u in entries:
                src=source_for(u,kind,approved,api)
                # Revalidate an exact already-reviewed official TV stream without adding a new trust domain.
                known=next((x for x in existing if kind=="tv" and x.get("kind")=="tv" and u in x.get("urls",[]) and x.get("authorization")=="official_publisher_candidate"),None)
                row={"kind":kind,"line":no,"url_sha256":digest(u),"type_hint":hint(u),"status":"queued" if src or known else "awaiting_rights_review"}
                report.append(row)
                if src or known:eligible.append((row,u,src,known))
        except Exception as e:report.append({"kind":kind,"status":"file_error","reason":type(e).__name__})
    state=base/"catalog/txt_ingest_rotation.json"
    saved=v.read(state,{"offset":0,"cursors":{}});offset=int(saved.get("offset",0));cursors=saved.get("cursors",{})
    if eligible:
        offset%=len(eligible);selected=(eligible[offset:]+eligible[:offset])[:6]
    else:selected=[]
    converted=conversion_done;tv_checked=0;cine_attempts=0
    for rec,url,src,known in selected:
        try:
            if known:
                rows=[known];page=url
            else:rows,page=resolve(url,src,api)
            rec["candidates"]=0;rec["status"]="resolved"
            if rows:
                k=rec["kind"]+":"+rec["url_sha256"];start=int(cursors.get(k,0))%len(rows)
                rows=rows[start:]+rows[:start];cursors[k]=(start+1)%len(rows)
            for row in rows[:100]:
                if rec["kind"]=="tv":
                    r=known or tv_row(row,src,page,api,cfg,existing)
                    if not r:continue
                    rec["candidates"]+=1
                    if promote and tv_checked<3:
                        tv_checked+=1;rr,proof=v.check(r,cfg);count=v.apply(base,cfg,[(rr,proof)])
                        rec["status"]="promoted" if count else "probe_rejected"
                else:
                    item=cine_plan(row,src,page,api)
                    if not item:continue
                    rec["candidates"]+=1
                    if promote and not converted and cine_attempts<1:
                        from custom_promotion import local_receipt
                        check={"id":item["id"],"authorization":"authorized_download","resolver":"custom_cache","language":"pt-BR","custom_source_id":src["id"]}
                        if local_receipt(base,check):rec["status"]="already_promoted";continue
                        cine_attempts+=1
                        result=api.stage_one(item,src,base,True,True)
                        if result:converted=True;rec["status"]="promoted"
                        else:rec["status"]="not_promoted"
            if rec["candidates"]==0:rec["status"]="no_supported_media"
        except Exception as e:rec.update(status="rejected",reason=type(e).__name__)
    api.atomic(state,{"offset":offset+len(selected),"cursors":{k:v for k,v in cursors.items() if k in {r["kind"]+":"+r.get("url_sha256","") for r in report}}})
    api.atomic(base/"catalog/txt_ingest_receipt.json",{"schema":1,"checked_at":time.time(),"entries":report,"eligible":len(eligible),"conversion_done":converted,"tv_probes":tv_checked})
    print("TXT_INTAKE",len(report),"eligible",len(eligible),"processed",len(selected),"tv_probes",tv_checked,flush=True)
    return report
