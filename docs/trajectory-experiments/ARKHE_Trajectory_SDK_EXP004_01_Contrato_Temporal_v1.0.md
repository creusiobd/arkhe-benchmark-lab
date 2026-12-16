# ARKHÉ SENTINEL — EXP-004.01
## Temporal Domain Contract v1.0 — especificação candidata
Data: 16/12/2026 | Responsável pela visão: C_Kizua | Escopo: Trajectory SDK
Baseline local: 0.3.0a1 (EXP-002), laboratório EXP-003. Documento normativo proposto para implementação incremental; não é uma release do SDK nem declaração de conformidade do código atual.

## 1. Objetivo e não objetivos
Distinguir estado presente, memória histórica e recuperação sem alterar a identidade do JourneyEngine nem o domínio transacional. O SDK observa, interpreta e produz evidências; não autoriza pagamentos, executa mitigação automática ou encerra incidentes. Defensive SDK congelado até fevereiro de 2027, Revenue Radar fora do escopo. PM-001 e GitHub não são alterados nesta etapa.

### Evidência da necessidade
Em EXP-003, progressivo seed 42, a janela global de 300s sustenta findings históricos mesmo após sinais atuais retornarem a valores nominais:
| T+s | Fila final | Ocupação média | P95 ms | Retry % | Timeout % | Falha técnica % | Status atual 0.3.0a1 |
|---:|---:|---:|---:|---:|---:|---:|---|
| 70 | 200 | 100 | 1330 | 66,67 | 27,87 | 100 | deviation |
| 80 | 0 | 90,21 | 1830 | 62,78 | 46,82 | 72,38 | deviation |
| 90 | 0 | 9,97 | 160 | 0 | 0 | 0 | deviation |
| 100 | 0 | 9,87 | 160 | 0 | 0 | 0 | deviation |
| 110 | 0 | 9,87 | 159 | 0 | 0 | 0 | deviation |
| 120 | 0 | 9,90 | 160 | 0 | 0 | 0 | deviation |
Em 90s: queue-rising e retry-budget. 100–120s: retry-budget. Não é erro de cálculo demonstrado: a janela tem semântica de histórico, mas o resultado único não distingue risco atual de memória de pressão. Em 80s a fila já está vazia ao final, porém indicadores da janela ainda estão degradados: esvaziamento isolado não é recuperação.
Dados originais: EXP-003 evidence/windows.csv, evidence/raw/progressive/channel.jsonl; extrato e hashes no pacote contratual.

## 2. Mapeamento para o código existente
| Arquivo / contrato | Realidade em 0.3.0a1 | Evolução proposta |
|---|---|---|
| engine.py: JourneyEngine._evaluate | janela global, aggregate, freshness por regra, findings, status único | reutilizar validação e cálculo; separar janelas e compor avaliação temporal opt-in |
| config.py: JourneyConfig/ThresholdRule | configuração estrita, hash, escopos legacy/transaction/channel | versão de perfil distinta e bloco temporal explícito; regras com janela, função semântica e grupo de evidência |
| contracts.py: TrajectoryAssessment | normal/deviation/insufficient_evidence | preservar contrato legado; saída temporal versionada adicional, não mudar silenciosamente enum ou JSON |
| state.py: BoundedTrajectoryState | TTL por último toque, limite de eventos, tombstones; não é memória histórica infinita | retenção limitada, perda explícita; episódios/summary futuros com proveniência |
| journal.py | replay das operações existentes | incluir/reproduzir nova saída somente por versão explícita, sem reescrever diário legado |
| lab/evaluate.py (EXP-003) | envia taxas e métricas, não envia contagem amostral de cada taxa nem carga representativa | adaptador temporal versionado; incluir qualidade e suporte amostral, não inferir ausência como zero |
Escopo transaction permanece inalterado. Um mesmo JourneyEngine será reutilizado; componentes internos puros, sem relógio próprio ou chamadas de rede.

