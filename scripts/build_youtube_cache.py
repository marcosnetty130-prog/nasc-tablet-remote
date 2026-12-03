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
    assert v["codec_name"]=="h264" and "Baseline" in v["profile"] and v["height"]<=360 and v["width"]<=640 and v["pix_fmt"]=="yuv420p" and a["codec_name"]=="aac" and int(a["sample_rate"]) in (44100,48000)
    return {"audio_sample_rate":int(a["sample_rate"]),"width":v["width"],"height":v["height"],"video_codec":"h264","profile":v["profile"],"audio_codec":"aac","duration":round(float(p["format"]["duration"]),2)}
def transcode(src,dst):
    run("ffmpeg","-nostdin","-y","-v","error","-i",str(src),"-t","240","-vf","scale=640:360:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=640:360:(ow-iw)/2:(oh-ih)/2,fps=25","-c:v","libx264","-profile:v","baseline","-level","3.0","-pix_fmt","yuv420p","-preset","veryfast","-crf","25","-maxrate","260k","-bufsize","520k","-af","loudnorm=I=-19:TP=-3:LRA=7","-c:a","aac","-ar","44100","-ac","2","-b:a","80k","-movflags","+faststart",str(dst),timeout=180)
def gh(*args):return run("gh",*args)
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def entry(p,meta):
    h=digest(p)
    name="nasc-"+h[:24]+".mp4"
    return dict(meta,**probe(p),sha256=h,size_bytes=p.stat().st_size,asset=name,stream_url="https://github.com/"+REPO+"/releases/download/"+TAG+"/"+name)
def publish(p,e):
    if p.stat().st_size>8*1024*1024:raise ValueError("device cache size limit")
    q=subprocess.run(["ffmpeg","-nostdin","-v","info","-ss","3","-i",str(p),"-t","5","-vf","blackdetect=d=2:pix_th=0.10","-af","silencedetect=n=-50dB:d=2","-f","null","-"],capture_output=True,text=True,timeout=25,check=True)
    if "black_start:" in q.stderr or "silence_start:" in q.stderr:raise ValueError("sample is black or silent")
    poster=p.with_name(e["asset"].replace(".mp4",".jpg"))
    run("ffmpeg","-nostdin","-y","-v","error","-ss","3","-i",str(p),"-frames:v","1","-vf","scale=320:180",str(poster))
    if poster.stat().st_size<1000:raise ValueError("poster missing")
    e["poster_asset"]=poster.name
    e["poster"]="https://github.com/"+REPO+"/releases/download/"+TAG+"/"+poster.name
    e["qa"]="runner_probe_audio_video_poster"
    gh("release","upload",TAG,str(poster),"--clobber","--repo",REPO)
    target=p.with_name(e["asset"])
    if p!=target:p.rename(target)
    gh("release","upload",TAG,str(target),"--clobber","--repo",REPO)
    return e
TARGET=30
MAX_NEW_PER_RUN=5
MAX_CACHE_BYTES=120*1024*1024
authorized=json.loads(Path("authorized_youtube.json").read_text())["items"]
# Keep an unchanged cache; re-check asset names without re-encoding every 15 minutes.
version=hashlib.sha256(Path("authorized_youtube.json").read_bytes()+Path("minhas_fontes_cine.txt").read_bytes()+Path("cine_catalog.json").read_bytes()+Path("scripts/discover_youtube_reviewed.py").read_bytes()+Path(__file__).read_bytes()).hexdigest()
try: old=json.loads(Path("youtube_feed.json").read_text())
except Exception:old={}
try: release=json.loads(gh("release","view",TAG,"--repo",REPO,"--json","assets"))
except subprocess.CalledProcessError:release=None
names={x["name"] for x in (release or {}).get("assets",[])}
if old.get("input_hash")==version and old.get("status")=="ready" and sum(x.get("source")=="authorized_youtube" for x in old.get("items",[]))>=TARGET and all(x.get("asset") in names and x.get("poster_asset") in names for x in old["items"]+old.get("movies",[])):
    print("CACHE_UNCHANGED");raise SystemExit(0)
