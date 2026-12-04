"""Publish a verified local VOD asset before adding its URL to the index."""
import hashlib,json,re,subprocess,sys,urllib.request
from pathlib import Path
import cine_catalog_store as store
REPO="marcosnetty130-prog/nasc-tablet-remote"
TAG="everest-vod-v1"
def gh(*args,check=True):
    return subprocess.run(["gh",*args,"--repo",REPO],capture_output=True,text=True,check=check,timeout=600)
def sha(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""):h.update(chunk)
    return h.hexdigest()
def publish(base):
    out=base/"vod_output"
    manifest=store.load(out/"manifest.json")
    target=base/"translator_validated.json";result=store.load(target)
    for item in manifest["items"][:1]:
        asset=item["asset"];row=item["row"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}\.mp4",asset):raise ValueError("asset_name")
        p=out/asset
        if p.is_symlink() or not p.is_file() or not 0<p.stat().st_size<1024**3:raise ValueError("asset_file")
        digest=sha(p)
        if digest!=item["sha256"]:raise ValueError("asset_digest")
        if row["id"]+".mp4"!=asset or not store.pt_cine(row):raise ValueError("asset_metadata")
        final="https://github.com/"+REPO+"/releases/download/"+TAG+"/"+asset
        if any(row[k]!=final for k in ("origin_url","stream_url","url360")):raise ValueError("asset_url")
        if not re.fullmatch(r"https?://(?:www\.)?creativecommons\.org/(?:licenses/(?:by|by-sa)/[234]\.0|publicdomain/(?:zero|mark)/1\.0)/?",row.get("license","")):raise ValueError("license")
        if gh("release","view",TAG,check=False).returncode:
            gh("release","create",TAG,"--title","Everest licensed VOD","--notes","Publicly reusable VOD only. Attribution, original source, license and conversion metadata are recorded in cine_catalog_full.json. Converted to API16 480p.")
        info=json.loads(gh("release","view",TAG,"--json","assets").stdout)
        old=next((a for a in info["assets"] if a["name"]==asset),None)
        if old:
            # No clobber: an already published asset is reusable only with a matching digest.
            if old.get("digest")!="sha256:"+digest:raise ValueError("existing_asset_digest_mismatch")
        else:gh("release","upload",TAG,str(p))
        # A public, unauthenticated Range GET proves the playback URL resolves.
        with urllib.request.urlopen(urllib.request.Request(final,headers={"Range":"bytes=0-31","User-Agent":"NASC-Everest/2"}),timeout=30) as r:
            if r.status not in (200,206) or not r.read(32):raise ValueError("release_http")
        result["items"].append(row)
        print("RELEASE_ASSET_VERIFIED",asset,flush=True)
    store.write(target,result)
if __name__=="__main__":publish(Path(sys.argv[1]))
