"""Fresh Brazilian IPTV validation in the isolated GitHub runner only."""
import concurrent.futures,json,math,re,subprocess
from pathlib import Path
import source_translator as tr
import validator as val
import validate_catalog as net
import cine_catalog_store as store
from everest_playlists import m3u,partition,norm,identity,atomic
BR="https://iptv-org.github.io/iptv/countries/br.m3u"
PT="https://iptv-org.github.io/iptv/languages/por.m3u"
def discover():
    def read(url):
        body,base=tr.fetch(url)
        if not body.lstrip().startswith("#EXTM3U"):raise ValueError("not_playlist")
        return list(tr.extract_m3u(body,base))
    br,pt=read(BR),read(PT)
    def key(x):return str(x.get("tvg_id") or "").split("@")[0].lower()
    languages={key(x) for x in pt if key(x)}
    rows=[]
    for x in br:
        if not key(x).endswith(".br") or key(x) not in languages:continue
        r=tr.row(x,{"id":"tv_por_oficial"},"tv",BR)
        if r:rows.append(r)
    # Only previously validated custom Brazilian streams; no arbitrary private lists.
    prior,_=partition(store.load("channels_validated.json")["items"],"tv")
    unique={}
    for x in prior+rows:unique.setdefault(x.get("url360") or x.get("url"),x)
    priority={norm(s) for s in Path("historical_tv_names.txt").read_text(encoding="utf-8").splitlines()}
    result=sorted(unique.values(),key=lambda x:(norm(x["title"]) not in priority,x.get("validation")!="runner_probe"))
    return result,len(br),len(pt)
def test(row):
    try:
        r,reason=val.probe(row,"tv")
        if not r:return None,reason
        u=net.safe(r["selected_url"])
        opts=["-protocol_whitelist","http,https,tcp,tls,crypto","-rw_timeout","5000000"]
        data=json.loads(subprocess.run(["ffprobe","-v","error",*opts,"-show_streams","-of","json",u],capture_output=True,text=True,check=True,timeout=10).stdout)
        v=next(s for s in data["streams"] if s["codec_type"]=="video")
        a=next(s for s in data["streams"] if s["codec_type"]=="audio")
        # No stretching or cropping; preserve source aspect ratio.
        if v.get("display_aspect_ratio") in ("0:1","N/A"):return None,"aspect_unknown"
        # Require measurable non-silent audio, not just an audio track.
        q=subprocess.run(["ffmpeg","-nostdin","-v","info",*opts,"-i",u,"-t","5","-map","0:v:0","-map","0:a:0","-vf","blackdetect=d=2:pix_th=0.10","-af","volumedetect","-f","null","-"],capture_output=True,text=True,timeout=18,check=True)
        peaks=re.findall(r"max_volume:\s*(-?[0-9.]+) dB",q.stderr)
        if not peaks or float(peaks[-1])<=-55:return None,"silent_audio"
        if re.search(r"black_duration:[3-9]",q.stderr):return None,"black_video"
        if not re.search(r"frame=\s*[1-9]\d*",q.stderr):return None,"no_video_frames"
        # Directory language is useful but is NOT confirmation of the actual soundtrack.
        lang=a.get("tags",{}).get("language","und")
        r.update(audio_language=lang if store.portuguese(lang) else r.get("audio_language"),language_evidence="audio_stream_tag" if store.portuguese(lang) else "directory_only",display_aspect_ratio=v.get("display_aspect_ratio","source"),audio_sample_rate=a.get("sample_rate"),audio_peak_db=float(peaks[-1]),fresh_av_sample=True)
        # Logo metadata must be a valid decoded image.
        logo=r.get("logo") or r.get("poster")
        if not logo:return None,"missing_logo"
        net.check_poster(logo)
        r["logo"]=logo
        return r,"ok"
    except Exception as e:return None,type(e).__name__
def main():
    rows,nbr,npt=discover()
    # Bound runner usage; prioritize historical channels, then additional Brazil/PT channels.
    queue=rows[:160];ok=[];audit=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for row,(r,reason) in zip(queue,pool.map(test,queue)):
            audit.append({"id":row["id"],"title":row["title"],"reason":reason,"bridge_candidate":reason in ("codec","live_bridge_required","container")})
            if r:ok.append(r)
    accepted,_=partition(ok,"tv")
    tagged=[x for x in accepted if x.get("language_evidence")=="audio_stream_tag"]
    out=Path("tv_fresh");out.mkdir(exist_ok=True)
    atomic(out/"tv_br_amostra_av.m3u",m3u(accepted[:49],"tv"))
    atomic(out/"tv_br_audio_pt.m3u",m3u(tagged[:49],"tv"))
    atomic(out/"tv_validacao.json",json.dumps({"schema":1,"br_source_records":nbr,"pt_source_records":npt,"candidates":len(rows),"tested":len(queue),"av_pass":len(accepted),"audio_pt_tagged":len(tagged),"target":49,"physical_qa":False,"audit":audit},ensure_ascii=False,indent=2)+"\n")
    atomic(out/"bridge_candidates.json",json.dumps({"schema":1,"items":[x for x in audit if x["bridge_candidate"]],"status":"requires_authorized_source_and_local_av_test"},ensure_ascii=False,indent=2)+"\n")
    print("TV_FRESH",len(queue),len(accepted),len(tagged),flush=True)
if __name__=="__main__":main()
