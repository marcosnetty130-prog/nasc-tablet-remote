"""Generate a PRIVATE VLC playlist from verified bridge receipts; never commit output."""
import argparse,json,os,re,ipaddress,urllib.parse
from pathlib import Path
from everest_playlists import m3u,atomic
def export(receipts,base,token,kind,https_origin=None,metadata_only=False):
    u=urllib.parse.urlsplit(base)
    if not u.hostname or u.username or u.password or u.query or u.fragment or u.path not in ("","/"):raise ValueError("invalid base")
    if u.scheme=="https":
        if not https_origin or base.rstrip("/")!=https_origin.rstrip("/"):raise ValueError("HTTPS origin must be explicitly configured and verified")
    elif u.scheme=="http":
        ip=ipaddress.ip_address(u.hostname)
        if not (ip.is_loopback or any(ip in ipaddress.ip_network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))):raise ValueError("private LAN base only")
    else:raise ValueError("invalid protocol")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43,128}",token):raise ValueError("invalid private token")
    rows=[];seen=set()
    for r in receipts:
        ident=r.get("id","")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}",ident) or ident in seen or r.get("kind")!=kind:continue
        if metadata_only:
            if r.get("state")!="metadata_only" or r.get("language")!="pt-BR" or r.get("authorization") not in ("official_publisher_candidate","item_license_declared"):continue
            if not r.get("title") or not (r.get("logo") or r.get("poster")):continue
            if kind=="tv" and (r.get("country")!="BR" or r.get("resolver")!="tv"):continue
            if kind=="cine" and (r.get("resolver")!="archive" or r.get("category") not in ("Filmes","Séries") or r.get("work_type")!=("film" if r["category"]=="Filmes" else "episode") or float(r.get("duration",0))<(3000 if r["category"]=="Filmes" else 900)):continue
            if kind=="cine" and r["category"]=="Séries" and not (r.get("series") and type(r.get("season")) is int and type(r.get("episode")) is int):continue
            endpoint=base.rstrip("/")+"/stream/"+token+"/"+ident+"/index.m3u8"
            rows.append(dict(r,url360=endpoint,selected_url=endpoint,origin_url=endpoint));seen.add(ident);continue
        if not all(r.get(k) is True for k in ("authorized","fresh_av_sample","language_verified","aspect_verified")):continue
        if not (r.get("rights_verified") is True or (r.get("owner_authorized") is True and r.get("private_source") is True)):continue
        if r.get("audio_language") not in ("pt-BR","por","pt") or r.get("video_codec")!="h264" or r.get("profile") not in ("Baseline","Constrained Baseline","Main") or r.get("audio_codec")!="aac" or r.get("audio_sample_rate") not in (44100,"44100",48000,"48000"):continue
        w,h=(640,360) if kind=="tv" else (854,480)
        if not (0<int(r.get("width",0))<=w and 0<int(r.get("height",0))<=h):continue
        if not r.get("title") or not (r.get("poster") or r.get("logo")):continue
        if kind=="tv" and r.get("country")!="BR":continue
        if kind=="cine" and (r.get("category") not in ("Filmes","Séries") or r.get("work_type")!=("film" if r["category"]=="Filmes" else "episode") or float(r.get("duration",0))<(3000 if r["category"]=="Filmes" else 900)):continue
        if kind=="cine" and r["category"]=="Séries" and not (r.get("series") and type(r.get("season")) is int and type(r.get("episode")) is int):continue
        endpoint=base.rstrip("/")+"/stream/"+token+"/"+ident+"/index.m3u8"
        rows.append(dict(r,url360=endpoint,selected_url=endpoint,origin_url=endpoint));seen.add(ident)
    rows=rows[:49 if kind=="tv" else 300]
    return m3u(rows,kind),len(rows)
def main():
    p=argparse.ArgumentParser();p.add_argument("--receipts",required=True);p.add_argument("--base",required=True);p.add_argument("--kind",choices=["tv","cine"],required=True);p.add_argument("--output",required=True);p.add_argument("--metadata-only",action="store_true",help="Export unverified lazy index, never a homologation receipt");a=p.parse_args()
    path=Path(a.output).resolve()
    if any((d/".git").exists() for d in (path.parent,*path.parents)):raise SystemExit("private playlist cannot be saved within a git worktree")
    payload,count=export(json.loads(Path(a.receipts).read_text(encoding="utf-8"))["items"],a.base,os.environ.get("EVEREST_BRIDGE_TOKEN",""),a.kind,os.environ.get("EVEREST_BRIDGE_HTTPS_ORIGIN"),a.metadata_only)
    if not count:raise SystemExit("no approved receipts; existing playlist unchanged")
    atomic(path,payload);print("PRIVATE_METADATA_PLAYLIST" if a.metadata_only else "PRIVATE_PLAYLIST",count)
if __name__=="__main__":main()
