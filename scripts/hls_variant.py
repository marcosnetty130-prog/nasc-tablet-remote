"""Choose a lightweight HLS variant; do not infer codec profile from a manifest."""
import re,urllib.parse as U
def variants(text,base):
    result=[];attrs=None
    for line in text.splitlines():
        line=line.strip()
        if line.startswith("#EXT-X-STREAM-INF:"):
            attrs={k:v.strip('"') for k,v in re.findall(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)',line.split(":",1)[1])}
        elif attrs is not None and line and not line.startswith("#"):
            try:
                w,h=map(int,attrs.get("RESOLUTION","0x0").lower().split("x"))
                b=int(attrs.get("AVERAGE-BANDWIDTH",attrs.get("BANDWIDTH","0")))
            except ValueError:w=h=b=0
            result.append(dict(url=U.urljoin(base,line),w=w,h=h,b=b,external_audio=bool(attrs.get("AUDIO")),codecs=attrs.get("CODECS","")))
            attrs=None
    return result
def select(text,base,maxheight=360,allowed=lambda u:True):
    rows=[r for r in variants(text,base) if allowed(r["url"]) and not r["external_audio"]]
    if not rows:return None
    return min(rows,key=lambda r:(not(0<r["h"]<=maxheight),not(0<r["b"]<=1200000),r["h"] or 9999,r["b"] or 99999999))
def choose(text,base,maxheight=360,allowed=lambda u:True):
    row=select(text,base,maxheight,allowed)
    return row["url"] if row else base
def manifest_copy_candidate(row,w,h):
    if not row or row["external_audio"] or not (0<row["w"]<=w and 0<row["h"]<=h):return False
    codecs=[c.strip().lower() for c in row["codecs"].split(",")]
    return len(codecs)==2 and any(re.fullmatch(r"avc1\.(42|4d)[0-9a-f]{4}",c) for c in codecs) and "mp4a.40.2" in codecs
def copy_compatible(streams,w,h):
    v=next((s for s in streams if s.get("codec_type")=="video"),{})
    a=next((s for s in streams if s.get("codec_type")=="audio"),{})
    return (v.get("codec_name")=="h264" and v.get("profile") in ("Baseline","Constrained Baseline","Main") and 0<v.get("width",0)<=w and 0<v.get("height",0)<=h and v.get("pix_fmt")=="yuv420p" and a.get("codec_name")=="aac" and a.get("profile")=="LC" and str(a.get("sample_rate")) in ("44100","48000") and 0<a.get("channels",0)<=2)
if __name__=="__main__":
    m='#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=4000000,RESOLUTION=1920x1080\nhd.m3u8\n#EXT-X-STREAM-INF:BANDWIDTH=750000,RESOLUTION=640x360\nlow.m3u8\n'
    assert choose(m,"https://example.org/master.m3u8")=="https://example.org/low.m3u8"
    assert choose(m,"https://example.org/master.m3u8",allowed=lambda u:False)=="https://example.org/master.m3u8"
    assert not copy_compatible([],640,360)
    print("HLS_VARIANT_QA_OK")