## 3. Vocabulário e semântica
PresentState: UNKNOWN, NOMINAL, ANOMALOUS, DEGRADING, DEGRADED, CRITICAL.
HistoricalContext: disponibilidade COMPLETE_WITHIN_HORIZON/PARTIAL/UNKNOWN e episódios com início observado, último desvio, pico, eventos de referência e categoria (choque, deriva, reincidência ou indeterminado). Não alegar cobertura anterior ao primeiro dado. Hipótese causal explícita separada de observação/correlação. Não exigir memória de 24h para avaliar presente.
RecoveryTrajectory: NOT_APPLICABLE (sem episódio conhecido e contexto suficiente), ACTIVE_DEGRADATION, DECELERATING, CONVERGING, RECOVERED, RELAPSE, UNKNOWN.
EvidenceQuality: SUFFICIENT, PARTIAL, INSUFFICIENT; flag de cobertura por dimensão/métrica; ausência, conflito, staleness, warm-up, truncamento, contexto perdido são motivos explícitos.
OperationalVerdict: NOMINAL, MONITOR_ANOMALY, DEGRADATION_EMERGING, DEGRADED, CRITICAL, RECOVERY_IN_PROGRESS, RECOVERED, RELAPSE, UNKNOWN. É diagnóstico consultivo, não autorização para ação.

## 4. Semântica de tempo e identidade
- Identidade: tenant_id + journey_id + journey_version + trajectory_id; configuration_hash fixa regras e janelas. Não combinar versões, tenants ou episódios de canais distintos.
- Event time em UTC e ingested_at separados. Proibir eventos futuros e relógio regressivo; manter limites de lateness, idempotência e conflito já existentes.
- Avaliação em t só usa event_time <= t e ingested_at <= t; na ingestão, separar evaluated_at (relógio do host) e watermark (maior event_time conhecido). Nenhum dado tardio reescreve uma avaliação já emitida. Replay reproduz ordem, operações e relógio; consulta histórica reconstrói apenas evidência disponível naquele instante, ou devolve UNKNOWN se retenção insuficiente.
- Buckets novos são [início, fim), identificados por intervalo completo, alinhado à origem configurada; event_time marca o fim do bucket. Não misturar gauge de fim de janela com contagem integral. Não contar dois eventos para mesmo intervalo como evidências independentes; conflitantes produzem qualidade parcial/insuficiente.
- Janela de presente: último bucket completo de 10s. Janela de tendência recente: 30s (três buckets contíguos); para slope usar métrica por segundo em tempos distintos, não apenas diferença absoluta. Janela histórica ativa: 300s, inclusive limite de idade conforme regras EXP-002. Confirmação: 30s cobertos por três buckets completos, contíguos e não sobrepostos, após início da normalização. Não contar chamadas check, duplicatas ou avançar relógio sem observações como novos intervalos.
- Freshness por métrica: 20s inicialmente, inclusive no limite. Presente pode indicar último estado conhecido dentro da tolerância, com idade explícita; recuperação exige buckets completos sem lacunas mesmo quando a última amostra ainda é fresh. Medições fora de ordem mais antigas que watermark não avançam nem retroagem confirmação já publicada; nova avaliação pode apontar evidência tardia/contraditória. Lateness acima do limite resulta em perda de contexto segundo contrato existente.
- check(t) reavalia idade sem aumentar confirmação; não confundir passagem do relógio com estabilidade observada. Se falta bucket durante confirmação, resetar contagem de continuidade; ausência não equivale a saúde.
- Retenção: 500 eventos / 10s = cerca de 83m20s de observações únicas antes de exceder capacidade (não garantia de uso contínuo; não há descarte individual automático). A TTL de 7200s atual mede inatividade da trajetória, não horizonte de série. Memória de 15min–24h é evolução futura; para além dos limites, usar resumos episódicos com cobertura, proveniência, versão e política explícita de retenção. Capacidade esgotada não autoriza fallback silencioso para nominal.

