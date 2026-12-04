"""Bounded VOD transcoding. Run without credentials in the public-network sandbox."""
import argparse, hashlib, json, math, re, subprocess, urllib.parse
from pathlib import Path
import cine_catalog_store as store
import source_translator as tr
import validate_catalog as net

MAX_SECONDS=10800
MAX_ASSET_BYTES=1024*1024*1024
REPO="marcosnetty130-prog/nasc-tablet-remote"
TAG="everest-vod-v1"
def ffprobe(url,remote=False):
    args=["ffprobe","-v","error"]
    if remote:args+=["-protocol_whitelist","http,https,tcp,tls,crypto","-rw_timeout","10000000"]
    args+=["-show_streams","-show_format","-of","json",str(url)]
    return json.loads(subprocess.run(args,capture_output=True,text=True,check=True,timeout=15).stdout)
def encode(source,out,audio_index,remote=True,timeout=2100):
    cmd=["ffmpeg","-nostdin","-hide_banner","-v","error","-y"]
    if remote:cmd+=["-protocol_whitelist","http,https,tcp,tls,crypto","-rw_timeout","15000000"]
    cmd+=["-i",str(source),"-map","0:v:0","-map",f"0:{audio_index}","-sn","-dn","-vf","scale=854:480:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=854:480:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=24","-c:v","libx264","-profile:v","baseline","-level:v","3.0","-pix_fmt","yuv420p","-preset","veryfast","-crf","23","-maxrate","750k","-bufsize","1500k","-c:a","aac","-ar","44100","-ac","2","-b:a","96k","-metadata:s:a:0","language=por","-movflags","+faststart","-fs",str(MAX_ASSET_BYTES),str(out)]
    subprocess.run(cmd,capture_output=True,check=True,timeout=timeout)
def verify(path,duration):
    d=ffprobe(path);v=next(s for s in d["streams"] if s["codec_type"]=="video");a=next(s for s in d["streams"] if s["codec_type"]=="audio")
    actual=float(d["format"]["duration"])
    if not math.isfinite(actual) or abs(actual-duration)>max(2,duration*.015):raise ValueError("incomplete_conversion")
    if v["codec_name"]!="h264" or v["profile"] not in ("Baseline","Constrained Baseline","66","578") or (v["width"],v["height"])!=(854,480) or v["pix_fmt"]!="yuv420p" or a["codec_name"]!="aac" or a.get("sample_rate")!="44100":raise ValueError("output_codec")
    if not 0<Path(path).stat().st_size<MAX_ASSET_BYTES:raise ValueError("output_size")
    subprocess.run(["ffmpeg","-nostdin","-v","error","-xerror","-i",str(path),"-t","3","-f","null","-"],capture_output=True,check=True,timeout=15)
    return actual
def eligible(row):
    url=row.get("origin_url") or row.get("url360")
    u=urllib.parse.urlsplit(url)
    # Public release hosting only for Archive works with explicit reusable licenses
    # and verified file identity. Other inputs stay in the pending queue.
    if u.hostname!="archive.org" or not u.path.startswith("/download/"):raise ValueError("redistribution_not_verified")
    ident=urllib.parse.unquote(u.path.split("/")[2])
    records=tr.archive_item(ident,url)
    if not records:raise ValueError("archive_license_or_metadata")
    meta=records[0];license=meta["license"]
    if not tr.PUBLIC_LICENSE.fullmatch(license):raise ValueError("license")
    # Attribution is mandatory for CC-BY/SA; require creator metadata.
    if "/licenses/" in license and not meta.get("creator"):raise ValueError("creator_missing")
    d=ffprobe(net.safe(url),True)
    audio=[a for a in d["streams"] if a.get("codec_type")=="audio" and store.portuguese(a.get("tags",{}).get("language"))]
    if not audio:raise ValueError("portuguese_audio_not_tagged")
    duration=float(d["format"]["duration"])
    ep=row.get("category")=="Séries"
    if not math.isfinite(duration) or not (900 if ep else 3000)<=duration<=MAX_SECONDS:raise ValueError("duration")
    if ep and not (row.get("series") and type(row.get("season")) is int and type(row.get("episode")) is int and row["episode"]>0):raise ValueError("series_hierarchy")
    poster=net.check_poster(meta["poster"])
    return url,meta,audio[0]["index"],duration,poster
def file_sha(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):h.update(chunk)
    return h.hexdigest()
def prepare():
    out=Path("vod_output");out.mkdir(exist_ok=True)
    known={r["id"] for r in store.load("cine_catalog_full.json")["items"]}
    validated=store.load("translator_validated.json");known.update(r["id"] for r in validated["items"])
    rejected={r["id"]:r["reason"] for r in validated.get("audit",[])}
    candidates=store.load("translated_candidates.json")["items"]
    state=store.load("transcode_state.json")
    counts={r["id"]:r.get("attempts",0) for r in state["items"]}
    queue=[r for r in candidates if r.get("kind")=="cine" and r["id"] not in known and rejected.get(r["id"]) in ("codec","container")]
    queue.sort(key=lambda r:counts.get(r["id"],0))
    receipt=[];ready=[]
    for r in queue[:5]:
        ident=r["id"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}",ident):continue
        counts[ident]=counts.get(ident,0)+1
        path=out/(ident+".mp4")
        try:
            url,meta,ai,duration,poster=eligible(r)
            encode(url,path,ai)
            duration=verify(path,duration)
            final="https://github.com/"+REPO+"/releases/download/"+TAG+"/"+path.name
            x=dict(r,**{k:v for k,v in meta.items() if k not in ("url","language")})
            x.update(poster)
            x.update(origin_url=final,url360=final,stream_url=final,original_source_url=url,poster_origin=meta["poster"],audio_language="por",language_evidence="audio_stream_tag",duration=duration,video_codec="h264",profile="Constrained Baseline",width=854,height=480,audio_codec="aac",work_type="episode" if r.get("category")=="Séries" else "film",metadata_evidence="archive_item_language_license_transcode",validation="runner_probe",direct_stream=True,transcoded=True)
            if not store.pt_cine(x):raise ValueError("device_catalog_contract")
            ready.append({"asset":path.name,"sha256":file_sha(path),"row":x})
            receipt.append({"id":ident,"status":"converted"})
            break
        except Exception as e:
            path.unlink(missing_ok=True)
            receipt.append({"id":ident,"status":type(e).__name__,"reason":str(e)[:100] if isinstance(e,ValueError) else "conversion_failed"})
    store.write("transcode_state.json",{"schema":1,"items":[{"id":k,"attempts":v} for k,v in counts.items()][-5000:]})
    store.write(out/"manifest.json",{"schema":1,"items":ready,"audit":receipt})
    print("VOD_CONVERTED",len(ready),"QUEUED",len(queue),flush=True)
if __name__=="__main__":prepare()
