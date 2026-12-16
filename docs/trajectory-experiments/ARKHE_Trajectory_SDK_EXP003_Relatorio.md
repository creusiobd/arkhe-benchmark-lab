# ARKHÉ SENTINEL — EXP-003 — Integrated Payment Trajectory Lab
Data: 16/12/2026. SDK avaliado: Trajectory SDK 0.3.0a1 (candidato local de EXP-002). Foco exclusivo em cartões. Nenhuma publicação, alteração de código remoto, configuração GitHub ou trabalho no Defensive SDK/Revenue Radar.

## Parecer executivo
PASS para integração local dos perfis, conservação de eventos, determinismo, separação de recusa comercial/técnica, regressão e tratamento de perda de evidência. Não demonstrou vantagem temporal sobre comparadores estáticos nos cenários de degradação ensaiados. Encontrado novo problema de interpretação de recuperação: persistência histórica de retry-budget mantém desvio após normalização dos sinais atuais. Não comprova produção, desempenho comparativo universal ou causalidade externa.

## Arquitetura e metodologia
Simulador discreto de autorização com 12 workers, fila FIFO de 200, timeout por tentativa 500ms, backoff 150ms, até três tentativas. Trabalho não cancelado após timeout: worker/queue pode continuar ocupado; completude tardia não cria segunda autorização. 1200 solicitações em 120s por execução, janela de 10s, horizonte 160s para drenar trabalho. Jitter determinístico por seed e identificador; sem PAN, PII, rede ou cartão real.
- SDK Transaction Journey e Channel Health separados, mesma biblioteca instalada. Config transacional experimental inclui terminal technical_response e capacidade 1500 trajetórias. Cards-channel original do EXP-002 sem alteração. Não existe novo motor.
- Métricas calculadas dos eventos: p95 de resultados lógicos concluídos na janela, fila final/peak/média, ocupação média ponderada pelo tempo, timeouts/tentativas resolvidas, retry/tentativas submetidas, falhas técnicas/resultados finais. Recusa legítima separada. Razão tentativas/solicitações na janela não é amplificação de coorte; coorte = total tentativas / total solicitações únicas. Dados indefinidos são nulos e omitidos do evento SDK.
- Comparadores próprios para este experimento: OR absoluto de p95 >1500ms, timeout >3%, falha técnica >2%; ampliado acrescenta fila>20, retry>3%, ocupação>90%. Mesmas observações, sem persistência. Se métricas faltantes e sem violação observada, unknown.
- Seeds 42,43,44; 7 cenários de simulação + repetição nominal com máscara parcial de telemetria = 24 execuções, 28.800 solicitações contabilizadas (incluindo 3 repetições nominais), 32.766 tentativas. Seeds não constituem amostra estatística representativa. Não houve ajuste de thresholds após os resultados. Avaliar alertas em janela de entrada até T+120s; não inferir recuperação de cauda sem amostras válidas.

## Resultados reproduzidos por seed
| Caso | Tentativas 42/43/44 | Falhas técnicas 42/43/44 | Primeiro SDK | Lead vs absoluto / ampliado |
|---|---|---|---|---|
| Nominal | 1200/1200/1200 | 0/0/0 | nenhum | N/A |
| Pico legítimo | 1200/1200/1200 | 0/0/0 | nenhum | N/A |
| Progressivo | 1972/1957/1970 | 375/366/374 | 50/40/40s | 0s/0s em todos |
| Abrupto | 1759/1756/1752 | 270/268/266 | 50/50/50s | 0s/0s em todos |
| Oscilação curta | 1200/1200/1200 | 0/0/0 | nenhum | N/A |
| Mudança de recusa comercial | 1200/1200/1200 | 0/0/0 | nenhum | N/A |
| Progressivo sem retry | 1200/1200/1200 | 360/363/361 | 40/40/40s | 0s/0s em todos |
| Ausência parcial de telemetria nominal | 1200/1200/1200 | 0/0/0 | nenhum | N/A |

9/9 execuções de degradação detectadas; 0 alertas em 12 controles saudáveis configurados; 0 em 3 controles com perda parcial de evidência (não declarar saúde). Mesmo desempenho de lead neste experimento dos dois comparadores. Não extrapolar recall/FPR a produção.

