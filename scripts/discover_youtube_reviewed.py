"""Discover reviewed short-form sources exclusively for the authorized YouTube cache."""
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
        else:print("SOURCE_HANDOFF manual catalog adapter",flush=True)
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
