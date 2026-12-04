#!/usr/bin/env python3
"""Generate tiny, pre-encoded HLS status clips; never transcode on request."""
import argparse,json,os,shutil,subprocess,tempfile
from pathlib import Path
SPECS={"loading_cine":(854,480,15,"PREPARANDO SEU FILME...","Carregando buffer"),"tuning_tv":(640,360,8,"SINTONIZANDO CANAL AO VIVO...","Preparando imagem e som"),"fallback_offline":(640,360,10,"SINAL INSTÁVEL NA ORIGEM","Reconectando...")}
def run(args,cwd=None):
    p=subprocess.run(args,cwd=cwd,capture_output=True,timeout=120)
    if p.returncode:raise RuntimeError(p.stderr.decode(errors="replace")[-1500:])
    return p.stdout
def font_path():
    for p in (Path("/system/fonts/Roboto-Regular.ttf"),Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),Path("C:/Windows/Fonts/arial.ttf")):
        if p.is_file():return p
    raise FileNotFoundError("A local TTF is required; pass --font")
def verify(path,w,h,seconds):
    d=json.loads(run(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(path)]))
    v=next(s for s in d["streams"] if s["codec_type"]=="video")
    a=next(s for s in d["streams"] if s["codec_type"]=="audio")
    if (v["codec_name"],("Constrained Baseline" if str(v["profile"])=="578" else v["profile"]),v["level"],v["pix_fmt"],v["width"],v["height"])!=("h264","Constrained Baseline",30,"yuv420p",w,h):raise ValueError("video contract: "+repr((v["codec_name"],v["profile"],v["level"],v["pix_fmt"],v["width"],v["height"])))
    if (a["codec_name"],("LC" if str(a["profile"])=="1" else a["profile"]),a["sample_rate"],a["channels"])!=("aac","LC","44100",2):raise ValueError("audio contract: "+repr((a["codec_name"],a["profile"],a["sample_rate"],a["channels"])))
    if abs(float(d["format"]["duration"])-seconds)>.25:raise ValueError("duration")
    return {"duration":float(d["format"]["duration"]),"bytes":path.stat().st_size,"width":w,"height":h}
def generate(output,font):
    output=output.resolve();output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".nasc-bumpers-",dir=output.parent) as temp:
        stage=Path(temp)
        shutil.copyfile(font,stage/"font.ttf")
        results={}
        for name,(w,h,seconds,title,sub) in SPECS.items():
            (stage/"title.txt").write_text(title,encoding="utf-8")
            (stage/"sub.txt").write_text(sub,encoding="utf-8")
            path=stage/(name+".ts")
            common=["-f","lavfi","-i","anullsrc=r=44100:cl=stereo","-t",str(seconds),"-c:v","libx264","-profile:v","baseline","-level:v","3.0","-pix_fmt","yuv420p","-preset","ultrafast","-threads","1","-crf","28","-g","24","-sc_threshold","0","-c:a","aac","-profile:a","aac_low","-ar","44100","-ac","2","-b:a","32k","-f","mpegts",path.name]
            start=["ffmpeg","-hide_banner","-nostdin","-y","-v","error","-filter_threads","1"]
            filters=f"drawbox=x=0:y={int(h*.6)}:w=iw:h={int(h*.3)}:color=0x161B22:t=fill,drawbox=x=0:y={int(h*.9)}:w=iw:h=ih:color=0xF59E0B:t=fill,drawtext=fontfile=font.ttf:textfile=title.txt:fontcolor=0xF59E0B:fontsize={int(w*.038)}:x=(w-tw)/2:y=(h-th)/2-12,drawtext=fontfile=font.ttf:textfile=sub.txt:fontcolor=0xF59E0B:fontsize={int(w*.025)}:x=(w-tw)/2:y=h*0.72"
            try:run(start+["-f","lavfi","-i",f"color=c=0x0D1117:s={w}x{h}:r=12"]+common[:-3]+["-vf",filters]+common[-3:],stage)
            except RuntimeError:
                from PIL import Image,ImageDraw,ImageFont
                im=Image.new("RGB",(w,h),"#0D1117");d=ImageDraw.Draw(im)
                d.rectangle((0,int(h*.6),w,int(h*.9)),"#161B22");d.rectangle((0,int(h*.9),w,h),"#F59E0B")
                for msg,y,size in ((title,int(h*.48),int(w*.038)),(sub,int(h*.74),int(w*.025))):
                    f=ImageFont.truetype(str(font),size);d.text((w//2,y),msg,font=f,fill="#F59E0B",anchor="mm")
                im.save(stage/"frame.png")
                run(start+["-loop","1","-framerate","12","-i","frame.png"]+common,stage)
            results[name]=verify(path,w,h,seconds)
        for name in SPECS:
            dest=output/(name+".ts")
            if dest.exists():shutil.copy2(dest,dest.with_suffix(".ts.previous"))
            os.replace(stage/dest.name,dest)
        print(json.dumps(results,ensure_ascii=False))
def main():
    p=argparse.ArgumentParser();p.add_argument("--output",type=Path,default=Path(__file__).resolve().parent.parent/"assets/bumpers");p.add_argument("--font",type=Path);a=p.parse_args();generate(a.output,(a.font or font_path()).resolve())
if __name__=="__main__":main()