if release is None:gh("release","create",TAG,"--repo",REPO,"--title","Everest compatibility cache","--notes","Authorized media and generated compatibility test fixture; not a live streaming service.","--latest=false")
items=[x for x in old.get("items",[]) if x.get("source")=="authorized_youtube" and x.get("asset") in names and x.get("poster_asset") in names and x.get("rights_reference") and 0<x.get("size_bytes",0)<=8*1024*1024][:TARGET];movies=[]
initial_count=len(items)
def full():
    real=[x for x in items if x.get("source")=="authorized_youtube"]
    return len(real)>=TARGET or len(real)-initial_count>=MAX_NEW_PER_RUN or sum(x.get("size_bytes",0) for x in real)>=MAX_CACHE_BYTES-8*1024*1024
with TemporaryDirectory() as tmp:
    root=Path(tmp);fixture=root/"fixture.mp4"
    run("ffmpeg","-nostdin","-y","-v","error","-f","lavfi","-i","testsrc2=size=640x360:rate=25","-f","lavfi","-i","sine=frequency=350:sample_rate=48000","-t","15","-af","volume=0.06","-c:v","libx264","-profile:v","baseline","-level","3.0","-pix_fmt","yuv420p","-preset","veryfast","-c:a","aac","-ar","48000","-ac","2","-b:a","80k","-movflags","+faststart",str(fixture))
    items.append(publish(fixture,entry(fixture,{"videoId":"nasc_test_fixture","title":"Teste técnico Everest (15 segundos)","source":"generated_fixture","license":"CC0","thumbnail":""})))
    for item in authorized:
        if full():break
        if any(x.get("videoId")==item.get("videoId") for x in items):continue
        vid=item.get("videoId","")
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}",vid) or item.get("redistribution_authorized") is not True or not item.get("license") or not item.get("rights_reference"):continue
        try:
            url="https://www.youtube.com/watch?v="+vid
            meta=json.loads(run("yt-dlp","--ignore-config","--no-playlist","--skip-download","--dump-json",url,timeout=50))
            if meta.get("duration",99999)>240 or meta.get("is_live"):continue
            run("yt-dlp","--ignore-config","--no-playlist","--max-filesize","80M","-f","18/best[ext=mp4][height<=360]","-o",str(root/(vid+".source.%(ext)s")),url,timeout=90)
            src=root/(vid+".source.mp4")
            dst=root/(vid+".mp4");transcode(src,dst)
            items.append(publish(dst,entry(dst,{"videoId":vid,"title":meta.get("title",item["title"]),"source":"authorized_youtube","license":item["license"],"rights_reference":item["rights_reference"],"thumbnail":"https://i.ytimg.com/vi/"+vid+"/mqdefault.jpg"})))
        except Exception as exc:print("SOURCE_FAILED",vid,type(exc).__name__)
    # Discover real videos originally posted to YouTube via independently reviewed Commons licenses.
    # Commons is the authorized source of media bytes; no unrestricted YouTube reposting.
    from discover_youtube_reviewed import discover,api,req
    cfg=json.loads(Path("config.json").read_text(encoding="utf-8"))
    candidates=list(discover(cfg))
    print("REVIEWED_YOUTUBE_CANDIDATES",len(candidates),flush=True)
    for candidate in candidates[:60]:
        if full():break
        if not candidate.get("youtube_reviewed") or not candidate.get("creator_language_evidence"):continue
        try:
            # Source review records contain an original YouTube ID; verify reviewed license.
            source=api(action="query",pageids=candidate["source_id"],prop="revisions",rvprop="content",rvslots="main")
            page=source.get("query",{}).get("pages",[{}])[0]
            wiki=page.get("revisions",[{}])[0].get("slots",{}).get("main",{}).get("content","")
            match=re.search(r"\{\{From YouTube\|(?:1=)?([A-Za-z0-9_-]{11})(?:\||\})",wiki,re.I)
            if match is None:continue
            vid=match.group(1)
            if not re.search(r"\{\{YouTubeReview\|[^}]*\bid="+re.escape(vid)+r"(?:\||\})",wiki,re.I):continue
            if not re.search(r"\{\{YouTube CC-BY\|",wiki,re.I):continue
            if any(x.get("videoId")==vid for x in items):continue
            # Preserve complete short videos; do not silently truncate episodes.
            src=root/(vid+".webm")
            src.write_bytes(req(candidate["source_url"],80*1024*1024)[0])
            meta=json.loads(run("ffprobe","-v","error","-show_format","-of","json",str(src)))
            duration=float(meta["format"]["duration"])
            if duration<8 or duration>240:continue
            dst=root/(vid+".mp4");transcode(src,dst)
            info={"videoId":vid,"title":candidate["title"],"source":"authorized_youtube","media_origin":"reviewed_wikimedia_commons","watch_url":"https://www.youtube.com/watch?v="+vid,"license":candidate["license"],"license_url":candidate["license_url"],"rights_reference":candidate["rights_reference"],"author":candidate["author"],"description":candidate["author"]+" · "+candidate["license"]+" · Conversão 360p","audio_language":candidate["audio_language"],"language_evidence":candidate["language_evidence"],"category":candidate["category"],"thumbnail":""}
            items.append(publish(dst,entry(dst,info)))
            print("APPROVED_REVIEWED_YOUTUBE",vid,flush=True)
        except Exception as exc:print("REVIEWED_YOUTUBE_FAILED",candidate["id"],type(exc).__name__,flush=True)
    # Reuse reviewed, verified Portuguese media already normalized by CineDL when
    # Commons is temporarily unavailable. Never fetch arbitrary video URLs.
    try:
        cine=json.loads(Path("cine_catalog.json").read_text(encoding="utf-8"))
        for candidate in cine.get("items",[]):
            if full():break
            vid=candidate.get("youtube_id","")
            if not re.fullmatch(r"[A-Za-z0-9_-]{11}",vid) or not candidate.get("youtube_license_review"):continue
            if candidate.get("source")!="wikimedia_commons" or not candidate.get("creator_language_evidence"):continue
            if not 8<=candidate.get("duration",0)<=240:continue
            if any(x.get("videoId")==vid for x in items):continue
            if not re.fullmatch(r"https://creativecommons\.org/licenses/(?:by|by-sa)/[234]\.0/?",candidate.get("license_url","")):continue
            name=candidate["origin_url"].rsplit("/",1)[-1]
            if not re.fullmatch(r"cine-[a-f0-9]{20}-[a-f0-9]{24}\.mp4",name):continue
            if candidate["origin_url"]!="https://github.com/"+REPO+"/releases/download/cine-pt-stream-v1/"+name:continue
            if not 0<candidate.get("size_bytes",0)<=8*1024*1024:continue
            try:
                gh("release","download","cine-pt-stream-v1","--repo",REPO,"--pattern",name,"--dir",str(root),"--clobber")
                src=root/name
                if src.stat().st_size!=candidate["size_bytes"] or digest(src)!=candidate["sha256"]:raise ValueError("asset integrity")
                dst=root/(vid+".mp4");transcode(src,dst)
                info={"videoId":vid,"title":candidate["title"],"source":"authorized_youtube","media_origin":"reviewed_wikimedia_commons","watch_url":"https://www.youtube.com/watch?v="+vid,"license":candidate["license"],"license_url":candidate["license_url"],"rights_reference":candidate["rights_reference"],"author":candidate["author"],"description":candidate["author"]+" · "+candidate["license"]+" · Conversão 360p","audio_language":candidate["audio_language"],"category":candidate["category"],"thumbnail":""}
                items.append(publish(dst,entry(dst,info)))
                print("APPROVED_REVIEWED_CINE_MIRROR",vid,flush=True)
            except Exception as ex:print("CINE_MIRROR_FAILED",vid,type(ex).__name__,flush=True)
    except Exception as ex:print("CINE_PROVENANCE_UNAVAILABLE",type(ex).__name__,flush=True)
    # The movie catalog is managed separately; no film cache is generated here.
status="ready" if any(x.get("source")=="authorized_youtube" for x in items) else "partial"
if status=="ready":items=[x for x in items if x.get("source")=="authorized_youtube"]
Path("youtube_feed.json").write_text(json.dumps({"schema":1,"status":status,"generated_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"input_hash":version,"items":items[:TARGET],"movies":movies,"target":TARGET,"live_search":False},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
