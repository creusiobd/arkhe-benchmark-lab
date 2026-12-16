# ARKHÉ SENTINEL — EXP-004.02 — Present State Integrity
16/12/2026. Baseline local 0.3.0a1, candidato local 0.3.0a2. Escopo exclusivo Trajectory SDK. Nenhuma publicação ou alteração remota.

## Implementação
Um único JourneyEngine, novo método opt-in assess_present(tenant_id, trajectory_id, policy, as_of=None), channel-only. Novo módulo puro arkhe_trajectory/present.py, sem relógio, rede, buffer ou execução de ações próprios. PresentPolicy/PresentRule explícitos, imutáveis e validados; PresentAssessment/SignalEvidence imutáveis, serializáveis, com configuration_hash e policy_hash, identidade, janela, idade, motivos, grupos e referências limitadas (truncamento explicitado). API e serializações ingest/check legados, transaction, journal, config, state preservadas. Perfil de exemplo card-channel-present v3 separado de card-channel-health v2, política 1. Versão SDK incrementada a 0.3.0a2 candidata, sem release. 
Estados UNKNOWN, NOMINAL, ANOMALOUS, DEGRADING, DEGRADED, CRITICAL; qualidade SUFFICIENT/PARTIAL/INSUFFICIENT. Regras com suporte de amostra, denominador e numerador coerentes, cobertura, limites de domínio; seis sinais iniciais agrupados em impacto, capacidade e amplificação. Crítico válido preservado com cobertura parcial; quorum conta grupos, não sintomas repetidos. Dois grupos em uma janela => DEGRADING, persistência dos mesmos grupos em dois buckets => DEGRADED; um grupo persistente com slope adverso recente => DEGRADING; senão ANOMALOUS. Slope de fila 3 buckets e 2 avaliações. Janelas de 10s, freshness global 20s inclusivo, ausência em bucket completo não herda valor anterior. Confirmações de recuperação e composição seguem pendentes.
Decisões técnicas para esta rodada: usar bucket UTC alinhado a Unix epoch, host informa duração, completude e suporte; conflitos entre eventos do mesmo bucket tornam o bucket inconclusivo; não mesclar parciais de fontes distintas. Histórico recente vem do estado existente, sem novo motor. A política fica explícita na chamada e identificada por hash separado; configuração do canal não muda para versões anteriores. As consultas históricas com perda de contexto podem retornar UNKNOWN conservadoramente; não há reconstrução completa de políticas/estado passado após retenção/evicção. API temporal nova não é journalizada nesta etapa. Regras atuais compartilham freshness de política; parametrização de freshness por regra nesta API, P99, memória contextual, episódio, recuperação, mitigação automática e envelope composto não são declarados implementados.

## Evidência de testes
- RED: import do módulo ausente falha antes da implementação (erro de coleta, não 28 falhas individuais).
- GREEN inicial 113/113 = 85 anteriores + 28 novos. Após testes de fronteira 121/121 = 85 + 36.
- Wheel instalado em ambiente isolado sem rede: 121/121. Primeira tentativa do harness instalado falhou por cwd/configs e import tests incorretos (evidência preservada); cópia isolada de testes e configs corrigiu o harness, não os testes.
- Laboratório original: 12/12 com wheel candidato. Total 133 casos distintos (121 SDK + 12 lab), não contar repetição como testes adicionais.
- Legacy replay byte idêntico SHA256 43b4df20850ba6572215058891eb73bd6790a07d90fdf8ed74d77bfbb89086f8.
- Diário legado criado pelo wheel 0.3.0a1 e reaberto pelo candidato, status normal, hash f23a5492cf55fd69a07c094f73a1dbd1b1b863222110e0f3d753f3998d82d61f.
- Hashes dos arquivos originais e wheel 0.3.0a1 conferidos. Wheel + sdist locais construídos e instalação offline verificada.

## Replay da EXP-003
Reuso dos 24 casos gravados (não uma nova simulação nem holdout), 384 janelas incluindo cauda; 288 janelas de entrada. Adaptador adiciona suporte amostral de contagens registradas somente para métricas observáveis; não expõe contagens ocultadas na intervenção de perda de telemetria. Cobertura integral da ocupação é informação do simulador, não verificação independente. Mesmo cenário, seed e timestamps; rótulos de caso não chegam ao SDK. O legado manteve status e IDs dos findings em todas as 384 janelas. Duas repetições byte idênticas (hash em replay-proof.json).
| Cenário | Primeiro alerta original/baselines 42/43/44 | Novo primeiro DEGRADED/CRITICAL |
|---|---|---|
| Progressivo | 50/40/40s | 50/40/40s |
| Abrupto | 50/50/50s | 50/50/50s |
| Progressivo sem retry | 40/40/40s | 50/40/40s |
| 12 controles saudáveis | nenhum | nenhum |
| 3 intervenções de telemetria perdida | nenhum | nenhum |
9/9 degradações detectadas, 0/12 controles com alerta confirmado. Não usar como recall/FPR de produção.
Achado A: progressivo seed42, T+90 até T+120, novo presente NOMINAL enquanto avaliação histórica legada continua deviation. Evidência confirma separação sem alegar recuperação consolidada. 
Achado B: sem retry seed42, em T+40 falha técnica 2,083% (2/96) ultrapassou 2%, mas só um grupo em warning; novo ANOMALOUS, alerta confirmado T+50. Lead -10s vs ambos baselines. Demais 8 degradações 0s. Não alterar limiares para ocultar esse trade-off. Não há vantagem temporal primária demonstrada.
Achado C: três picos legítimos tiveram uma janela UNKNOWN cada (amostras abaixo de 50), sem alertas; 3 intervenções com perda de telemetria produziram UNKNOWN em 5 janelas cada (T+50–90), sem declarar NOMINAL nem recuperar memória. Comparação com EXP-003 difere porque o contrato novo exige completude do bucket, não reutiliza métricas ausentes em bucket recente.
Limites de engenharia experimentais; não generalizar. SDK continua consultivo. 26 vetores do contrato 004.01 não constituem suite integral já executada: esta rodada testa apenas estado presente; etapas históricas e recuperação exigem testes adicionais.

## Próxima etapa
EXP-004.03 — Historical Memory Integrity. Formalizar episódios, referências e cobertura limitada; manter janela histórica independente da classificação presente. Depois EXP-004.04 — recuperar sob carga e histerese; 004.05 composição e replay temporal durável; 004.06 novo laboratório prospectivo. PM-001, Defensive SDK e Revenue Radar fora do escopo. 
