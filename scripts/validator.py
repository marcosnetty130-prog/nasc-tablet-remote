"""Validate new public candidates with bounded FFprobe; publish monotonic indices."""
import argparse, concurrent.futures, json, math, re, subprocess, urllib.parse
from pathlib import Path
import cine_catalog_store as store
import source_translator as tr
import validate_catalog as net
from tablet_adapter import make_cine,make_tv

def hls(url,depth=0):
    if depth>3:raise ValueError("hls_depth")
    body,base=tr.fetch(url);lines=body.splitlines()
    if not body.lstrip().startswith("#EXTM3U"):raise ValueError("not_hls")
    if "#EXT-X-STREAM-INF" not in body:return base
    choices=[]
    for i,line in enumerate(lines[:-1]):
        if not line.startswith("#EXT-X-STREAM-INF:"):continue
        m=re.search(r"RESOLUTION=(\d+)x(\d+)",line)
        if not m:continue
        w,h=map(int,m.groups())
        if not (0<w<=854 and 0<h<=480):continue
        if "CODECS=" in line and not any(c in line.lower() for c in ("avc1.42","avc1.4d","avc3.42","avc3.4d")):continue
        child=next((x.strip() for x in lines[i+1:] if x.strip()),"")
        if child and not child.startswith("#"):
            u=urllib.parse.urljoin(base,child)
            if tr.direct(u,"tv"):choices.append((w*h,u))
    for _,u in sorted(choices):
        try:return hls(u,depth+1)
        except Exception:continue
    raise ValueError("no_compatible_variant")

def probe(row,kind):
    r=dict(row)
    try:
        original=r.get("url360") or r.get("origin_url") or r.get("url")
        if not tr.direct(original,kind):return None,"not_direct"
        if kind=="cine":
            u=urllib.parse.urlsplit(original)
            if u.hostname=="archive.org":
                # Read real Archive file metadata rather than guessing a filename.
                ident=urllib.parse.unquote(u.path.split("/")[2]);candidates=tr.archive_item(ident,original)
                meta=next((x for x in candidates if x["url"]==original),None)
                if meta is None:return None,"archive_metadata"
                r.update({k:v for k,v in meta.items() if k!="url"});r["source"]="archive_org";r["metadata_evidence"]="archive_item_language_license"
            else:
                # Explicit public reuse license or declared publisher rights, no player/DRM bypass.
                if not (tr.PUBLIC_LICENSE.fullmatch(str(r.get("license",""))) or str(r.get("rights_reference","")).startswith("https://")):return None,"rights_not_established"
                r["metadata_evidence"]="declared_public_source"
            year=re.search(r"\b(?:18|19|20)\d{2}\b",str(r.get("year") or r.get("title","")))
            if not year:return None,"year_missing"
            r["year"]=year.group();r["work_type"]="episode" if r.get("category")=="Séries" else "film"
            if r["work_type"]=="episode" and not (r.get("series") and type(r.get("season")) is int and type(r.get("episode")) is int and r["episode"]>0):return None,"series_hierarchy"
            r["category"]="Séries" if r["work_type"]=="episode" else "Filmes"
            poster=r.get("poster_origin") or r.get("poster")
            r.update(net.check_poster(poster));r["poster"]=poster;r["poster_origin"]=poster
            url=net.safe(original)
        else:
            try:url=hls(net.safe(original))
            except ValueError:return None,"live_bridge_required"
        data=json.loads(subprocess.run(["ffprobe","-v","error","-protocol_whitelist","http,https,tcp,tls,crypto","-rw_timeout","5000000","-analyzeduration","2500000","-probesize","524288","-show_streams","-show_format","-of","json",url],capture_output=True,text=True,check=True,timeout=10).stdout)
        v=next(x for x in data["streams"] if x.get("codec_type")=="video");a=next(x for x in data["streams"] if x.get("codec_type")=="audio")
        lang=a.get("tags",{}).get("language","und")
        if not store.portuguese(lang):
            if str(lang).lower() not in ("","und","unknown"):return None,"audio_language_foreign"
            if kind=="cine" and r.get("metadata_evidence")=="archive_item_language_license" and store.portuguese(r.get("language")):r["language_evidence"]="archive_metadata_only";lang="por"
            elif kind=="tv" and r.get("source_id")=="tv_por_oficial":r["language_evidence"]="iptv_org_portuguese_directory";lang="por"
            else:return None,"audio_language_unconfirmed"
        else:r["language_evidence"]="audio_stream_tag"
        if kind=="cine" and not urllib.parse.urlsplit(original).path.lower().endswith(".mp4"):return None,"container"
        if v.get("codec_name")!="h264" or v.get("profile") not in ("Baseline","Constrained Baseline","Main") or v.get("pix_fmt")!="yuv420p" or not (0<v.get("width",0)<=854 and 0<v.get("height",0)<=480) or a.get("codec_name") not in (("aac",) if kind=="tv" else ("aac","mp3")):return None,"codec"
        if kind=="cine":
            duration=float(data.get("format",{}).get("duration",0))
            if not math.isfinite(duration) or duration<(900 if r["category"]=="Séries" else 3000):return None,"duration"
            r.update(duration=duration,origin_url=url,url360=url,stream_url=url)
        else:r.update(url=original,selected_url=url,url360=url)
        q=subprocess.run(["ffmpeg","-nostdin","-v","info","-protocol_whitelist","http,https,tcp,tls,crypto","-rw_timeout","5000000","-i",url,"-t","3","-f","null","-"],capture_output=True,text=True,timeout=12,check=True)
        if not re.search(r"frame=\s*[1-9]\d*",q.stderr):return None,"no_frames"
        r.update(video_codec="h264",profile=v["profile"],audio_codec=a["codec_name"],audio_language=lang,width=v["width"],height=v["height"],validation="runner_probe",direct_stream=True)
        return r,"ok"
    except Exception as e:return None,type(e).__name__

