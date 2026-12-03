"""Discover licensed Portuguese media by provider, prepare a bounded server-side stream cache."""
import argparse,datetime,hashlib,html,json,os,re,subprocess,urllib.parse,urllib.request
from pathlib import Path
from tempfile import TemporaryDirectory
API="https://commons.wikimedia.org/w/api.php"
REPO="marcosnetty130-prog/nasc-tablet-remote"
TAG="cine-pt-stream-v1"
ROOT="https://github.com/"+REPO+"/releases/download/"+TAG+"/"
LANG_CATS={"Category:Videos in Brazilian Portuguese","Category:Videos in Portuguese"}
def req(url,limit=4*1024*1024,range_header=None):
    headers={"User-Agent":"NASC-CineDL/1.0 (licensed Portuguese media catalog)"}
    if range_header:headers["Range"]=range_header
    with urllib.request.urlopen(urllib.request.Request(url,headers=headers),timeout=20) as r:
        data=r.read(limit+1)
        if len(data)>limit:raise ValueError("response limit")
        return data,r.status,r.headers
def api(**kw):
    return json.loads(req(API+"?"+urllib.parse.urlencode(dict(kw,format="json",formatversion=2)))[0])
def clean(s,maxlen=400):
    return re.sub(r"\s+"," ",html.unescape(re.sub(r"<[^>]*>"," ",str(s)))).strip()[:maxlen]
def run(*args,timeout=120):
    p=subprocess.run(args,capture_output=True,text=True,timeout=timeout,check=True)
    return p.stdout
def archive_discover(roots):
    # Read only public Archive collection metadata, verify each item's license.
    seen=set()
    for collection in roots[:8]:
        try:
            query="collection:"+collection+" AND mediatype:movies AND (language:por OR language:Portuguese OR language:pt-BR OR language:pt)"
            params=urllib.parse.urlencode({"q":query,"fl[]":["identifier","title"],"rows":30,"output":"json"},doseq=True)
            d=json.loads(req("https://archive.org/advancedsearch.php?"+params)[0])
            for doc in d.get("response",{}).get("docs",[]):
                ident=doc.get("identifier","")
                if not re.fullmatch(r"[A-Za-z0-9_.-]{1,160}",ident) or ident in seen:continue
                seen.add(ident)
                try:
                    meta=json.loads(req("https://archive.org/metadata/"+ident)[0])
                    m=meta.get("metadata",{})
                    lang=m.get("language",[])
                    if not isinstance(lang,list):lang=[lang]
                    if not any(str(x).lower() in ("por","pt","pt-br","pt-pt","portuguese","português") for x in lang):continue
                    license_url=str(m.get("licenseurl","")).replace("http:","https:",1)
                    if not re.fullmatch(r"https://creativecommons\.org/(?:licenses/(?:by|by-sa)/[234]\.0|publicdomain/(?:zero|mark)/1\.0)/?",license_url):continue
                    author=clean(m.get("creator",""))
                    if not author:continue
                    files=[x for x in meta.get("files",[]) if str(x.get("name","")).lower().endswith((".mp4",".webm",".ogv")) and str(x.get("size","")).isdigit() and 0<int(x["size"])<=80*1024*1024]
                    if not files:continue
                    f=min(files,key=lambda x:int(x["size"]))
                    title=clean(m.get("title",ident),150)
                    item={"id":"cine-"+hashlib.sha256(("archive:"+ident).encode()).hexdigest()[:20],"source_id":ident,"source_revision":f.get("sha1",""),"source":"internet_archive","source_url":"https://archive.org/download/"+urllib.parse.quote(ident,safe="")+"/"+urllib.parse.quote(f["name"],safe=""),"rights_reference":"https://archive.org/details/"+ident,"title":title,"description":clean(m.get("description","")),"category":"Filmes","license":license_url,"license_url":license_url,"author":author,"audio_language":"pt","language_evidence":"Archive language metadata; spoken language QA required"}
                    ep=re.search(r"(?i)\b[ST](\d{1,2})\s*E(\d{1,3})\b|\btemporada\s*(\d+)\s*[-: ]*epis[oó]dio\s*(\d+)",title)
                    if ep:item.update(category="Séries",series=title[:ep.start()].strip(" -"),season=int(ep.group(1) or ep.group(3)),episode=int(ep.group(2) or ep.group(4)))
                    yield item
                except Exception as e:print("WARN_ARCHIVE_ITEM",ident,type(e).__name__,flush=True)
        except Exception as e:print("WARN_ARCHIVE_ROOT",collection,type(e).__name__,flush=True)

