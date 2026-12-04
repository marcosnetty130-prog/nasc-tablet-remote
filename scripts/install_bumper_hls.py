#!/usr/bin/env python3
"""Install a previously tested NASC bumper module with rollback on health failure."""
import pathlib,os,shutil,time,py_compile,subprocess
b=pathlib.Path.home()/"nasc-twist"
stage=b/"qa_expansion_20261204/bumper_hls_qa"
os.umask(0o077)
files=("lazy_bridge.py","bumper_hls.py")
marker=b/"config/enable_bumpers"
assert not marker.exists(),"already enabled"
assert not (b/"bumper_hls.py").exists(),"existing module must be preserved"
old=(b/"lazy_bridge.py").read_text()
anchor="        register(app,self)\n        return app"
replacement='        register(app,self)\n        if (self.base/"config/enable_bumpers").is_file():\n            from bumper_hls import register as register_bumpers\n            register_bumpers(app,self)\n        return app'
assert old.count(anchor)==1
assert (b/"assets/bumpers/manifest.json").is_file()
assert old.replace(anchor,replacement)==(stage/"lazy_bridge.py").read_text(),"upstream differs from deployed source"
backup=b/"qa_expansion_20261204"/("bumper_deploy_backup_"+str(int(time.time())))
backup.mkdir(mode=0o700)
shutil.copy2(b/"lazy_bridge.py",backup/"lazy_bridge.py")
assert (backup/"lazy_bridge.py").read_bytes()==(b/"lazy_bridge.py").read_bytes()
for f in files:
    tmp=b/(f+".incoming")
    shutil.copy2(stage/f,tmp)
    py_compile.compile(str(tmp),doraise=True)
try:
    for f in files:os.replace(b/(f+".incoming"),b/f)
    marker.write_text("enabled\n")
    p=subprocess.run(["bash","restart.sh"],cwd=b,capture_output=True,text=True,timeout=20)
    if p.returncode or "HEALTH_OK" not in p.stdout:raise RuntimeError("proxy restart or health failed")
    print("BUMPER_DEPLOY_OK",backup.name,flush=True)
except BaseException:
    marker.unlink(missing_ok=True)
    tmp=b/"lazy_bridge.py.restore";shutil.copy2(backup/"lazy_bridge.py",tmp);os.replace(tmp,b/"lazy_bridge.py")
    subprocess.run(["bash","restart.sh"],cwd=b,capture_output=True,timeout=20)
    raise
