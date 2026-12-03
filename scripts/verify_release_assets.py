import json,urllib.request,urllib.error,re,hashlib
from pathlib import Path
import os
path=Path("youtube_feed.json")
feed=json.loads(path.read_text())
base="https://github.com/"+os.environ["GITHUB_REPOSITORY"]+"/releases/download/yt-cache-latest/"
def available(item):
    name=item.get("asset","")
    if not re.fullmatch(r"nasc-[a-f0-9]{24}\.mp4",name) or item.get("stream_url")!=base+name:return False
    if not 0<item.get("size_bytes",0)<=8*1024*1024:return False
    try:
        # Full byte/hash validation of newly published bounded assets.
        with urllib.request.urlopen(base+name,timeout=20) as r:data=r.read(8*1024*1024+1)
        if len(data)!=item["size_bytes"] or hashlib.sha256(data).hexdigest()!=item.get("sha256"):return False
        poster=item.get("poster_asset","")
        if poster!=name.replace(".mp4",".jpg") or item.get("poster")!=base+poster:return False
        with urllib.request.urlopen(base+poster,timeout=10) as r:img=r.read(256*1024+1)
        if not 1000<len(img)<=256*1024 or img[:2]!=b"\xff\xd8" or img[-2:]!=b"\xff\xd9":return False
        item["poster_sha256"]=hashlib.sha256(img).hexdigest();item["poster_size_bytes"]=len(img)
        return True
    except Exception as e:print("ASSET_UNAVAILABLE",name,type(e).__name__);return False
for k in ("items","movies"):
    initial=feed.get(k,[])
    ready=[i for i in initial if available(i)]
    if len(ready)!=len(initial):feed["status"]="partial"
    feed[k]=ready
if not any(x.get("source")=="authorized_youtube" for x in feed["items"]):raise SystemExit("No verified real video; preserve prior feed")
feed["items"]=[x for x in feed["items"] if x.get("source")=="authorized_youtube"]
path.write_text(json.dumps(feed,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
