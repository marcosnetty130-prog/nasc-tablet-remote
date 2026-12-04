"""Dedicated Everest playlists: no APK edits, no mixing of TV and VOD."""
import argparse, collections, json, pathlib, re, unicodedata, urllib.parse
import cine_catalog_store as store
ROOT=pathlib.Path(".")
PT={"por","pt","pt-br","pob","portuguese","português"}
BAD=re.compile(r"\b(ao vivo|show|tour|colet[aâ]nea|clipes?|videoclipes?|temporada completa|disco \d+|compil[aã]c[aã]o|trailer|teaser|podcast|karaoke|full album|music video|playlist)\b",re.I)
def norm(x):
    s=unicodedata.normalize("NFKC",str(x or ""))
    return re.sub(r"\s+"," ",s).strip().casefold()
def text(x):return re.sub(r'["\x00-\x1f\x7f]'," ",str(x or "")).strip()
def url(x,extension):
    try:
        u=urllib.parse.urlsplit(x)
        return u.scheme in ("http","https") and bool(u.hostname) and not (u.username or u.password or u.fragment or u.query) and not any(c.isspace() for c in x) and u.path.lower().endswith(extension)
    except (TypeError,ValueError):return False
def tv_reason(x):
    if not store.pt_tv(x):return "codec_ou_idioma"
    if x.get("id")!="sbt_news" and not re.search(r"\.br(?:@|$)",str(x.get("tvg_id","")),re.I):return "pais_nao_brasil"
    if norm(x.get("audio_language")) not in PT:return "idioma_nao_confirmado"
    if not url(x.get("selected_url") or x.get("url360") or x.get("url"),".m3u8"):return "url_incompativel"
    if not x.get("logo") and not x.get("poster"):return "logo_ausente"
    return None
def cine_reason(x):
    title=norm(x.get("title"))
    if not title or BAD.search(title):return "nao_e_filme_ou_episodio_individual"
    if x.get("kind")=="tv" or x.get("category") not in ("Filmes","Séries"):return "tipo_incorreto"
    if not store.pt_cine(x):return "contrato_tecnico_ou_audio"
    if not re.search(r"[a-zA-ZÀ-ÿ]{3}",str(x.get("title",""))) or re.search(r"[\U0001F100-\U0001F2FF]",str(x.get("title",""))):return "titulo_ou_coletanea_indefinida"
    # A CC label supplied by an Archive uploader is not proof that a studio release is reusable.
    # Independent publisher evidence is distinct from generic metadata.
    if not x.get("publisher_rights_verified") or not str(x.get("publisher_rights_reference","")).startswith("https://"):return "direitos_autoria_pendentes"
    if x.get("category")=="Séries" and not (x.get("series") and type(x.get("season")) is int and type(x.get("episode")) is int):return "episodio_sem_identidade"
    if x.get("language_evidence") not in ("audio_stream_tag","audio_manual_verified","publisher_audio_verified"):return "idioma_audio_nao_confirmado"
    if not url(x.get("origin_url") or x.get("url360"),".mp4"):return "url_incompativel"
    return None
def identity(x,kind):
    if kind=="tv":return str(x.get("tvg_id") or x["id"]).split("@")[0].lower()
    if x.get("category")=="Séries":return (norm(x.get("series")),x.get("season"),x.get("episode"))
    return (norm(re.sub(r"\s*\(\d{4}\)\s*$","",str(x.get("title","")))),str(x.get("year","")))
def partition(rows,kind):
    good=[];bad=[];seen=set()
    for x in rows:
        reason=(tv_reason if kind=="tv" else cine_reason)(x)
        key=identity(x,kind)
        if not reason and key in seen:reason="duplicado"
        if reason:bad.append({"id":x["id"],"title":x.get("title"),"reason":reason,"kind":kind});continue
        seen.add(key);good.append(x)
    return good,bad
def m3u(rows,kind):
    out=["#EXTM3U"]
    for x in sorted(rows,key=lambda r:(r.get("category",""),norm(r.get("title")))):
        logo=x.get("poster_cache") or x.get("logo") or x.get("poster_origin") or x.get("poster") or ""
        title=store.clean_title(x["title"])
        if kind=="cine":
            title=re.sub(r"(?i)\s*[•-]?\s*DVD Completo(?: em \d+ FPS| em HD)?","",title).strip()
        group=x.get("category","Outros")
        if kind=="cine" and group=="Filmes":group="Filmes / "+store.normalized_genre(x)
        elif kind=="cine":group="Séries / "+str(x.get("series",""))
        media=(x.get("selected_url") or x.get("url360") or x.get("url")) if kind=="tv" else (x.get("origin_url") or x.get("url360"))
        duration=-1 if kind=="tv" else int(float(x["duration"]))
        lang = ' tvg-language="pt-BR"' if x.get("language")=="pt-BR" or x.get("audio_language") in ("pt-BR","por","pt") else ""
        out.extend([f'#EXTINF:{duration}{lang} tvg-id="{text(x.get("tvg_id") or x["id"])}" tvg-name="{text(title)}" tvg-logo="{text(logo)}" group-title="{text(group)}",{text(title)}',media])
    return "\n".join(out)+"\n"
def atomic(path,data):
    path.parent.mkdir(parents=True,exist_ok=True);tmp=path.with_suffix(".incoming");tmp.write_text(data,encoding="utf-8",newline="\n");tmp.replace(path)
def run(root):
    tv,qt=partition(store.load(root/"channels_validated.json")["items"],"tv")
    cine,qc=partition(store.load(root/"cine_catalog_full.json")["items"],"cine")
    out=root/"playlists"
    # These are metadata-filtered candidates, not a claim of fresh VLC playback.
    atomic(out/"tv_br_prevalidada.m3u",m3u(tv,"tv"))
    atomic(out/"cine_ptbr_candidatos.m3u",m3u(cine,"cine"))
    audit={"schema":1,"tv_prevalidated":len(tv),"cine_eligible":len(cine),"tv_target":49,"cine_target":300,"tv_excluded":len(qt),"cine_excluded":len(qc),"fresh_probe":False,"physical_qa":False,"quarantine":qt+qc}
    atomic(out/"auditoria.json",json.dumps(audit,ensure_ascii=False,indent=2)+"\n")
    print("PLAYLIST_FILTER",len(tv),len(cine),dict(collections.Counter(x["reason"] for x in qt+qc)),flush=True)
    return audit
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--root",default=".");a=p.parse_args();run(pathlib.Path(a.root))
