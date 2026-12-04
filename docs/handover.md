# NASC / Everest — handover operacional
Atualização: 2026-12-04. Estado: **RELEASE_BLOCKED**, PR #1 sem merge.
## Evidência do ambiente
- Twist Android 11, userspace ARMv7 (uname armv8l), acesso USB ADB no Samsung. IP LAN observado 192.168.0.81. O Wi-Fi perdeu associação com a tela apagada às 05:26:03, mesmo com WakeLock e keep-alive de 15 s.
- DL 1004 Android 4.1.1, acesso ADB 192.168.0.102:5555 no Acer.
- SSH daemon existente (PID 2853 no inventário), authorized_keys presente. O executor remoto rejeitou o comando SSH explicitamente; autenticação e porta 8022 não foram verificadas. Não se alterou a senha nem a política de autenticação; reserva DHCP não verificada.
- Inventário em ~/inventario.txt e resultado de curl/ffprobe em ~/QA.txt no Twist. ss/netlink negado pelo Android no contexto run-as. RAM disponível no inventário 355 MiB, armazenamento livre 16 G; swap existente 867 MiB (não criado nesta operação).
## Contratos existentes
| Interface | Contrato |
|---|---|
| Health | GET /health (LAN) |
| HLS | GET /stream/{token}/{id}/index.m3u8 e segNNNNNNNN.ts |
| YouTube | GET /yt/{token}?url=... (somente allowlist local) |
| Catálogo | GET /catalog/{token}/tv ou cine |
| Índices Lazy | data/catalog_tv.json, data/catalog_cine.json: schema/state/target/items |
| Apps API16 | Go fetch: channels_validated.json, cine_catalog.json, cine_catalog_playable.jsonl, youtube_feed.json; não consomem automaticamente os índices Lazy |
A árvore main tem 133 entradas. Revisão dirigida dos contratos e arquivos relevantes, não auditoria linha a linha de todo o acervo. O PR versiona stream_production_rc.py, ausente anteriormente do GitHub.
## QA observado
| App | Abriu? | Playback pelo Twist | Primeiro frame / codec |
|---|---|---|---|
| TV Leve | Sim, 9 itens na interface; clique SBT News abriu player | Não comprovado; fonte antiga | N/D |
| CineDL | Sim, 35 títulos; DVDs/shows e capas ausentes | Não; catálogo antigo divergente | N/D |
| SkyTube DL | Sim, abas carregadas | Não comprovado | N/D |
O teste independente no proxy ativo (não no player do DL) confirmou TV Câmara: manifesto HTTP 200 em 38,42 s, segmento HTTP 200 de 303432 bytes, H.264 Constrained Baseline 640x360, AAC LC 44100 Hz. Token inválido HTTP 404 no servidor ativo; 401 no teste da branch. Não houve medição de filme, série e desenho no DL, nem failover de provedores comprovado.
CI do PR: https://github.com/marcosnetty130-prog/nasc-tablet-remote/actions/runs/47299385215 — oito testes aprovados, primeiro segmento sintético 6,03 s; gate reprovado (3/49 TV, 24/300 Cine, HTTPS externo ausente). Não confundir latência de fixture com latência real.
## Reinício sem tela
Pelo notebook Samsung, com USB ADB autorizado, usar o serial do Twist (confira adb devices). O start.sh existente é idempotente, preserva WakeLock e só inicia se health falhar. Use o comando de diagnóstico/reinício abaixo no ambiente autorizado, não exponha ADB nem SSH externamente.
```sh
adb -s T770KSFMB2111004313 shell run-as com.termux /data/data/com.termux/files/usr/bin/bash files/home/nasc-twist/start.sh
adb -s T770KSFMB2111004313 shell run-as com.termux /data/data/com.termux/files/usr/bin/curl -fsS --max-time 5 http://127.0.0.1:8787/health
adb -s T770KSFMB2111004313 shell run-as com.termux cat files/home/QA.txt
```
Se Wi-Fi perder associação, verifique cmd wifi status e dumpsys wifi antes de alterar configurações. A varredura manual reconectou, mas não resolveu a causa. Se health está OK e o vídeo não abre, confira contagem, origem e logs; nunca publique token/playlist privada em GitHub público. Se o túnel falhar, verifique logs/tunnel_watchdog.log (sem imprimir chaves); estado atual não homologado. Não substitua catálogo válido por lista vazia. Para fontes indisponíveis, atualize config/catalog_sources.json com origens oficiais/permitidas; execute workflow lazy_catalog e valide recibos antes de promover. Os provedores de embed citados não foram ativados. Não há mudança de APK, cor, layout ou dados de aplicativos nesta rodada.
## Critérios de liberação
49/300 efetivamente elegíveis; transporte externo autenticado HTTP 200 e dois streams reais; isolamento de destinos privados inclusive redirecionamentos/segmentos; teste físico de filme, série e desenho, estabilidade de 10 min com tela apagada e integração real dos apps. A branch não deve ser implantada/mesclada enquanto os critérios falharem.