## 5. Política experimental v1 (não calibrada, congelar antes do próximo ensaio)
Valores iniciais de engenharia, não defaults de produção. Preservar thresholds comparativos de EXP-003 e não retunar após observar resultados. Novos critérios abaixo são hipóteses explicitamente separadas da avaliação científica de lead.
| Métrica | Unidade/denominador | Entrada warning (>) | Crítico (>) | Saída saudável (<=) |
|---|---|---:|---:|---:|
| p95_latency_ms | ms, resultados lógicos terminais | 600 (baseline 300 + 100%) | 1500 | 450 |
| timeout_rate | timeouts / tentativas resolvidas | 0,03 | 0,03 | 0,02 |
| technical_decline_rate | falhas técnicas / resultados terminais | 0,02 | — | 0,01 |
| queue_lag | itens pendentes no fim | 20 | — | 10 |
| worker_occupancy | ocupação média ponderada | 0,90 | — | 0,80 |
| retry_rate | retries / tentativas submetidas | 0,03 | — | 0,02 |
Queue slope warning >0,5 item/s; avaliar em três buckets recentes e duas avaliações consecutivas, não em histórico de 300s. Retry-budget médio de 300s preservado como finding histórico, não determina presente. Alteração de faixa entre entrada e saída é histerese: não basta cair abaixo da entrada para confirmar recuperação. Limites de fila/ocupação vêm do comparador ampliado; novos limites de saída são candidatos, sem evidência de ótima calibração.
Grupos (não independência estatística): impacto no serviço (latência, timeout, falha técnica), capacidade (fila, ocupação), amplificação (retries). Contar no máximo um voto por grupo. Latência/timeout/falha técnica podem ser manifestações do mesmo mecanismo.
Qualidade de amostra proposta: >=50 terminais para P95 e taxa técnica por bucket, >=50 tentativas resolvidas para timeout, >=50 submetidas para retry, cobertura integral do bucket de ocupação e gauge de fila de fim válido. Não usar P99 sem suporte apropriado. Taxas em [0,1], numeradores <= denominadores; P95 >=0; contagens inteiras não negativas; ocupação em [0,1]. Denominador zero significa indefinido. Campos/proveniência inconsistentes => UNKNOWN do sinal. P95 de percentis por janela não deve ser agregado por média para obter P95 global.
Carga representativa: >=50 solicitações únicas em cada bucket de 10s (metade da carga nominal 100/bucket; hipótese para este laboratório). Ausência de clientes não confirma recuperação. Uma operação real exigirá definição de capacidade/carga por domínio. Host deve prover contagens, intervalo, origem, cobertura e capacidade. Não incluir nomes de cenários, seeds ou rótulos de verdade no motor.

## 6. Regras de classificação do presente (ordem de precedência)
1. Se indicador crítico válido ultrapassa limite, CRITICAL imediatamente, mesmo se outros sinais ausentes: qualidade PARTIAL se cobertura incompleta. Preservar finding crítico separado do status legado que pode ser insufficient_evidence.
2. Se dois grupos válidos em warning na mesma janela e persistência de >=2 buckets consecutivos, DEGRADED; se os dois grupos ocorrem apenas na janela atual, DEGRADING. Um grupo válido persistente em duas janelas com tendência adversa recente comprovada => DEGRADING. Sem tendência suficiente, ANOMALOUS. Só usar sinal de slope recente com qualidade e persistência válidas.
3. Se warning isolado sem persistência, ANOMALOUS; cobertura parcial impede declaração de normalidade, mas não apaga desvio positivo já válido. Emitir evidência da cobertura.
4. Sem warning, mas cobertura obrigatória incompleta, UNKNOWN; se todos os sinais válidos dentro dos limites de entrada, NOMINAL. Faixa de histerese pode ser NOMINAL para presente, mas não atende à condição saudável de recuperação.
5. Quorum não substitui gravidade crítica individual nem conta sinais duplicados como votos adicionais. Regra de latência drift existente usa 2 observações; sua contribuição ao grupo é confirmada somente após persistência; primeira observação acima de 600 conta como candidato isolado, não finding confirmado.
Política deliberada: não prometer lead superior. Medir separadamente a primeira anomalia, degradação emergente, alerta confirmado e crítico, com comparadores fixados. Endpoint primário de lead será primeiro DEGRADED/CRITICAL; não comparar mera anomalia com alerta acionável de baseline.

