#!/usr/bin/env python3
"""Offline, reversible status bumpers for NASC Android API 16. No media URLs."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

SPECS = (
    ('loading_cine',854,480,15,'PREPARANDO SEU FILME...','Carregando buffer no servidor, aguarde alguns instantes'),
    ('tuning_tv',640,360,8,'SINTONIZANDO CANAL AO VIVO...','Otimizando imagem e som para o tablet'),
    ('fallback_offline',854,480,10,'SINAL INSTÁVEL NA ORIGEM','Tentando fonte alternativa automaticamente...'),
)

def run(args, timeout=120):
    p = subprocess.run(args,capture_output=True,timeout=timeout)
    if p.returncode:
        raise RuntimeError(p.stderr.decode(errors='replace')[:3000])
    return p.stdout

def probe(path):
    return json.loads(run(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)],20))

def validate(path,w,h):
    meta=probe(path)
    v=next(s for s in meta['streams'] if s['codec_type']=='video')
    a=next(s for s in meta['streams'] if s['codec_type']=='audio')
    assert (v['codec_name'],v['profile'],v['level'],v['pix_fmt'],v['width'],v['height'])==('h264','Constrained Baseline',30,'yuv420p',w,h),v
    assert (a['codec_name'],a['profile'],a['sample_rate'],a['channels'])==('aac','LC','44100',2),a
    return meta

def generate(target,font):
    os.umask(0o077)
    target=target.resolve();target.parent.mkdir(parents=True,exist_ok=True)
    if target.exists():raise FileExistsError(f'Preserving existing output: {target}')
    stage=Path(tempfile.mkdtemp(prefix='.bumpers-',dir=target.parent))
    results={}
    try:
        for name,w,h,seconds,title,subtitle in SPECS:
            directory=stage/name;directory.mkdir()
            path=stage/(name+'.mp4')
            margin=round(w*.10);panel_w=w-2*margin;px=margin+round(w*.06);pw=w-2*px
            title_y=round(h*.37);sub_y=round(h*.50);bar_y=round(h*.64)
            # Text files avoid filter parsing errors from commas and accents.
            tt=stage/'title.txt';st=stage/'subtitle.txt';tt.write_text(title,encoding='utf-8');st.write_text(subtitle,encoding='utf-8')
            filters=[f'drawbox=x={margin}:y={round(h*.25)}:w={panel_w}:h={round(h*.50)}:color=0x161B22:t=fill',
                     f'drawbox=x={margin}:y={round(h*.25)}:w={panel_w}:h={round(h*.50)}:color=0x30363D:t=1',
                     f"drawtext=fontfile='{font}':textfile='{tt}':fontcolor=0xF59E0B:fontsize={round(w*.036)}:x=(w-tw)/2:y={title_y}",
                     f"drawtext=fontfile='{font}':textfile='{st}':fontcolor=0xF0F6FC:fontsize={round(w*.021)}:x=(w-tw)/2:y={sub_y}",
                     f'drawbox=x={px}:y={bar_y}:w={pw}:h=10:color=0x30363D:t=fill']
            if name=='loading_cine':
                for n in range(30):
                    x=px+pw*n//30; width=px+pw*(n+1)//30-x
                    filters.append(f"drawbox=x={x}:y={bar_y}:w={width}:h=10:color=0xF59E0B:t=fill:enable='gte(t,{n*seconds/30:.2f})'")
            else:
                for n in range(4):
                    x=px+pw*n//4;width=pw//4
                    filters.append(f"drawbox=x={x}:y={bar_y}:w={width}:h=10:color=0xF59E0B:t=fill:enable='eq(mod(floor(t*2),4),{n})'")
            run(['ffmpeg','-hide_banner','-nostdin','-v','error','-filter_threads','1','-f','lavfi','-i',f'color=c=0x0D1117:s={w}x{h}:r=12','-f','lavfi','-i','anullsrc=r=44100:cl=stereo','-t',str(seconds),'-vf',','.join(filters),'-c:v','libx264','-profile:v','baseline','-level:v','3.0','-pix_fmt','yuv420p','-preset','ultrafast','-threads','1','-crf','27','-g','24','-keyint_min','24','-sc_threshold','0','-c:a','aac','-profile:a','aac_low','-b:a','32k','-ar','44100','-ac','2','-movflags','+faststart',str(path)])
            m=validate(path,w,h)
            assert path.stat().st_size<300000, path.stat().st_size
            assert abs(float(m['format']['duration'])-seconds)<.15
            run(['ffmpeg','-hide_banner','-nostdin','-v','error','-i',str(path),'-c','copy','-f','hls','-hls_time','2','-hls_list_size','0','-hls_playlist_type','vod','-hls_flags','independent_segments','-hls_segment_filename',str(directory/'seg%03d.ts'),str(directory/'index.m3u8')])
            segments=sorted(directory.glob('seg*.ts'))
            assert segments and '#EXT-X-ENDLIST' in (directory/'index.m3u8').read_text()
            for seg in segments:validate(seg,w,h)
            results[name]={'duration_seconds':float(m['format']['duration']),'mp4_bytes':path.stat().st_size,'ts_bytes':sum(p.stat().st_size for p in segments),'segments':len(segments),'width':w,'height':h,'video':'H.264 Constrained Baseline','level':'3.0','pixel_format':'yuv420p','audio':'AAC-LC (silent track)','sample_rate':44100,'channels':2,'fps':12}
            print(name,json.dumps(results[name],ensure_ascii=False),flush=True)
        tt.unlink();st.unlink()
        (stage/'manifest.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
        os.replace(stage,target)
        print('BUMPER_BUILD_OK',len(results),flush=True)
    except BaseException:
        print('STAGING_PRESERVED',stage,flush=True)
        raise

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--output',type=Path,default=Path.home()/'nasc-twist/assets/bumpers')
    p.add_argument('--font',type=Path,default=Path('/system/fonts/Roboto-Regular.ttf'))
    args=p.parse_args()
    if not args.font.is_file():p.error('Use --font with a local Roboto TTF path')
    for exe in ('ffmpeg','ffprobe'):
        if not shutil.which(exe):p.error(f'Missing {exe}')
    generate(args.output,args.font.resolve())
if __name__=='__main__':main()
