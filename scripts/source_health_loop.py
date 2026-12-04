"""Local non-network-listening supervisor; no concurrent duplicate sentinel."""
import fcntl,os,time
from pathlib import Path
from source_sentinel import run
def main():
    os.umask(0o077);base=Path.home()/"nasc-twist"
    with (base/"catalog/source_sentinel.lock").open("a") as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return
        while True:
            try:run(base)
            except Exception as e:print("SOURCE_SENTINEL_FAILED",type(e).__name__,flush=True)
            time.sleep(900)
if __name__=="__main__":main()
