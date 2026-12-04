"""Probe only catalog-admitted media. A partial sample never promotes a source."""
import argparse,json,os,subprocess,time,fcntl
from pathlib import Path
from lazy_catalog import resolve
from source_ledger import atomic
from hls_variant import copy_compatible
def probe(row,cfg):
    started=time.monotonic()
    result={"id":row["id"],"av_ok":False,"h264_aac":False,"stage":"input_probe"}
    try:
        urls=resolve(row,cfg)
        if not urls:result["reason"]="no eligible source";return result
        for url in urls[:3]:
            try:
                p=subprocess.run(["ffprobe","-v","error","-rw_timeout","8000000","-analyzeduration","1500000","-probesize","500000","-show_streams","-of","json",url],capture_output=True,timeout=12)
                if p.returncode:result["reason"]="ffprobe exit "+str(p.returncode);continue
                streams=json.loads(p.stdout)["streams"]
                v=next((x for x in streams if x["codec_type"]=="video"),None)
                a=next((x for x in streams if x["codec_type"]=="audio"),None)
                if not v or not a:result["reason"]="missing audio/video";continue
                w,h=(640,360) if row["kind"]=="tv" else (854,480)
                result.update(av_ok=True,h264_aac=v["codec_name"]=="h264" and a["codec_name"]=="aac",video=v["codec_name"],audio=a["codec_name"],width=v.get("width"),height=v.get("height"),planned_mode="remux" if copy_compatible(streams,w,h) else "transcode",probe_seconds=round(time.monotonic()-started,3))
                return result
            except subprocess.TimeoutExpired:result["reason"]="ffprobe timeout 12s"
    except Exception as e:result["reason"]=type(e).__name__
    return result
def main():
    p=argparse.ArgumentParser();p.add_argument("--base",type=Path,default=Path.home()/"nasc-twist");p.add_argument("--limit",type=int,default=2);a=p.parse_args()
    os.umask(0o077);b=a.base
    with (b/"catalog/probe.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        cfg=json.loads((b/"catalog_sources.json").read_text())
        rows=json.loads((b/"catalog_index.json").read_text())["items"]
        receipt={"sampled_at":time.time(),"sources":{}}
        for sid,kind in (("iptv_org_br","tv"),("archive_pt","cine")):
            items=[r for r in rows if r["kind"]==kind and r.get("authorization") in ("official_publisher_candidate","item_license_declared")]
            sample=[]
            # A second observation is not a second distinct title; report both counts.
            n=min(10,max(1,a.limit))
            for r in ([items[i%len(items)] for i in range(n)] if items else []):
                # Do not compete with active transcoding for the tablet's RAM.
                p=subprocess.run(["/system/bin/ps","-A"],capture_output=True,text=True)
                if any(line.split()[-1].endswith("ffmpeg") for line in p.stdout.splitlines() if line.split()):
                    print("PROBE_PAUSED_ACTIVE_STREAM",flush=True);break
                x=probe(r,cfg);sample.append(x);print("SOURCE_PROBE",sid,json.dumps(x),flush=True)
                receipt["sources"][sid]={"samples":sample,"ok":sum(x["av_ok"] for x in sample),"total":len(sample),"distinct_ids":len({x["id"] for x in sample}),"promotion_eligible":len(sample)==10 and sum(x["av_ok"] for x in sample)>=8 and any(x["h264_aac"] for x in sample)}
                atomic(b/"catalog/source_probe_receipt.json",receipt)
        print("SOURCE_PROBE_FINISHED",flush=True)
if __name__=="__main__":main()
