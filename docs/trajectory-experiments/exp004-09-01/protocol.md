# EXP-004.09.01 — Contrato canônico de telemetria
Base: merge PR #23, 290ddd00430fa7ddac11a3474a6c54be4cbcc95f. SDK 0.3.0a5 congelado.
Hipótese: uma camada de admissão sem autoridade operacional identifica evidência estruturalmente inválida e preserva as avaliações do motor para entradas admissíveis.
Escopo: Gauge JSON sintético, uma janela de 10 s, quatro canais permitidos; não é Collector nem implementação OTLP geral. O adapter, simulador e configurações são snapshots locais da EXP-004.07, sem modificações. Fonte lógica atribuída no host (não autenticada). Relógio virtual no replay.
- COMPLETE: cobertura do contrato; não significa NORMAL. PARTIAL: faltas, amostras insuficientes, cobertura incompleta, atraso dentro da política ou janela incompleta. Encaminha evidência original, não imputa nem altera métricas; a política do SDK decide estado, histórico e recuperação.
- REJECTED: tamanho/JSON/schema/identidade/unidade/tempo inválidos, contagem fracionária, fração fora da faixa, numerador impossível ou razão contraditória. Nenhum evento emitido. Quarentena lógica por motivo e hash; persistência de payload rejeitado é responsabilidade do host futuro.
- Proveniência: SHA-256 dos bytes, semântica, configuração e política; ocasião de recebimento de origem externa ao payload. Hash não prova autenticidade. Nenhum dado real.
- Critérios prévios: todos os testes unitários passam; 7 cenários DES, seed inédita 105, 112 janelas; zero rejeições legítimas, zero divergências na avaliação temporal direta vs. admitida; registros permitem reconstruir bytes canônicos da simulação. Regressão do SDK e CI devem continuar verdes.
- Não implementar histogramas, temporality cumulativa, watermark/dedup durável, backpressure, autenticação ou Collector oficial nesta etapa.
- Razões de qualidade não são critérios autônomos de saúde ou recuperação; internals de reconstrução causal não são alterados.