## Experimento pareado de amplificação (seed 42)
| Indicador | Progressivo sem retry | Progressivo com retry |
|---|---:|---:|
| Solicitações únicas | 1200 | 1200 |
| Tentativas submetidas | 1200 | 1972 |
| Amplificação de coorte | 1,000 | 1,643 |
| Trabalho de workers (conclusões) | 1200 | 1523 |
| Rejeições de fila | 0 | 449 |
| Timeouts de tentativas | 360 | 698 |
| Fila máxima | 29 | 200 |
| Falhas técnicas terminais | 360 | 375 |
| Aprovações | 784 | 770 |
| Recusas comerciais | 56 | 55 |

+64,3% de tentativas submetidas, +26,9% de trabalho concluído em workers; não são a mesma grandeza. Mesmo volume de entrada, cenário de capacidade e seed. Retries contribuíram para amplificação e filas no modelo de não cancelamento; não inferir que desativá-los sempre melhora serviço real. Pico legítimo variou 5/20/5 req/s e ficou em 1200 tentativas, sem fila. Alteração comercial elevou recusas de 86 para 311 na seed42, sem falhas técnicas nem desvio do canal.

## EXP-F03 — Recuperação e memória da janela
No progressivo seed42, fila final=0 em T+80s (ocupação média ainda 90% naquela janela); em T+90s ocupação média ~10%, p95=160ms, comparadores normais. SDK ainda deviation (queue-rising, retry-budget), em T+100 a T+120 apenas retry-budget. A média de retries em janela 300s mantém sinais históricos, o que não é uma quebra do contrato atual; é uma lacuna semântica entre risco histórico, recuperação e estado presente. Não retunar nesta rodada. Próximo gate: contrato de recuperação com histerese e evidência recente, preservando trilha histórica e métricas longas; testar alertas tardios e recuperação sem suprimir degradação persistente.

## EXP-F04 — Integridade estrutural não é aprovação
As 28.800 transações tiveram conclusão estrutural normal (incluindo falhas técnicas explicitamente roteadas ao terminal técnico). Isso confirma a separação dos domínios: classificação de execução válida não afirma sucesso comercial. Host/consumidor deve apresentar outcome separadamente. Não somar estados normais como taxa de aprovação.

## Qualidade da telemetria
Máscara parcial em janelas T+50 a T+90. Última amostra completa T+40; SDK permanece normal dentro do limite de idade inclusivo (até T+60), sinaliza insufficient_evidence em T+70, volta normal em T+120 após retomada e aquecimento. Comparador baseline fica unknown desde T+50. Trata-se de uma tolerância explícita, não atraso universal. Host deve adaptar SLA por métrica/cadência.

## Validação técnica
- 12/12 testes do laboratório, 85/85 regressões do SDK (mesmos casos anteriores), wheel existente sem refatoração.
- Conservação: 1200 resultados terminais por execução, todas tentativas contabilizadas como conclusões de worker ou rejeições; teto do pool/fila respeitado; nenhum resultado duplicado.
- Repetição integrada progressivo seed42: registros completos de eventos e avaliações transacionais e de canal idênticos byte a byte. Hashes no replay.json.
- p95 de chamada ingest local por execução: transação 0,2079–0,2606ms; canal 0,1403–0,3781ms. RSS de pico do processo completo ~80,1 MiB, incluindo modelo, registros e matriz; não representa memória isolada do SDK. Modelo serial com relógio virtual, não benchmark TPS, concorrência ou latência de produção.
- Logs completos seed42; demais seeds, métricas e totais no CSV/JSON. SDK wheel e scripts presentes no arquivo.
## Próximo passo
EXP-004: formalizar semântica de recuperação, separar evidência recente e histórica, teste de contrato não regressivo de recuperação e medir lead frente a baselines competitivos em validação prospectiva. Depois OTel real, teste de capacidade, isolamento/latência em produção representativa. Evidência original dos 30s do AI Studio continua pendente. Não alterar versão oficial ou fechar issues com base no laboratório.
