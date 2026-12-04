"""Publish exactly one signed manifest via repository-scoped deploy key; never force push."""
import fcntl,json,os,shlex,stat,subprocess,tempfile
from pathlib import Path
REMOTE="ssh://git@ssh.github.com:443/marcosnetty130-prog/nasc-tablet-remote.git"
def publish_git(base,manifest):
    cfg=base/"config";key=cfg/"github_discovery_deploy";known=cfg/"github_discovery_known_hosts"
    for p in (key,known):
        if not p.is_file() or p.is_symlink() or stat.S_IMODE(p.stat().st_mode)&0o077:raise ValueError("unsafe_deploy_key_permissions")
    root=base/"discovery_publish.git"
    with (cfg/"discovery_git.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        env=dict(os.environ,GIT_TERMINAL_PROMPT="0",GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL="/dev/null")
        env.pop("SSH_AUTH_SOCK",None)
        env["GIT_SSH_COMMAND"]=" ".join(shlex.quote(x) for x in ["ssh","-F","/dev/null","-i",str(key),"-o","UserKnownHostsFile="+str(known),"-o","GlobalKnownHostsFile=/dev/null","-o","StrictHostKeyChecking=yes","-o","IdentitiesOnly=yes","-o","BatchMode=yes","-o","HostKeyAlgorithms=ssh-ed25519","-o","ConnectTimeout=8"])
        def call(args,data=None,extra=None,timeout=35):
            p=subprocess.run(["git","--git-dir="+str(root),*args],input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=dict(env,**(extra or {})),timeout=timeout)
            if p.returncode:raise RuntimeError("git_"+args[0]+"_failed")
            return p.stdout
        if not root.is_dir():
            root.mkdir(mode=0o700)
            call(["init","--bare"])
        payload=(json.dumps(manifest,indent=2)+"\n").encode()
        for attempt in range(3):
            call(["fetch","--depth=1","--no-tags",REMOTE,"refs/heads/main"],timeout=90)
            head=call(["rev-parse","FETCH_HEAD"]).decode().strip()
            with tempfile.TemporaryDirectory(prefix=".discovery-index-",dir=cfg) as td:
                index={"GIT_INDEX_FILE":str(Path(td)/"index")}
                call(["read-tree",head],extra=index)
                blob=call(["hash-object","-w","--stdin"],payload).decode().strip()
                call(["update-index","--add","--cacheinfo","100644,"+blob+",server_discovery.json"],extra=index)
                tree=call(["write-tree"],extra=index).decode().strip()
                oldtree=call(["rev-parse",head+"^{tree}"]).decode().strip()
                if tree==oldtree:return head
                commit=call(["-c","user.name=NASC Twist Discovery","-c","user.email=nasc-discovery@users.noreply.github.com","commit-tree",tree,"-p",head,"-m","Refresh signed Twist discovery origin"]).decode().strip()
                # Explicit guard: only the public manifest may be changed.
                paths=call(["diff-tree","--no-commit-id","--name-only","-r",head,commit]).decode().splitlines()
                if paths!=["server_discovery.json"]:raise RuntimeError("unexpected_publication_paths")
                if call(["show",commit+":server_discovery.json"])!=payload:raise RuntimeError("manifest_content_mismatch")
                try:call(["push",REMOTE,commit+":refs/heads/main"],timeout=90)
                except RuntimeError:
                    if attempt==2:raise
                    continue
                return commit
        raise RuntimeError("publication_conflict")