def discover(cfg):
    seen=set()
    roots=[];archive_roots=[]
    for line in Path("minhas_fontes_cine.txt").read_text(encoding="utf-8-sig").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):continue
        u=urllib.parse.urlsplit(line.split("|")[0].strip())
        if u.scheme=="https" and u.hostname=="commons.wikimedia.org" and u.path.startswith("/wiki/Category:") and not u.query and not u.fragment:
            roots.append(urllib.parse.unquote(u.path.split("Category:",1)[1]).replace("_"," "))
        elif u.scheme=="https" and u.hostname=="archive.org" and re.fullmatch(r"/details/[A-Za-z0-9_.-]+",u.path) and not u.query and not u.fragment:
            archive_roots.append(u.path.rsplit("/",1)[1])
        else:print("WARN_ROOT unsupported or unreviewed collection",flush=True)
    for src in cfg["sources"]:
        if not src.get("active") or src["type"]!="category_api":continue
        for category in list(dict.fromkeys(roots or src.get("categories",[])))[:8]:
            try:
                d=api(action="query",generator="categorymembers",gcmtitle="Category:"+category,gcmtype="file",gcmlimit=30,prop="imageinfo|categories",cllimit=200,iiprop="url|extmetadata|size|mime|sha1",iiextmetadatafilter="LicenseShortName|LicenseUrl|Artist|ImageDescription|ObjectName|Credit")
            except Exception as e:print("WARN_PROVIDER",category,type(e).__name__);continue
            for page in d.get("query",{}).get("pages",[]):
                if page["pageid"] in seen:continue
                seen.add(page["pageid"])
                cats={x["title"] for x in page.get("categories",[])}
                if not cats&LANG_CATS or "Category:License review needed" in cats:continue
                if "Category:Files from external sources with reviewed licenses" not in cats:continue
                info=page.get("imageinfo",[{}])[0]
                if not str(info.get("mime","")).startswith("video/") or not 0<info.get("size",0)<=80*1024*1024:continue
                m=info.get("extmetadata",{})
                def val(k):return clean(m.get(k,{}).get("value",""))
                lic=val("LicenseUrl").replace("http:","https:",1)
                if not re.fullmatch(r"https://creativecommons\.org/(?:licenses/(?:by|by-sa)/[234]\.0|publicdomain/zero/1\.0)/?",lic):continue
                author=val("Artist")
                if not author:continue
                u=urllib.parse.urlsplit(info["url"])
                if u.scheme!="https" or u.hostname!="upload.wikimedia.org" or not u.path.startswith("/wikipedia/commons/"):continue
                title=re.sub(r"\.(webm|ogv|mp4|mov)$","",page["title"].removeprefix("File:"),flags=re.I)
                category_name="Documentários" if any("documentar" in c.lower() for c in cats) else "Filmes"
                if any("monologue" in c.lower() for c in cats):category_name="Filmes"
                e={"id":"cine-"+hashlib.sha256(("commons:"+str(page["pageid"])).encode()).hexdigest()[:20],"source_id":str(page["pageid"]),"source_revision":info.get("sha1",""),"source":"wikimedia_commons","source_url":urllib.parse.urlunsplit((u.scheme,u.netloc,u.path,"","")),"rights_reference":"https://commons.wikimedia.org/wiki/"+urllib.parse.quote(page["title"].replace(" ","_"),safe=":"),"title":title,"description":val("ImageDescription"),"category":category_name,"license":val("LicenseShortName"),"license_url":lic,"author":author,"audio_language":"pt-BR" if "Category:Videos in Brazilian Portuguese" in cats else "pt","language_evidence":"Commons spoken-language category; metadata, not independent speech recognition"}
                episode=re.search(r"(?i)\b[ST](\d{1,2})\s*E(\d{1,3})\b|\btemporada\s*(\d+)\s*[-: ]*epis[oó]dio\s*(\d+)|\b(?:EP|epis[oó]dio)\s*(\d+)",title)
                if episode:
                    e["category"]="Séries";e["episode"]=int(episode.group(2) or episode.group(4) or episode.group(5));e["series"]=title[:episode.start()].strip(" -").casefold().capitalize()
                    if episode.group(1) or episode.group(3):e["season"]=int(episode.group(1) or episode.group(3))
                e["source_language_category"]=sorted(cats&LANG_CATS)
                e["creator_language_evidence"]=bool("Category:Files with closed captioning in Brazilian Portuguese" in cats and "Category:Rafael Baronesi" in cats)
                e["youtube_reviewed"]=any("YouTube" in c for c in cats) or "Category:Rafael Baronesi" in cats
                yield e
    yield from archive_discover(archive_roots)
