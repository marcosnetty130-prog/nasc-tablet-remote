"""Bounded HLS manifest health check; used inside the isolated catalog runner."""
import json, socket, subprocess, sys, time, urllib.error, urllib.parse, urllib.request
def check(url):
    from validate_catalog import safe, Redirect
    start=time.monotonic()
    try:
        safe(url)
        if not urllib.parse.urlsplit(url).path.lower().endswith((".m3u8",".m3u")):
            return {"status":"PENDING_PROBE","reason":"not_hls_manifest"}
        req=urllib.request.Request(url,headers={"User-Agent":"Streaming-Nexus/1","Accept":"*/*"})
        with urllib.request.build_opener(Redirect()).open(req,timeout=3) as response:
            line=response.readline(256).decode("utf-8-sig",errors="replace").strip()
            if line!="#EXTM3U":return {"status":"QUARANTINE","reason":"invalid_m3u_header"}
            return {"status":"ATIVA","reason":"http_"+str(response.status),"latency_ms":round((time.monotonic()-start)*1000)}
    except socket.gaierror:return {"status":"QUARANTINE","reason":"dns_resolution_failed"}
    except urllib.error.HTTPError as e:return {"status":"QUARANTINE","reason":"http_"+str(e.code)}
    except (socket.timeout,TimeoutError):return {"status":"QUARANTINE","reason":"timeout_3s"}
    except urllib.error.URLError as e:
        return {"status":"QUARANTINE","reason":"dns_resolution_failed" if isinstance(e.reason,socket.gaierror) else "timeout_3s" if isinstance(e.reason,(socket.timeout,TimeoutError)) else "network_error"}
    except Exception as e:return {"status":"QUARANTINE","reason":type(e).__name__}
def bounded(url):
    # A separate process enforces the wall-clock bound, including DNS lookup.
    try:
        p=subprocess.run([sys.executable,__file__],input=json.dumps({"url":url}),capture_output=True,text=True,timeout=3.0,check=True)
        return json.loads(p.stdout)
    except subprocess.TimeoutExpired:return {"status":"QUARANTINE","reason":"timeout_3s"}
    except Exception:return {"status":"QUARANTINE","reason":"health_worker_error"}
if __name__=="__main__":
    print(json.dumps(check(json.load(sys.stdin)["url"])))