## 7. Memória e máquina de recuperação
Episódio abre no primeiro DEGRADING/DEGRADED/CRITICAL com evidência válida; um ANOMALOUS isolado pode ser marco, não incidente confirmado. Guardar início observado (não causa), estado máximo, último desvio, métricas e referências; RECOVERED encerra episódio ativo, não elimina o histórico. IDs e timestamps derivados deterministicamente. Se houver perda de evidências do episódio, recuperação UNKNOWN mesmo se sinais presentes íntegros.
| Origem | Guarda, em ordem de precedência | Destino |
|---|---|---|
| NOT_APPLICABLE | presente DEGRADING/DEGRADED/CRITICAL | ACTIVE_DEGRADATION |
| ACTIVE_DEGRADATION | sinais de progresso em >=2 grupos em dois buckets contíguos, sem novo agravamento crítico/grave e fora da faixa saudável | DECELERATING |
| ACTIVE_DEGRADATION ou DECELERATING | bucket completo, seis sinais na faixa de saída, suporte amostral/carga válidos | CONVERGING (10s cobertos) |
| CONVERGING | demais buckets saudáveis contíguos | CONVERGING até 30s; RECOVERED ao atingir 30s |
| CONVERGING | condição de saída falha sem degradação emergente/crítica | DECELERATING se critério de progresso atendido; senão ACTIVE_DEGRADATION; contador=0 |
| DECELERATING/CONVERGING/RECOVERED | nova DEGRADING/DEGRADED/CRITICAL com evidência válida dentro do episódio ativo ou até 300s do fechamento | RELAPSE (crítico tem prioridade no veredito) |
| RELAPSE | persistência de degradação, ou estabilidade em observação | ACTIVE_DEGRADATION ou CONVERGING se primeiro bucket saudável |
| Qualquer recuperação ativa | falta de sinais, cobertura, carga ou contexto suficientes para avaliar evolução, sem nova degradação positiva | UNKNOWN, contador=0 |
| UNKNOWN | contexto recuperado e evidência de episódio anterior | ACTIVE_DEGRADATION ou CONVERGING de acordo com sinais; reiniciar contagem |
| RECOVERED | sem reincidência e com presente válido | RECOVERED até expirar horizonte de episódio recente; depois NOT_APPLICABLE |
| RECOVERED | degradação após horizonte de reincidência | novo ACTIVE_DEGRADATION, novo episódio |
Regras complementares: progresso de grupo exige pelo menos um sinal adverso anterior mover-se em direção à saída e nenhum sinal do grupo piorar além da tolerância instrumental configurada (zero antes de calibração); grupo saudável estável não conta como melhora; fila vazia sem normalização de erros não é recuperação. Para confirmar 30s, não exigir slope negativo durante faixa estável saudável. Recorrência não exige recuperação consolidada; distingue regressão após início de melhoria. Lacunas de telemetria interrompem confirmação, preservam início/último estado conhecido como memória; jamais inventar episódio anterior. A queda de load após incidente torna confirmação UNKNOWN, não recuperado.
OBS: na próxima etapa escrever testes de fronteira e refinar o critério de progresso com tolerâncias por unidade, sem otimizar o cenário observado.

## 8. Composição do veredito (prioridade explícita)
| Prioridade | Condição | Veredito |
|---:|---|---|
| 1 | presente CRITICAL com evidência crítica válida | CRITICAL, mesmo recuperação/qualidade parcial; preservar RELAPSE se aplicável |
| 2 | recuperação RELAPSE e presente DEGRADING/DEGRADED | RELAPSE |
| 3 | presente DEGRADED | DEGRADED |
| 4 | presente DEGRADING | DEGRADATION_EMERGING |
| 5 | presente UNKNOWN | UNKNOWN |
| 6 | presente ANOMALOUS | MONITOR_ANOMALY (recuperação pode ainda estar em curso, exposta separadamente) |
| 7 | presente NOMINAL, episódio ativo e recuperação UNKNOWN | UNKNOWN |
| 8 | presente NOMINAL, recuperação CONVERGING/DECELERATING/ACTIVE_DEGRADATION | RECOVERY_IN_PROGRESS |
| 9 | presente NOMINAL, recuperação RECOVERED | RECOVERED |
| 10 | presente NOMINAL, recuperação NOT_APPLICABLE e sem perda de contexto impeditiva | NOMINAL |
| 11 | qualquer combinação não coberta | UNKNOWN, motivo de composição explícito |
Historicamente crítico + presente NOMINAL não vira CRITICAL sozinho. Veredito consulta as três dimensões; não é cópia de status legado. Se histórico não cobre horizonte, explicitar: ausência de episódio não comprova ausência de falha. Episódio desconhecido por perda de contexto => recuperação UNKNOWN e veredito UNKNOWN, salvo desvio positivo atual.
 
## 9. Contrato de saída proposto (namespace adicional, versionado)
Campos mínimos: temporal_schema_version, identidade completa, configuration_hash, evaluated_at, watermark, input/evidence refs; present_state {status, groups, critical_findings, current_metrics, evidence_quality, reasons}; historical_context {coverage, horizon_s, episodes, historical_findings, facts, inferred_relationships, causal_hypotheses}; recovery_trajectory {status, episode_id, contiguous_healthy_seconds, load_representative, last_confirmed_at, reasons}; operational_verdict {status, reason_codes, evidence_refs}; qualidade por dimensão, metadata truncation.
As estruturas são imutáveis e serializáveis. Não fabricar score probabilístico de confiança sem calibração; usar qualidade categórica e contagens. IDs de evidence bounded, truncamento declarado. Cada avaliação cita janela e configuração; compor não executa ações. Manter `TrajectoryAssessment` e seu JSON como estão nos perfis anteriores; ativação por novo perfil/versionamento, sem alterar hashes/diários existentes; escolher API adicional concreta em EXP-004.02. Não confundir novo envelope com capacidade já implementada.

