"""Local dropzone; no uploads or public exposure of private files by default."""
import argparse, hashlib, json, os, pathlib, shutil, subprocess, time
from tmdb_enricher import enrich
from poster_optimizer import convert
from PIL import Image
import io
EXT={".mp4",".mkv",".avi",".mov",".webm"}
def digest(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""):h.update(b)
    return h.hexdigest()
def probe(p):
    return json.loads(subprocess.run(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(p)],capture_output=True,text=True,check=True,timeout=20).stdout)
def encode(src,out):
    # 854x480, SAR=1, letterbox, no upscaling beyond the target; 24 fps fits level 3.0.
    cmd=["ffmpeg","-nostdin","-v","error","-y","-i",str(src),"-map","0:v:0","-map","0:a:0","-sn","-dn","-vf","scale=854:480:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=854:480:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=24","-c:v","libx264","-profile:v","baseline","-level:v","3.0","-preset","veryfast","-b:v","900k","-maxrate","1200k","-bufsize","1800k","-pix_fmt","yuv420p","-c:a","aac","-b:a","128k","-ar","44100","-ac","2","-movflags","+faststart",str(out)]
    subprocess.run(cmd,check=True,timeout=14400)
def verify(src,out):
    d=probe(out);v=next(s for s in d["streams"] if s["codec_type"]=="video");a=next(s for s in d["streams"] if s["codec_type"]=="audio")
    if v["codec_name"]!="h264" or v["profile"] not in ("Baseline","Constrained Baseline") or (v["width"],v["height"])!=(854,480) or v["pix_fmt"]!="yuv420p" or a["codec_name"]!="aac" or a["sample_rate"]!="44100":raise ValueError("codec")
    duration=float(d["format"]["duration"]);original=float(probe(src)["format"]["duration"])
    if abs(duration-original)>max(2,original*.015):raise ValueError("duration")
    return duration
def run_once(root):
    root.mkdir(parents=True,exist_ok=True);out=root/"encoded";out.mkdir(exist_ok=True)
    for src in sorted(root.iterdir()):
        if not src.is_file() or src.suffix.lower() not in EXT or src.is_symlink():continue
        stat=src.stat()
        if time.time()-stat.st_mtime<30:continue
        try:
            key=digest(src);dest=out/(key[:24]+"_480p.mp4");meta=dest.with_suffix(".json")
            if dest.exists() and meta.exists():continue
            tmp=out/(key[:24]+".incoming.mp4");encode(src,tmp)
            if src.stat().st_size!=stat.st_size or src.stat().st_mtime_ns!=stat.st_mtime_ns:raise ValueError("source_changed")
            duration=verify(src,tmp);os.replace(tmp,dest)
            side=src.with_suffix(".json");row=json.loads(side.read_text(encoding="utf-8")) if side.is_file() else {}
            row.update(id="local_"+key[:24],title=row.get("title",src.stem),category=row.get("category","Filmes"),duration=duration,local_file=str(dest),sha256=digest(dest),video_codec="h264",profile="Constrained Baseline",width=854,height=480,audio_codec="aac",publication_status="pending_authorized_host_and_language_verification")
            try:row,_=enrich(row)
            except Exception:pass
            poster=next((src.with_suffix(e) for e in (".jpg",".png",".webp") if src.with_suffix(e).is_file()),None)
            if poster:
                if poster.stat().st_size>8*1024*1024:raise ValueError("poster_limit")
                b,size,q=convert(poster.read_bytes(),"cine");p=dest.with_suffix(".jpg");p.write_bytes(b);row["poster_file"]=str(p)
            t=meta.with_suffix(".incoming");t.write_text(json.dumps(row,ensure_ascii=False,indent=2),encoding="utf-8");os.replace(t,meta)
            print("ENCODED",dest.name,flush=True)
        except Exception as e:
            print("FAILED",src.name,type(e).__name__,flush=True)
def main():
    ap=argparse.ArgumentParser();ap.add_argument("--root",default=r"C:\NASC\Everest_Dropzone");ap.add_argument("--watch",action="store_true");a=ap.parse_args()
    if not all(shutil.which(x) for x in ("ffmpeg","ffprobe")):raise SystemExit("FFmpeg and FFprobe required in PATH; no unverified output published")
    while True:
        run_once(pathlib.Path(a.root))
        if not a.watch:break
        time.sleep(60)
if __name__=="__main__":main()
