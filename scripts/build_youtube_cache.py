import hashlib,json,os,re,subprocess,datetime
from pathlib import Path
from tempfile import TemporaryDirectory

REPO=os.environ["GITHUB_REPOSITORY"]
TAG="yt-cache-latest"
def run(*args,timeout=120):
    return subprocess.run(args,check=True,capture_output=True,text=True,timeout=timeout).stdout
def probe(path):
    p=json.loads(run("ffprobe","-v","error","-show_streams","-show_format","-of","json",str(path),timeout=25))
    v=next(s for s in p["streams"] if s["codec_type"]=="video")
    a=next(s for s in p["streams"] if s["codec_type"]=="audio")
    assert v["codec_name"]=="h264" and "Baseline" in v["profile"] and v["height"]<=360 and v["width"]<=640 and v["pix_fmt"]=="yuv420p" and a["codec_name"]=="aac" and int(a["sample_rate"])==48000
    return {"width":v["width"],"height":v["height"],"video_codec":"h264","profile":v["profile"],"audio_codec":"aac","duration":round(float(p["format"]["duration"]),2)}
def transcode(src,dst):
    run("ffmpeg","-nostdin","-y","-v","error","-i",str(src),"-t","900","-vf","scale=640:360:force_original_aspect_ratio=decrease:force_divisible_by=2,fps=25","-c:v","libx264","-profile:v","baseline","-level","3.0","-pix_fmt","yuv420p","-preset","veryfast","-crf","25","-maxrate","650k","-bufsize","1300k","-c:a","aac","-ar","48000","-ac","2","-b:a","80k","-movflags","+faststart",str(dst),timeout=180)
def gh(*args):return run("gh",*args)
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def entry(p,meta):
    h=digest(p)
    name="nasc-"+h[:24]+".mp4"
    return dict(meta,**probe(p),sha256=h,size_bytes=p.stat().st_size,asset=name,stream_url="https://github.com/"+REPO+"/releases/download/"+TAG+"/"+name)
def publish(p,e):
    target=p.with_name(e["asset"])
    if p!=target:p.rename(target)
    gh("release","upload",TAG,str(target),"--clobber","--repo",REPO)
    return e
authorized=json.loads(Path("authorized_youtube.json").read_text())["items"]
# Keep an unchanged cache; re-check asset names without re-encoding every 15 minutes.
version=hashlib.sha256(Path("authorized_youtube.json").read_bytes()+Path(__file__).read_bytes()).hexdigest()
try: old=json.loads(Path("youtube_feed.json").read_text())
except Exception:old={}
try: release=json.loads(gh("release","view",TAG,"--repo",REPO,"--json","assets"))
except subprocess.CalledProcessError:release=None
names={x["name"] for x in (release or {}).get("assets",[])}
if old.get("input_hash")==version and old.get("status")=="ready" and old.get("items") and all(x.get("asset") in names for x in old["items"]):
    print("CACHE_UNCHANGED");raise SystemExit(0)
if release is None:gh("release","create",TAG,"--repo",REPO,"--title","Everest compatibility cache","--notes","Authorized media and generated compatibility test fixture; not a live streaming service.","--latest=false")
items=[]
with TemporaryDirectory() as tmp:
    root=Path(tmp);fixture=root/"fixture.mp4"
    run("ffmpeg","-nostdin","-y","-v","error","-f","lavfi","-i","testsrc2=size=640x360:rate=25","-f","lavfi","-i","sine=frequency=350:sample_rate=48000","-t","15","-af","volume=0.06","-c:v","libx264","-profile:v","baseline","-level","3.0","-pix_fmt","yuv420p","-preset","veryfast","-c:a","aac","-ar","48000","-ac","2","-b:a","80k","-movflags","+faststart",str(fixture))
    items.append(publish(fixture,entry(fixture,{"videoId":"nasc_test_fixture","title":"Teste técnico Everest (15 segundos)","source":"generated_fixture","license":"CC0","thumbnail":""})))
    for item in authorized[:3]:
        vid=item.get("videoId","")
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}",vid) or item.get("redistribution_authorized") is not True or not item.get("license") or not item.get("rights_reference"):continue
        try:
            url="https://www.youtube.com/watch?v="+vid
            meta=json.loads(run("yt-dlp","--ignore-config","--no-playlist","--skip-download","--dump-json",url,timeout=50))
            if meta.get("duration",99999)>900 or meta.get("is_live"):continue
            run("yt-dlp","--ignore-config","--no-playlist","--max-filesize","80M","-f","18/best[ext=mp4][height<=360]","-o",str(root/(vid+".source.%(ext)s")),url,timeout=90)
            src=root/(vid+".source.mp4")
            dst=root/(vid+".mp4");transcode(src,dst)
            items.append(publish(dst,entry(dst,{"videoId":vid,"title":meta.get("title",item["title"]),"source":"authorized_youtube","license":item["license"],"rights_reference":item["rights_reference"],"thumbnail":"https://i.ytimg.com/vi/"+vid+"/mqdefault.jpg"})))
        except Exception as exc:print("SOURCE_FAILED",vid,type(exc).__name__)
status="ready" if len(items)==len(authorized[:3])+1 else "partial"
Path("youtube_feed.json").write_text(json.dumps({"schema":1,"status":status,"generated_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"input_hash":version,"items":items},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
