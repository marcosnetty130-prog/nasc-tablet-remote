#!/usr/bin/env python3
"""Supervise a private Cloudflare Quick Tunnel; publish only verified origins."""
import fcntl,os,re,subprocess,time
from pathlib import Path
from discovery_publisher import verify_health
BASE=Path.home()/"nasc-twist"
HOST=re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
def atomic(path,text):
    p=path.with_suffix(".incoming")
    p.write_text(text)
    p.chmod(0o600)
    os.replace(p,path)
def live(pid):
    try:
        args=(Path("/proc")/str(pid)/"cmdline").read_bytes()
        return b"cloudflared" in args and b"127.0.0.1:8791" in args
    except OSError:return False
def main():
    os.umask(0o077)
    lock=(BASE/"logs/cloudflare_supervisor.lock").open("a")
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:return
    first=True
    while True:
        p=None
        try:
            pid=0;log=None
            trial=BASE/"cloudflared_trial.pid"
            if first and trial.is_file():
                try:
                    pid=int(trial.read_text())
                    if live(pid):log=BASE/"logs/cloudflared_trial.log"
                except (ValueError,OSError):pass
            first=False
            if log is None:
                log=BASE/"logs/cloudflared_active.log"
                with log.open("w") as f:
                    p=subprocess.Popen(["cloudflared","tunnel","--no-autoupdate","--protocol","http2","--url","http://127.0.0.1:8791"],stdin=subprocess.DEVNULL,stdout=f,stderr=f)
                pid=p.pid
            origins=[]
            for _ in range(30):
                origins=HOST.findall(log.read_text(errors="replace"))
                if origins or not live(pid):break
                time.sleep(2)
            if not origins:raise RuntimeError("origin_missing")
            origin=origins[-1]
            failures=0
            while live(pid):
                try:
                    verify_health(BASE,origin)
                    atomic(BASE/"config/cloudflare_origin",origin+"\n")
                    if failures or not (BASE/"config/cloudflare_ready").exists():print("CLOUDFLARE_HEALTH_OK",flush=True)
                    atomic(BASE/"config/cloudflare_ready",str(int(time.time())))
                    failures=0
                except Exception as e:
                    failures+=1
                    print("CLOUDFLARE_HEALTH_RETRY",type(e).__name__,failures,flush=True)
                    if failures>=3:break
                time.sleep(20)
        except Exception as e:print("CLOUDFLARE_RETRY",type(e).__name__,flush=True)
        finally:
            if p is not None and p.poll() is None:
                p.terminate()
                try:p.wait(timeout=5)
                except subprocess.TimeoutExpired:p.kill();p.wait()
        time.sleep(10)
if __name__=="__main__":main()
