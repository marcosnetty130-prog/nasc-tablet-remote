import json,datetime,subprocess,concurrent.futures,urllib.parse
from pathlib import Path
def check(item,kind):
    url=item.get("url" if kind=="channels" else "url360","")
    if urllib.parse.urlparse(url).scheme!="https":return None,"https_required"
    try:
        p=subprocess.run(["ffprobe","-v","error","-rw_timeout","6000000","-analyzeduration","3000000","-probesize","524288","-show_streams","-of","json",url],capture_output=True,text=True,timeout=18,check=True)
        streams=json.loads(p.stdout)["streams"]
        v=next(s for s in streams if s["codec_type"]=="video");a=next(s for s in streams if s["codec_type"]=="audio")
        compatible=v.get("codec_name")=="h264" and "Baseline" in v.get("profile","") and v.get("width",9999)<=640 and v.get("height",9999)<=360 and v.get("pix_fmt")=="yuv420p" and a.get("codec_name")=="aac"
        if not compatible:return None,"not_baseline_360p_aac"
        return dict(item,validation="runner_probe",width=v["width"],height=v["height"],profile=v["profile"],video_codec="h264",audio_codec="aac"),"ok"
    except Exception as e:return None,type(e).__name__
for kind in ("channels","movies"):
    src=json.loads(Path(kind+".json").read_text())
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        results=list(pool.map(lambda x:check(x,kind),src["items"]))
    items=[x for x,s in results if x is not None]
    rejected=[{"id":i.get("id"),"reason":s} for i,(x,s) in zip(src["items"],results) if x is None]
    # Publish only compatible results separately; never destroy the source catalog on transient failure.
    Path(kind+"_validated.json").write_text(json.dumps({"schema":1,"generated_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"status":"ready" if items else "no_compatible_sources","items":items,"rejected":rejected},ensure_ascii=False,indent=2)+"\n")