## 10. ADRs — decisões de arquitetura candidatas
- ADR-004-A — Um JourneyEngine e três responsabilidades internas puras. Alternativa rejeitada: três engines com estado duplicado. Consequência: centralizar identidade/relógio/validação, com reducers separados.
- ADR-004-B — Separar janelas de cálculo, frescor e memória. Alternativa rejeitada: reduzir toda janela para 10s, descartando contexto. Consequência: cache incluindo janela e semântica; não reutilizar agregados históricos como estado presente.
- ADR-004-C — Transição por duração comprovada e histerese. Alternativa rejeitada: contar chamadas, relógio ou um único indicador. Consequência: host fornece buckets e suporte de carga; UNKNOWN durante lacunas.
- ADR-004-D — Qualidade transversal com exceção de sinal crítico válido. Alternativa rejeitada: quorum universal ou normalidade por ausência. Consequência: crítica acionável não é apagada por cobertura parcial; nenhuma conclusão de saúde sem suporte.
- ADR-004-E — Compatibilidade opt-in, versão explícita, journal/replay preservados. Alternativa rejeitada: substituir enum e JSON existentes. Consequência: exigir testes byte a byte e diário 0.2.0/0.3.0a1.
- ADR-004-F — Memória limitada e hipóteses, não causalidade ou histórico infinito. Alternativa rejeitada: extensão silenciosa dos buffers e inferência causal por proximidade. Consequência: retenção/capacidade e perda explícita; memória contextual longa fora da rodada inicial.
- ADR-004-G — Separar outcome transacional de saúde do canal. Alternativa rejeitada: transformar normal estrutural em aprovação. Consequência: nenhuma alteração no contrato de transaction.

## 11. Invariantes e critérios de aceite prospectivos
I01 isolamento de tenant/versão/trajetória; I02 determinismo com relógio/replay; I03 idempotência de duplicatas; I04 ausência de lookahead; I05 monotonicidade da confirmação somente por cobertura nova, sem lacunas; I06 crítico válido não silenciado por falta de outros dados; I07 nenhuma recuperação sem carga e qualidade; I08 histórico nunca sobrescreve presente isoladamente; I09 recuperação não apaga memória; I10 compatibilidade legado/transaction; I11 perda/truncamento e evidência conflitante explícitos; I12 sem ação automática; I13 denominadores válidos; I14 recuperação recaída reinicia confirmação; I15 não inferir causalidade ou sucesso comercial.
Testes de aceitação definidos no arquivo vectors.json do pacote (especificações, não resultados). Antes de implementar, escrever testes red em cópia isolada; preservar os 85 testes do SDK e 12 do laboratório; executar regressão, replay e matriz 24, adicionar holdout prospectivo com sementes e cenários pré-registrados. Avaliar lead primário, falsos alertas, tempo até confirmação de recuperação, reincidência/flaps, desconhecido, cobertura e invariantes. Não reusar a mesma simulação como validação independente se ela orientou a política.

## 12. Plano de gates
| Etapa | Entrega | Gate de saída |
|---|---|---|
| 004.01 | contrato, ADRs, matriz, evidência e vetores | revisão documental e congelamento; baseline preservada |
| 004.02 | present-state e qualidade, opt-in | testes red/green e regressão, crítico parcial preservado |
| 004.03 | histórico limitado, episódios, separação de janela | sem contaminação de decisões presentes, retenção explícita |
| 004.04 | máquina de recuperação | cobertura contígua, histerese, reincidência e falta de carga |
| 004.05 | composição/envelope/replay | compatibilidade, isolamento e determinismo |
| 004.06 | laboratório completo e holdout | critérios experimentais, relatório crítico e limitações |
Estado: contrato 004.01 elaborado. 85 testes do SDK e 12 testes do laboratório reexecutados, aprovados (97 testes existentes; nenhum teste novo de recuperação executado); nenhuma implementação temporal nova nem gate 004.02–06 executado. Vetores exigem conversão a testes executáveis contra a nova API. A configuração de origem permanece congelada. Perfil candidato usa hipóteses a serem aprovadas/revisadas antes do próximo gate; não é prova de produção nem de superioridade temporal.
