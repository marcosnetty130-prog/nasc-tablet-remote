# Manutenção segura — NASC Everest

**Regra de ouro:** o DL Everest (Android 4.1.1 / API 16) é um cliente congelado. A evolução deve ocorrer no GitHub e no Positivo Twist, preservando o contrato JSON e o perfil dos players instalados. Nenhuma mudança é de risco zero.

## Checklist de bolso
1. Não reinstalar os quatro APKs de referência: TV Leve 3.1.3, CineDL 3.3.2, SkyTube 3.004 e TabletServer 1.2.9.
2. Antes de editar código/configuração no Twist: `bash ~/nasc-twist/backup_runtime.sh`; conferir `SNAPSHOT_OK`.
3. Acrescentar fontes autorizadas em staging no GitHub; validar com ffprobe/decodificação e preservar o último catálogo bom antes de promover.
4. Manter API 16, JSON retrocompatível, H.264 Baseline L3.0 / yuv420p + AAC-LC, TV/YouTube até 640×360, cinema até 854×480; testar antes de ativar.
5. Se falhar, reverter apenas a alteração problemática; verificar saúde, contagem, vídeo e áudio. Não apagar dados nem reinstalar APKs automaticamente.

## Adicionar fontes sem derrubar a produção
- Usar `custom_sources.json`, `minhas_fontes_cine.txt` e `minhas_fontes_tv.txt` quando presentes no contrato da versão implantada; adicionar linhas, não substituir o acervo existente. Preservar esquema, IDs e categorias.
- Somente fontes públicas com autorização adequada, domínio verificado e sem DRM/login/bypass. Um link público ou um ffprobe bem-sucedido não comprova direitos de distribuição.
- Twist deve descobrir, validar duração, idioma PT-BR (dublado/nacional/legendas quando suportadas), streams de áudio/vídeo e conversão; separar candidatos de ativos. Não promover links quebrados, não sobrescrever recibos válidos por falhas temporárias.
- Preservar `catalog_index.json` e `catalog/source_ledger.json`. Escritas atômicas e lock `catalog/ledger_write.lock`; não truncar nem remover arquivos ativos. Conferir contagens antes/depois e uma amostra de reprodução.
- Não alterar rotas públicas dos aplicativos, chaves, descoberta dinâmica ou credenciais em commits. Manter prioridade de reprodução e worker somente em condições ociosas.

## Backup e rollback do servidor
O script local `~/nasc-twist/backup_runtime.sh` gera arquivos `runtime-*.tar.gz` em `~/nasc-runtime-snapshots/`, com SHA-256, permissão privada, índice/ledger consistentes sob lock e retenção dos três últimos snapshots verificados. Inclui scripts, configuração, catálogos, dados e bumpers; exclui cache de vídeo, logs, processos e backups antigos. Contém configurações privadas: nunca publicar o arquivo ou seu conteúdo.

```sh
bash ~/nasc-twist/backup_runtime.sh
bash ~/nasc-twist/backup_runtime.sh --list
bash ~/nasc-twist/backup_runtime.sh --verify runtime-AAAAmmddTHHMMSS-nnnnnnnnn.tar.gz
```

Rollback: em janela ociosa, verificar o snapshot selecionado; extrair em uma pasta de staging privada (não diretamente sobre a produção), comparar com o runtime e validar scripts com `python -m py_compile`. Restaurar atomicamente apenas os arquivos afetados, com o worker de escrita suspenso e lock do ledger para índice/ledger. Não restaurar credenciais antigas sem necessidade. Reiniciar apenas o serviço afetado via procedimento local homologado (por exemplo `restart.sh` para o bridge), verificar health, endpoints de catálogo e teste de reprodução. Se a mudança foi no GitHub, reverter o commit específico, sem reset destrutivo. O tempo de rollback depende do estado; não prometer 5 segundos. Não executar restauração automática de APK.

## Orçamento visual para Android 4.1.1
- Cores sólidas: #0D1117, #161B22, #F59E0B; evitar blur, elevation, sombras, gradientes complexos, transparências em cascata e animações de listas/grades.
- Capas redimensionadas no servidor ao tamanho real do card (ex.: 200×300); cache limitado, placeholders fixos, IDs estáveis e sem relayout contínuo.
- Testar qualquer mudança em emulador API 16 com 512 MiB–1 GiB de RAM antes de considerar instalação; testar boot, rolagem, memória, áudio, vídeo, falha de rede e retorno. Emulador não substitui validação física.
- Manter os APKs de referência e SHA256SUMS.txt no Acer em backup privado; cópia de recuperação no Everest apenas de APKs e checksums. A chave de assinatura fica protegida exclusivamente no Acer, nunca no GitHub ou em /sdcard.

## Funções futuras
Priorizar Python/FFmpeg no Twist: extratores autorizados, conversão, áudio, legendas e categorias JSON já suportadas pelo cliente. Uma nova função de UI pode exigir APK; não prometer compatibilidade sem teste. Canal opcional de atualização remota exigiria projeto separado, assinatura criptográfica do manifesto, verificação do certificado de assinatura APK, proteção contra downgrade, rollback e confirmação explícita. SHA-256 isolado não autentica autoria. Não está autorizado nem habilitado por este guia.