def valid_range(url):
    try:
        raw,code,headers=req(url,1024,"bytes=0-1023")
        return code==206 and len(raw)==1024 and headers.get("Content-Range","").startswith("bytes 0-1023/")
    except Exception:return False
_language_model=None
def confirm_portuguese(path,duration,tmp):
    global _language_model
    from faster_whisper import WhisperModel
    if _language_model is None:_language_model=WhisperModel("tiny",device="cpu",compute_type="int8",cpu_threads=2)
    results=[]
    for i,at in enumerate([max(0,min(10,duration-25)),max(0,duration/2-12),max(0,duration-30)]):
        wav=tmp/("language-"+str(i)+".wav")
        run("ffmpeg","-nostdin","-y","-v","error","-ss",str(at),"-i",str(path),"-t","25","-vn","-ac","1","-ar","16000",str(wav),timeout=40)
        import wave,numpy as np
        with wave.open(str(wav),"rb") as handle:
            assert handle.getnchannels()==1 and handle.getsampwidth()==2 and handle.getframerate()==16000
            pcm=np.frombuffer(handle.readframes(handle.getnframes()),dtype="<i2").astype(np.float32)/32768.0
        segments,info=_language_model.transcribe(pcm,beam_size=1,condition_on_previous_text=False,vad_filter=True)
        spoken=" ".join(x.text for x in segments).strip()
        if len(spoken)<8:continue
        results.append((info.language,round(info.language_probability,3)))
    pt=sum(1 for lang,p in results if lang=="pt" and p>=0.70)
    other=any(lang!="pt" and p>=0.85 for lang,p in results)
    print("LANGUAGE_QA",results,flush=True)
    if pt<2 or other:raise ValueError("spoken Portuguese not confidently confirmed")
    return results
