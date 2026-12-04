# Batch streaming release

On the Twist, from the existing Git checkout:

```sh
cd ~/nasc-twist && git pull --ff-only origin main && python scripts/batch_validate_catalog.py && python scripts/activate_catalog.py
```

The batch validator uses the local catalog and public metadata, with two worker
threads, a six-second ffprobe timeout per URL, and bounded discovery (three
pages per query, up to 750 additional Archive metadata records). It requires
HTTP 200 and decoded audio/video samples, not just stream headers. It respects
the existing publisher and declared-license filters. It does not certify
rights, dubbed speech, a full movie, or physical Everest playback. A successful
receipt is scoped to the exact URL hash and expires after 24 hours; provider
state is not promoted wholesale. Retired providers are not admitted. Local
receipts and previous JSON snapshots are under catalog/; do not commit them.

The M3U endpoints are /playlist/<token>/tv.m3u and
/playlist/<token>/cine.m3u. An authenticated request returns only items admitted
by the source ledger. HTTPS uses config/tunnel_origin (or config/https_origin); private
LAN requests use their private IPv4 origin. Validated external artwork is used
when available; a small generic local PNG is used otherwise. The token is never
written to Git or printed by the batch validator. The local activation helper
backs up the root runtime modules, installs the new scripts atomically, invokes the existing restart.sh or identified termux-services, and verifies both local and HTTPS M3U routes before printing the URLs. If a route fails, the runtime modules are restored. It never restarts unrelated services.

The three versioned TS clips are static assets (about 411 KB total), with
H.264 Constrained Baseline Level 3.0 / yuv420p / AAC-LC 44.1 kHz stereo.
The startup playlist introduces the proper HLS discontinuity before media;
the sequence numbers remain monotonic as the FFmpeg window rolls. There is one retry with the fallback clip on initial failure in the standalone TS path. The existing optional segmented bumper middleware remains supported when its marker and assets are available. The existing one-stream
and 4 GB cache constraints remain in place. A physical API 16 playback test
is required to establish legacy-client compatibility, particularly HTTPS
and HLS refresh during startup.

Regenerate the clips with python scripts/generate_bumpers.py; a local TTF is
required, with Pillow as a fallback if drawtext is unavailable. No media
downloads or new permanent movie cache are created.
