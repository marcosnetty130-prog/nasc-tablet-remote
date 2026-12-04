# NASC Everest — recibo de execução 2026-12-04
**RELEASE_BLOCKED.** Sem alteração de APK, layout, cores, SkyTube 3.004 ou publicação de token.
## Fontes cadastradas e inventariadas
11 fontes; contagens de IDs dentro de cada lista, não somáveis como canais brasileiros elegíveis.
| Fonte | IDs observados | HTTP / estado |
|---|---:|---|
| iptv_org_br | 388 | 200; 7 admitidos |
| brito219 | 340 | 200; somente descoberta |
| ramys_cine | 0 | ValueError |
| ramys_br01 | 0 | ValueError |
| ramys_br02 | 0 | 200; nenhum ID reconhecido |
| ramys_br03 | 0 | 200; nenhum ID reconhecido |
| ramys_br04 | 0 | 200; nenhum ID reconhecido |
| pluto | 2666 | 200; somente descoberta, lista global |
| free_tv | 2130 | 200; somente descoberta, lista global |
| samsung_br | 3 | 200; somente descoberta |
| archive_pt | 146 candidatos | 24 admitidos; zero erros de consulta no run anterior |
Os índices públicos e sincronizados contêm TV 7, cinema 24 filmes, séries 0, anime 0, desenho 0. YouTube 3 IDs previamente revisados, separados. Contagens de metadados, não homologação de 349 itens. Inventário: data/source_inventory.json. O cadastro não transforma lista pública de terceiros em autorização de reprodução. Adaptadores Stremio/anime/embed e atualização de JWT Pluto não foram implementados. Mantido gate por origem, agora associado ao source_id; fallback público sem aprovação não ativado.
## Evidência de QA
| Critério | Veredito e resultado literal |
|---|---|
| GitHub Actions | PASSOU run 47306015606 e 47306109141; corrigido fatal: empty ident name após concorrência no push |
| Sync IDs | PASSOU ID_MERGE_QA_OK, SYNC_COUNT tv 7, SYNC_COUNT cine 24 |
| Deploy 8787 | PASSOU RELEASE_PREFLIGHT_OK / CATALOG_RELEASE_DEPLOY_OK |
| TV Câmara via LAN, amostra | PASSOU HTTP 200 manifesto e segmento, 21.12 s, H264 Constrained Baseline 640x360 yuv420p, AAC LC 44100 Hz estéreo |
| Latência menor que 15 s | FALHOU 21.12 s (anterior 38.42 s); início com 2 segmentos e janela contínua preservada |
| Segunda sessão distinta | PASSOU SECOND_SESSION_HTTP 409 |
| Cinema O Ébrio | FALHOU HTTP 409 durante TV; nova tentativa HTTP 502 em 0.08 s; Archive metadata HTTP 200 em consulta posterior |
| YouTube proxy | Evidência anterior recuperada: YT_MANIFEST_HTTP 200 SECONDS 81.01, YT_SEGMENT_HTTP 200, H264 Baseline 854x480 AAC-LC 44100. Origem Commons revisada; não yt-dlp real nem cliente físico |
| HTTPS health | PASSOU temporariamente HTTP 200 autenticado e 404 anônimo. Parser reconheceu app.lhr.life, ingresso deixou de depender de forwarded proto. |
| HTTPS vídeo | FALHOU curl exit 56. Literal do provedor: requests to your tunnel have been slowed by 60 seconds in the past 1 minutes. upgrade to a paid plan to unlock your bandwidth. Depois TUNNEL_RETRY URLError / CalledProcessError; arquivo de origem ativa ausente. |
| CineDL 3 títulos 60 s com áudio | NÃO EXECUTADO: catálogo legado e HTTP 502 no piloto |
| TV Leve 5 canais com áudio | NÃO EXECUTADO: interface ainda mostra 9 itens legados; uma amostra no servidor apenas |
| SkyTube vídeo físico | NÃO EXECUTADO nesta rodada; APK intacto |
| Abrir três apps em sequência | NÃO HOMOLOGADO nesta rodada: TV e Cine retomaram Activity, dump de Cine retornou erro; SkyTube não retestado |
| Troca de rede Wi-Fi | NÃO EXECUTADO |
| Wi-Fi desligado 2 min e retomada | NÃO EXECUTADO |
| Reboot físico Twist | NÃO EXECUTADO; boot hook existente, reinício controlado do serviço passou |
| Estabilidade tela apagada | FALHOU: voltou a perder associação; ping local 2.15ms, whitelist e keepalive ativos |
| Gateway dinâmico | BLOQUEADO: /proc/net/route Permission denied / Cannot bind netlink socket: Permission denied no Termux |
| Capas otimizadas locais | PENDENTE; poster_optimizer existente, não aplicado a este catálogo |
| TLS API16/mDNS/hostname fixo | PENDENTE; túnel gratuito rotativo e instável |
| Proteção externa | Token e allowlist preservados, limite global de requisições autenticadas (30/min controle, 120/min segmentos), não SSRF completo para segmentos/redirects do FFmpeg. Sem exposição pública de ADB ou SSH |
Amostra ffprobe IPTV-org oficial: 1/1 canal amostrado (100% apenas desta amostra, não taxa da fonte inteira). Archive: 0 amostras de segmento no teste atual; demais fontes: não sondadas.
## Contrato do cliente
O Everest roda o binário everest-fetch-armv7 sob nasc.tabletserver e usa feeds antigos. O código Go de 8081 ainda resolve mídia antiga; o cliente de cinema usa rotas .mp4 e o novo serviço entrega HLS. Adaptar o intermediário com teste no aparelho é necessário antes da troca. Não foram substituídos índices antigos do cliente nem APKs.
## Commits da operação
- e6f604efbeb708e222c63073f828dcd0b46717e8 fontes/paginação config
- ea68b39d09953156a16f4ef84ea07cc539c69815 descoberta Archive
- 90c326e619fdcd1c464ce8cb0890eff672530d6b inventário
- f0a577670f4c7d165e593f403128532836a3e5c2 merge IDs
- 9b8f34b9335bc7e4d6b76d2f4855efa7194d2ef0 workflow
- af90802283419886485086cc4455e525c8c9b25c parser
- af4ebbee6fe3de339e54e20a0f41f1bc70a264ea hostname
- 73a03dd9046a267bc4511a7879356d6018117adf identidade Git
- 7cbb0cc378e8c428028fd99cf7f010795a15e399 política por fonte
- ae8632838e9f891c76d72febd00344547036991e validação sync
- 586e2ac8f3d3a812772c7fd4f152d03b6070d1c0 HTTP 409
- 82f17d9a069eb51ed39577b942c970b03e87f59a CODECS
- 2faeca9385060b06e099dad0a79c43144d852357 buffer e validação segmento
- db8c1b9ccfec0f79fdc93303b968c7aaf4efa743 diagnóstico SSH
- 17275944d4caca8074bbbbdaf3451730a5b34c25 app.lhr.life
- bf4c2b61e18d218b7b627bd8c64732317e5c3c63 ingresso autenticado
Recibos locais: ~/nasc-twist/catalog/source_inventory.json, release_acceptance.json, release_acceptance_cine.json, https_acceptance.json; logs/tunnel_watchdog.log. Backups antes de substituir módulos. Custo adicional zero. Não publicar URL rotativa, token ou M3U privada.