def make(e,tmp,max_duration):
    original=tmp/"source.webm"
    data,_,_=req(e["source_url"],80*1024*1024)
    original.write_bytes(data)
    d=json.loads(run("ffprobe","-v","error","-show_streams","-show_format","-of","json",str(original),timeout=25))
    duration=float(d["format"]["duration"]);assert 8<=duration<=max_duration
    audio=next(s for s in d["streams"] if s["codec_type"]=="audio")
    lang=audio.get("tags",{}).get("language","und").lower()
    if e.get("creator_language_evidence"):
        # Explicitly reviewed original creator, spoken Portuguese category and matching closed captions.
        # The generic muxer tag is not reliable; record provenance rather than claiming speech recognition.
        e=dict(e,language_evidence="Reviewed creator source, Portuguese spoken-language category and Brazilian Portuguese closed captions",language_qa="source_metadata_and_captions",source_audio_tag=lang)
    else:
        evidence=confirm_portuguese(original,duration,tmp)
        e=dict(e,language_evidence="Portuguese detected in multiple spoken-audio samples",language_qa=evidence,source_audio_tag=lang)
    target=tmp/"movie.mp4"
    run("ffmpeg","-nostdin","-y","-v","error","-i",str(original),"-map","0:v:0","-map","0:a:0","-vf","scale=640:360:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=640:360:(ow-iw)/2:(oh-ih)/2,fps=25","-c:v","libx264","-profile:v","baseline","-level","3.0","-pix_fmt","yuv420p","-preset","veryfast","-crf","25","-maxrate","400k","-bufsize","800k","-af","loudnorm=I=-19:TP=-3:LRA=7","-c:a","aac","-ar","44100","-ac","2","-b:a","80k","-metadata:s:a:0","language=por","-movflags","+faststart",str(target),timeout=240)
    meta=json.loads(run("ffprobe","-v","error","-show_streams","-show_format","-of","json",str(target),timeout=25))
    v=next(x for x in meta["streams"] if x["codec_type"]=="video");a=next(x for x in meta["streams"] if x["codec_type"]=="audio")
    assert v["codec_name"]=="h264" and "Baseline" in v["profile"] and v["width"]==640 and v["height"]==360 and a["codec_name"]=="aac"
    assert abs(float(meta["format"]["duration"])-duration)<2
    q=subprocess.run(["ffmpeg","-nostdin","-v","info","-ss","3","-i",str(target),"-t","4","-vf","blackdetect=d=2:pix_th=0.10","-af","silencedetect=n=-50dB:d=2","-f","null","-"],capture_output=True,text=True,check=True,timeout=25)
    if "black_start:" in q.stderr or "silence_start:" in q.stderr:raise ValueError("black or silent sample")
    digest=hashlib.sha256(target.read_bytes()).hexdigest();name=e["id"]+"-"+digest[:24]
    mp4=tmp/(name+".mp4");target.rename(mp4);poster=tmp/(name+".jpg")
    run("ffmpeg","-nostdin","-y","-v","error","-ss","3","-i",str(mp4),"-frames:v","1","-vf","scale=320:180",str(poster))
    assert 1000<poster.stat().st_size<=262144
    run("gh","release","upload",TAG,str(mp4),str(poster),"--repo",REPO,"--clobber",timeout=120)
    origin=ROOT+mp4.name
    if not valid_range(origin):raise ValueError("public byte ranges unavailable")
    return dict(e,origin_url=origin,poster_origin=ROOT+poster.name,video_codec="h264",profile=v["profile"],audio_codec="aac",width=640,height=360,duration=round(duration,2),sha256=digest,size_bytes=mp4.stat().st_size,validation="runner_probe",changes="Converted to H.264/AAC 360p; normalized audio; generated preview",description=(e["description"][:260]+" | "+e["author"]+" · "+e["license"]).strip(" |")[:400])
def main():
    parser=argparse.ArgumentParser();parser.add_argument("--discover-only",action="store_true");args=parser.parse_args()
    cfg=json.loads(Path("config.json").read_text(encoding="utf-8"))
    candidates=list(discover(cfg))
    print("DISCOVERED",len(candidates),flush=True)
    if args.discover_only:
        for i in candidates[:8]:print(i["id"],i["title"],i["audio_language"],i["license"])
        return
    path=Path("cine_catalog.json")
    try:old=json.loads(path.read_text(encoding="utf-8"))
    except Exception:old={"items":[]}
    items={x["id"]:x for x in old.get("items",[]) if x.get("audio_language") in ("pt","pt-BR") and x.get("origin_url","").startswith(ROOT)}
    try:run("gh","release","view",TAG,"--repo",REPO)
    except subprocess.CalledProcessError:run("gh","release","create",TAG,"--repo",REPO,"--title","CineDL - acervo licenciado em português","--notes","Conversões de mídia licenciada, com autoria e licença no catálogo. Reprodução sob demanda.","--latest=false")
    count=0;attempts=0
    for e in candidates:
        if count>=3 or attempts>=6:break
        prior=items.get(e["id"])
        if prior and prior.get("source_revision")==e["source_revision"] and valid_range(prior["origin_url"]):continue
        attempts+=1
        try:
            with TemporaryDirectory() as folder:items[e["id"]]=make(e,Path(folder),600)
            count+=1;print("APPROVED",e["id"],e["title"],flush=True)
        except Exception as ex:print("WARN_MEDIA",e["id"],type(ex).__name__,str(ex).splitlines()[0][:180] if str(ex) else "",flush=True)
    if not items:
        print("NO_APPROVED_ITEMS_PRESERVING_CATALOG");return
    rows=sorted(items.values(),key=lambda e:(e.get("series",e["title"]).casefold(),e.get("season",0),e.get("episode",0)))[:60]
    path.write_text(json.dumps({"schema":1,"status":"ready","storage":"metadata_only","audio_language":"pt","generated_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),"items":rows},ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
if __name__=="__main__":main()
