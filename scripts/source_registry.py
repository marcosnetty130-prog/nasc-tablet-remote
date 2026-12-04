"""Inventory source roots independently; no stream credentials or unreviewed media URLs are published."""
import argparse,concurrent.futures,json,re,urllib.request as R,unicodedata
from pathlib import Path
from lazy_catalog import atom,m3u,stable_id
def norm(s):return re.sub(r"\W+"," ",unicodedata.normalize("NFKD",s).casefold()).strip()
def inspect(source):
    result={"id":source["id"],"type":source["type"],"category":source["category"],"policy":source["policy"],"unique_ids":0}
    if not source.get("enabled"):return dict(result,status="disabled")
    if source["type"]!="m3u_remote":return dict(result,status="handled_by_catalog_indexer")
    try:
        with R.urlopen(R.Request(source["url"],headers={"User-Agent":"NASC catalog/1"}),timeout=source["timeout_seconds"]) as response:
            data=response.read(16*1024*1024+1);result["http"]=response.status
        if len(data)>16*1024*1024:raise ValueError("source exceeds inventory limit")
        ids=set()
        for row in m3u(data):
            title=norm(row["title"])
            if not title:continue
            native=row["tvg_id"] or title
            ids.add(stable_id(source["id"],native))
        return dict(result,status="metadata_discovered",unique_ids=len(ids))
    except Exception as e:return dict(result,status="source_failed",error=type(e).__name__,http=getattr(e,"code",None))
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--config",type=Path,required=True);p.add_argument("--output",type=Path,required=True);a=p.parse_args()
    cfg=json.loads(a.config.read_text())
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:rows=list(pool.map(inspect,cfg["sources"]))
    atom(a.output,{"schema":1,"sources":rows})
    for r in rows:print("SOURCE",r["id"],r["status"],r["unique_ids"],r.get("http"),flush=True)
