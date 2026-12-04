"""Sync public metadata; local tokens and playlists never enter Git."""
import json,os,re,urllib.request as R
from pathlib import Path
from lazy_catalog import atom,permitted,licensed,publisher_domains
from private_bridge_playlist import export
from everest_playlists import atomic
BASE=Path.home()/"nasc-twist"
ROOT="https://raw.githubusercontent.com/marcosnetty130-prog/nasc-tablet-remote/main/data/"
def merge_ids(prior,rows,cap,removed=()):
    """Preserve IDs unless an explicit authoritative tombstone names them."""
    removed=set(removed)
    merged={r["id"]:r for r in prior if r["id"] not in removed}
    for r in rows:
        if r["id"] in removed:continue
        if r["id"] in merged or len(merged)<cap:merged[r["id"]]=r
    return list(merged.values())
def sync(base=BASE):
    os.umask(0o077)
    cfg=json.loads((base/"catalog_sources.json").read_text())
    p=base/"catalog_index.json"
    old=json.loads(p.read_text()) if p.exists() else {"items":[]}
    combined=[]
    for kind,cap in (("tv",49),("cine",300)):
        prior=[r for r in old["items"] if r["kind"]==kind]
        try:
            with R.urlopen(ROOT+"catalog_"+kind+".json",timeout=10) as response:doc=json.loads(response.read(2000000))
            rows=doc["items"]
            assert doc["state"]=="metadata_only" and 0<len(rows)<=cap
            assert len({r["id"] for r in rows})==len(rows)
            for r in rows:
                assert r["kind"]==kind and r["language"]=="pt-BR" and r["state"]=="metadata_only"
                assert re.fullmatch(r"[A-Za-z0-9_-]{1,80}",r["id"])
                if kind=="tv":
                    assert r["country"]=="BR" and r["resolver"]=="tv" and r["authorization"]=="official_publisher_candidate"
                    assert r["urls"] and all(permitted(u,publisher_domains(cfg,r.get("source_id","iptv_org_br"))) for u in r["urls"])
                else:
                    assert r["resolver"]=="archive" and r["authorization"]=="item_license_declared" and licensed(r,cfg)
            prior=merge_ids(prior,rows,cap)
        except Exception as e:print("SYNC_RETAIN",kind,type(e).__name__,flush=True)
        combined+=prior
    if combined:
        from batch_validate_catalog import ledger_lock
        with ledger_lock(base/"catalog/ledger_write.lock"):
            latest=json.loads(p.read_text())["items"] if p.exists() else []
            reconciled=[]
            for kind,cap in (("tv",49),("cine",300)):
                current=[r for r in latest if r["kind"]==kind]
                fresh=[r for r in combined if r["kind"]==kind]
                verified={r["id"]:r for r in current if "artwork_verified" in r}
                reconciled.extend(merge_ids(current,[verified.get(r["id"],r) for r in fresh],cap))
            combined=reconciled
            for kind in ("tv","cine"):
                atom(base/"catalog"/("catalog_"+kind+".json"),{"schema":1,"state":"metadata_only","items":[r for r in combined if r["kind"]==kind]})
            atom(p,{"schema":1,"state":"metadata_only","items":combined})
    key=(base/"config/stream.key").read_text().strip()
    origin_file=base/"config/https_origin"
    origin=origin_file.read_text().strip() if origin_file.exists() else "http://192.168.0.81:8787"
    for kind in ("tv","cine"):
        payload,count=export(combined,origin,key,kind,origin if origin.startswith("https://") else None,metadata_only=True)
        if count:
            path=base/"catalog"/(kind+"_lazy_private.m3u")
            atomic(path,payload);path.chmod(0o600)
        print("SYNC_COUNT",kind,count,flush=True)
if __name__=="__main__":sync()
