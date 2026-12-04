"""Bounded RGB JPEG cache for public catalog artwork. Never modify media URLs."""
import hashlib, io, json, os, pathlib, re, urllib.request, warnings
from PIL import Image, ImageOps
import validate_catalog as net
MAX_INPUT=8*1024*1024
MAX_OUTPUT=100_000
Image.MAX_IMAGE_PIXELS=16_000_000
CACHE=pathlib.Path("assets/posters_cache")
RAW="https://raw.githubusercontent.com/marcosnetty130-prog/nasc-tablet-remote/main/assets/posters_cache/"
def fetch(url):
    with urllib.request.build_opener(net.Redirect()).open(urllib.request.Request(net.safe(url),headers={"User-Agent":"NASC-Everest/2"}),timeout=12) as r:
        if r.status!=200:raise ValueError("http_status")
        b=r.read(MAX_INPUT+1)
        if len(b)>MAX_INPUT:raise ValueError("image_input_limit")
        return b
def convert(raw,kind):
    with warnings.catch_warnings():
        warnings.simplefilter("error",Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(raw)) as src:
            src.load();im=ImageOps.exif_transpose(src)
            im.thumbnail((240,240) if kind=="tv" else (400,600),Image.Resampling.LANCZOS)
            rgba=im.convert("RGBA");rgb=Image.new("RGB",rgba.size,(18,24,34));rgb.paste(rgba,mask=rgba.getchannel("A"))
    for attempt in range(10):
        for quality in (80,75,70,65,60,55,50):
            out=io.BytesIO();rgb.save(out,"JPEG",quality=quality,optimize=True,progressive=False,subsampling=2)
            if len(out.getvalue())<MAX_OUTPUT:return out.getvalue(),rgb.size,quality
        rgb=rgb.resize((max(1,int(rgb.width*.85)),max(1,int(rgb.height*.85))),Image.Resampling.LANCZOS)
    raise ValueError("image_output_limit")
def optimize(row,kind,cache=CACHE,fetcher=fetch):
    x=dict(row)
    url=x.get("tmdb_poster_source") or x.get("poster_source") or x.get("poster_origin") or x.get("poster") or x.get("logo")
    if not isinstance(url,str) or not url.startswith(("https://","http://")):return x,"no_artwork"
    cache.mkdir(parents=True,exist_ok=True)
    key=hashlib.sha256((kind+"\0"+url).encode()).hexdigest()[:32]
    file=cache/(key+".jpg")
    if file.exists():
        data=file.read_bytes()
        with Image.open(io.BytesIO(data)) as im:
            im.verify()
        with Image.open(io.BytesIO(data)) as im: size=im.size
        limit=(240,240) if kind=="tv" else (400,600)
        if len(data)>=MAX_OUTPUT or size[0]>limit[0] or size[1]>limit[1]:raise ValueError("cache_invalid")
        status="cached"
    else:
        data,size,q=convert(fetcher(url),kind)
        tmp=file.with_suffix(".incoming");tmp.write_bytes(data);os.replace(tmp,file);status="optimized"
    final=RAW+file.name
    # Keep original provenance; publication atomically commits images with indexes.
    x.update(poster_source=url,poster_cache=final,poster_cache_sha256=hashlib.sha256(data).hexdigest(),poster_cache_bytes=len(data),poster_cache_width=size[0],poster_cache_height=size[1])
    if kind=="cine":
        # Existing API16 catalog contract uses poster_origin and verifies dimensions >=64.
        if min(size)<64:return row,"image_too_small"
        x.update(poster=final,poster_origin=final,poster_verified_url=final,poster_validation="http200_decoded_image",poster_width=size[0],poster_height=size[1],poster_bytes=len(data))
    else:x.update(poster=final,logo=final)
    return x,status