def run():
    candidates=store.load("translated_candidates.json")["items"]
    pending={x["id"]:x for x in store.load("transcode_pending.json")["items"]}
    candidates=list({x["id"]:x for x in list(pending.values())+candidates}.values())
    previous=store.load("translator_state_validated.json")["items"]
    done={x["id"]:x for x in previous}
    known={x["id"] for name in ("cine_catalog_full.json","channels_validated.json") for x in store.load(name)["items"]}
    queue=[r for r in candidates if r["id"] not in known]
    queue.sort(key=lambda r:done.get(r["id"],{}).get("attempts",0))
    # Separate budgets so a large TV playlist cannot starve cinema.
    batch=[r for r in queue if r.get("kind")=="tv"][:100]+[r for r in queue if r.get("kind")=="cine"][:70]
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:results=list(pool.map(lambda r:probe(r,r["kind"]),batch))
    passed=[];audit=[]
    for r,(x,reason) in zip(batch,results):
        audit.append({"id":r["id"],"kind":r["kind"],"reason":reason})
        if x:
            passed.append(x);pending.pop(r["id"],None)
        elif reason in ("codec","container","live_bridge_required"):
            pending[r["id"]]=dict(r,pending_reason="live_bridge_required" if r.get("kind")=="tv" else reason)
        done[r["id"]]={"id":r["id"],"attempts":done.get(r["id"],{}).get("attempts",0)+1}
    store.write("translator_state_validated.json",{"schema":1,"items":list(done.values())[-5000:]})
    store.write("transcode_pending.json",{"schema":1,"items":[x for k,x in pending.items() if k not in known][-5000:]})
    store.write("translator_validated.json",{"schema":1,"items":passed,"audit":audit})
    print("VALIDATED_NEW",len(passed),"TESTED",len(batch),flush=True)

def publish(path):
    incoming=store.load(path)["items"]
    master=store.load("cine_catalog_full.json");legacy=store.load("cine_catalog.json");tv=store.load("channels_validated.json")
    cine=[x for x in incoming if x.get("kind")=="cine"];channels=[x for x in incoming if x.get("kind")=="tv"]
    rows,window=make_cine(master,legacy,cine,[])
    tv_new=make_tv(tv,channels)
    # Never allow a failed or partial discovery to delete published records.
    if not {x["id"] for x in master["items"]}<={x["id"] for x in rows}:raise ValueError("cinema_shrink")
    if not {x["id"] for x in tv["items"]}<={x["id"] for x in tv_new["items"]}:raise ValueError("tv_shrink")
    lines=b"".join(store.encoded(x) for x in rows)
    if len(lines)>4*1024*1024 or any(len(store.encoded(x))>12000 for x in rows):raise ValueError("device_bound")
    if rows!=master["items"]:
        store.write("cine_catalog_full.json",store.payload(rows,"master_validated"));store.write("cine_catalog.json",store.payload(window,"legacy_device_window"))
        tmp=Path("cine_catalog_playable.jsonl.incoming");tmp.write_bytes(lines);tmp.replace("cine_catalog_playable.jsonl")
        films=sum(x["category"]=="Filmes" for x in rows);store.write("cine_catalog_counts.json",{"schema":1,"films":films,"episodes":len(rows)-films,"device_items":len(window),"target_films":200,"target_episodes":300,"target_reached":films>=200 and len(rows)-films>=300})
    if tv_new["items"]!=tv["items"]:store.write("channels_validated.json",tv_new)
    print("PUBLISHED",len(rows),"TV",len(tv_new["items"]),flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--publish");a=p.parse_args()
    if a.publish:publish(a.publish)
    else:run()
