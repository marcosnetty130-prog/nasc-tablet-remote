# Minhas fontes — NASC Everest

## Entrada
- [Filmes e séries](minhas_fontes_cine.txt)
- [Canais](minhas_fontes_tv.txt)
- [Autorizações e domínios](catalog/custom_sources.json)

Uma URL HTTPS pública por linha. Comentários iniciados por `#`, linhas vazias e duplicatas são ignorados. Não coloque credenciais, cookies, tokens, links assinados, parâmetros de consulta ou endereços privados no repositório público.

## Habilitação de novas fontes
Os TXT são lidos a cada ciclo do pipeline. Uma URL não comprova autorização de distribuição. Para fonte nova, insira uma regra habilitada em `txt_authorizations` no JSON, com referência verificável de autorização, domínios permitidos e tipo. A regra vale para a URL exata; `allow_txt_urls_on_hosts: true` é opt-in para outras URLs nos domínios explicitamente autorizados. Canais oficiais já revisados são reconhecidos pela URL exata.

Exemplo ilustrativo, não funcional até substituir os dados:
```json
{
  "id": "meu_acervo",
  "enabled": true,
  "kind": "cine",
  "url": "https://example.invalid/catalog.json",
  "allowed_hosts": ["example.invalid", "media.example.invalid"],
  "allow_txt_urls_on_hosts": true,
  "language": "pt-BR",
  "authorization": "authorized_download",
  "rights_reference": "Referência verificável da autorização do titular"
}
```

Para TV: `kind: tv`, `authorization: authorized_stream`; neste release o proxy de TV só admite domínios de emissoras já revisados na configuração do servidor.

## Compatibilidade
- MP4, MKV, M4V, MOV, WebM: download limitado, FFprobe e conversão local.
- M3U: entradas de mídia e metadados EXTINF.
- M3U8: seleção HLS pelo pipeline oficial de TV; para cinema, VOD MPEG-TS claro e finito, sem chaves ou DRM, dentro dos domínios autorizados.
- JSON: listas de itens e variantes de mídia, incluindo metadados de episódios.
- HTML: links estáticos e JSON-LD que descrevam arquivos de mídia; páginas exclusivamente JavaScript, login ou players proprietários podem precisar de adaptador específico.
- Internet Archive: resolução automática de páginas /details/ por extrator nomeado yt-dlp, somente após autorização da fonte e com filtro de domínios, seguida por FFprobe obrigatório.
- YouTube e outros extratores específicos não têm garantia de um MP4 progressivo compatível; o fallback YouTube existente continua restrito aos vídeos autorizados.

O áudio precisa estar etiquetado como português ou ter evidência de idioma explícita nos metadados do item. FFprobe não identifica o idioma de fala nem de legendas já gravadas nos pixels. Esta versão não aprova automaticamente áudio estrangeiro apenas porque o título menciona "legendado".

A fila mantém hash da URL, estado e recibo em `catalog/txt_ingest_receipt.json` no Twist. Entradas sem autorização ficam em revisão. Sondagens de TV e conversão de cinema são limitadas; a conversão continua usando o lock compartilhado e o limite de cache de 2 GiB com reserva de 4 GiB. Um teste isolado comprovou promoção, ledger, catálogo JSON/M3U e entrega MP4 por Range, além de uma sondagem real de TV oficial. Nenhum conteúdo sintético entrou no catálogo de produção.

Nenhum APK precisa ser alterado.
