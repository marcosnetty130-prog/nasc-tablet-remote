#!/usr/bin/env python3
"""Bounded authenticated production smoke test; never prints private URLs."""
import pathlib,json,time,re,urllib.request,urllib.error,subprocess
from source_ledger import active_rows
BASE=pathlib.Path.home()/"nasc-twist"
def main():
    key=(BASE/"config/stream.key").read_text().strip()
    origin=(BASE/"config/tunnel_origin").read_text().strip().rstrip("/")
    rows={r["id"]:r for r in json.loads((BASE/"catalog_index.json").read_text())["items"] if r.get("state")=="metadata_only" and r.get("language")=="pt-BR"}
    ledger=json.loads((BASE/"catalog/source_ledger.json").read_text())
    p=sorted((BASE/"catalog").glob("batch_validation_*.json"))[-1]
    ids=[r["id"] for r in json.loads(p.read_text())["receipts"] if r["kind"]=="cine" and r["ok"] and active_rows(ledger,r["id"],rows)]
    if not ids:raise RuntimeError("no successful admitted movie probe")
    ident=ids[0]
    base=origin+"/stream/"+key+"/"+ident+"/"
    def get(name,timeout=12):
        with urllib.request.urlopen(base+name,timeout=timeout) as r:return r.status,r.read(16*1024**2)
    start=time.monotonic()
    status,body=get("index.m3u8")
    names=re.findall(rb"^seg98\d{6}\.ts$",body,re.M)
    assert status==200 and names
    print("HTTPS_BUMPER_MANIFEST",status,len(names),round(time.monotonic()-start,2),flush=True)
    status,raw=get(names[0].decode());assert status==200 and raw
    p=subprocess.run(["ffprobe","-v","error","-show_streams","-of","json","-i","pipe:0"],input=raw,capture_output=True,timeout=6,check=True)
    s=json.loads(p.stdout)["streams"]
    assert {x["codec_name"] for x in s}=={"h264","aac"}
    print("HTTPS_BUMPER_SEGMENT",status,len(raw),flush=True)
    result={"id":ident,"initial_bumper_http":200,"bumper_segment_http":200,"actual_media_http":None}
    deadline=time.monotonic()+75
    while time.monotonic()<deadline:
        try:
            status,body=get("index.m3u8")
            if b"#EXT-X-ENDLIST" in body and not re.search(rb"^seg(?!98)\d{8}\.ts$",body,re.M):
                result["result"]="fallback_only";break
            actual=re.findall(rb"^seg(?!98)\d{8}\.ts$",body,re.M)
            if actual:
                status,raw=get(actual[0].decode())
                p=subprocess.run(["ffprobe","-v","error","-show_streams","-of","json","-i","pipe:0"],input=raw,capture_output=True,timeout=8,check=True)
                s=json.loads(p.stdout)["streams"]
                assert {x["codec_name"] for x in s}=={"h264","aac"}
                result.update(result="actual_media_segment_ok",actual_media_http=status,actual_media_bytes=len(raw),discontinuity=b"#EXT-X-DISCONTINUITY" in body)
                break
        except Exception as e:
            result["last_error"]=type(e).__name__
        time.sleep(4)
    else:result["result"]="timeout_without_actual_media"
    (BASE/"catalog/bumper_live_receipt.json").write_text(json.dumps(result,indent=2))
    print("LIVE_RESULT",json.dumps(result),flush=True)
if __name__=="__main__":main()
