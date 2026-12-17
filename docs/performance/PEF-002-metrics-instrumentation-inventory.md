# PEF-002 — Metrics & Instrumentation Inventory

**ARKHÉ SENTINEL | Trajectory SDK + Benchmark Lab | inventário v0.1**
Data: 2026-12-17. Status: **AUDITORIA ESTÁTICA — CANDIDATOS NÃO INSTRUMENTADOS — NÃO EXECUTADO**.
Base imutável: `756c0d67845f70ae092ef3e58aa7ca701b6c28d0` (merge PR #43). Dependências: [PEF-001](PEF-001-performance-engineering-framework.md), [catálogo original](PEF-001-metric-families.json), DG-001–004. [Inventário estruturado](PEF-002-metrics-inventory.json).

## 1. Escopo, método e resultado

O objetivo é localizar a responsabilidade, a origem e a fronteira real de cada métrica antes de introduzir qualquer observador. Inspeção por busca e leitura de arquivos na revisão exata da main, com caminhos, intervalos e blob SHA registrados no JSON; não é uma varredura exaustiva da árvore, profiling, teste de carga ou validação de execução. Foram ancorados 45 arquivos de código, workflows, documentos e testes. O catálogo cobre 26/26 famílias semânticas PEF-001; são 72 candidatos concretos (incluindo campos de artefato, não necessariamente séries). Nenhum novo instrumento está ativo.

| Dimensão | Parcial | Lacuna | Bloqueado DG |
|---|---:|---:|---:|
| Cognitiva | 6 | 2 | 0 |
| Operacional | 8 | 1 | 2 |
| Experimental | 5 | 2 | 0 |
| Total | 19 | 5 | 2 |

Distribuição conferida contra o JSON; não interpretar PARTIAL como medição validada. PARTIAL significa dados/comportamento existente, mas contrato incompleto; GAP, instrumento equivalente não identificado no caminho inspecionado; BLOCKED_DG, requer componente e isolamento de governança ainda não demonstrados. Ausência de achado na busca não prova ausência global.

**Identidade de versão.** A linha de produto Trajectory SDK 0.2.0 é o escopo histórico escolhido; os arquivos [V](../../arkhe_trajectory/__init__.py#L14) e [PV](../../trajectory-sdk/pyproject.toml#L7) declaram `0.3.0a5` na main consultada. Isso é candidato alpha do Trajectory, não o Defensive SDK 0.3.0, nem prova publicação de release. Não alterar versões, branches, código, pipelines, políticas ou autoridade. O monorepo contém aplicações e experimentos de diferentes domínios; coexistência não comprova integração. 

## 2. Mapa arquitetural comprovado por leitura

### 2.1 SDK observacional

- [MappingAdapter.adapt](../../arkhe_trajectory/adapters.py#L21) converte dicionário ao contrato; não é transporte OTLP ativo. [JourneyEngine.ingest](../../arkhe_trajectory/engine.py#L74-L113) valida identidade/horário/payload, deduplica e produz avaliação legada; retorno duplicado pode ser histórico. [check](../../arkhe_trajectory/engine.py#L115-L127) reavalia a condição; scheduler é responsabilidade do consumidor.
- [JourneyEngine.assess_temporal](../../arkhe_trajectory/engine.py#L202-L223) seleciona estado/clock e chama [evaluate_temporal](../../arkhe_trajectory/temporal.py#L110-L117), que fixa snapshot e chama os três redutores e compose. As três APIs individuais também existem (engine.py:129–200).
- [evaluate_present](../../arkhe_trajectory/present.py#L143-L233) usa buckets, regras, qualidade, inclinação, quorum; [evaluate_history](../../arkhe_trajectory/history.py#L135-L264) reconstitui episódios e marcos; [evaluate_recovery](../../arkhe_trajectory/recovery.py#L110-L235) avalia continuidade, convergência, recaída, fechamento. [compose](../../arkhe_trajectory/temporal.py#L58-L108) valida identidade, clocks/políticas e conserva as dimensões.
- A memória e recuperação chamam evaluate_present retrospectivamente (history.py:181–194, recovery.py:148–158). Uma duração inclusiva de história/recuperação já contém trabalho do presente. PEF-003 deve discriminar chamada de topo e chamada aninhada, contagem de visitas vs eventos distintos, CPU inclusiva vs exclusiva quando verificável. Não somar quantis nem CPU inclusiva de pai e filho. Repetição de trabalho é hipótese de profiling, não gargalo comprovado nem autorização de cache.
- [BoundedTrajectoryState.stats](../../arkhe_trajectory/state.py#L66-L69) expõe contagem de trajetórias/eventos/tombstones e overflow. Não é RSS nem contagem de todas as visitas de avaliação. Medição não pode chamar método que expire/evicte estado ou introduza leitura adicional de relógio de domínio.
- [DurableJourneySession._record](../../arkhe_trajectory/journal.py#L106-L138) delimita aplicação, serialização, commit e retorno; [DurableTemporalSession._apply/ingest_temporal](../../arkhe_trajectory/temporal_journal.py#L45-L75) usa motor real e persistência. Não confundir com journal experimental v3.

### 2.2 Benchmark Lab: caminho experimental EXP-004.09

Fluxo comprovado por chamadas lidas, não promessa de um serviço distribuído:

```text
ArrivalClock / paced_burst / burst
  -> DurableAdmission.offer / finish_tick (journal experimental v3)
  -> BoundedIngress (fila interna)
  -> _TransactionPort / SealedJournal._seal
  -> WindowProjection + normalização cumulativa/histograma
  -> JourneyEngine.ingest (evento projetado)
  -> assess_sealed (redutores SDK + compose)
  -> frame + envelope + guard de visibilidade
  -> commit e recibo local
  -> Lifecycle (D: catálogo de intent/recibo/checkpoint, caminho distinto)
```

Referências: I:19–101; D:30–44,94–143; SE:74–127; W:86–165; ST:15–36; L:66–108. A avaliação selada invoca os redutores diretamente com atraso de fechamento, não passa por JourneyEngine.assess_temporal. Instrumentar apenas a API do SDK perderia esse caminho. O catálogo D envolve comandos do v3; não é etapa de toda execução C, nem substitui o journal SDK. Frames têm ticks lógicos e `external_published_at=None`. Retorno local não prova entrega externa, rede, autorização de pagamento ou durabilidade em falha física.

### 2.3 Fluxo de simulador de pagamentos — separado do SDK

[app.py](../../app.py#L659-L718) usa `ArkheTrajectoryEngine` importado de [arkhe_detector.py](../../arkhe_detector.py#L16-L130), e `TraditionalSREMonitor` de [traditional_monitor.py](../../traditional_monitor.py#L12-L83). Não é o JourneyEngine temporal. get_observables em app.py:601–657 agrega latências de transações, pool, fila, retries, outcomes e event loop lag. O OTel de app.py:31–42 tem tracer de pipeline; otel/adapter.py:34–167 agrega spans. O endpoint OTLP metrics (otel/receiver.py:52–61) retorna contagem de resourceMetrics recebidos, não comprova persistência/normalização desses pontos no SDK. Exporter (otel/exporter.py:16–82) emite dez gauges de risco, utilização, Wq/Ws, derivada, TTC, flags e SLI/error budget/burn. Não são métricas de custo cognitivo, e valores default não equivalem a evidência.

**P0 — risco de não interferência:** app.py:1068–1069 registra build_telemetry_payload no receiver; otel/receiver.py:63–82 executa o builder a cada scrape. O builder (app.py:659–695) adiciona snapshot, avalia detector e baseline e, se mitigação habilitada e detector triggered, ativa fast path e escala pool. Portanto uma leitura de métricas pode modificar o estado/ritmo analítico e o simulador; fallback sem builder contém saúde e disponibilidade ilustrativas. O broadcaster (266–284) também chama builder. Não usar scrape para amostrar performance cognitiva, não aumentar frequência, não ligar mitigação e não usar esses defaults no PEF. Pré-condição PEF-003: observador passivo lê snapshot imutável/artefato separado; prova de não interferência e isolamento antes de medir integração. Não alterar esse fluxo nesta PR; levar achado a DG-004.01. Isto é análise de possibilidade no código, não comprovação de disparo nesta execução.

## 3. Inventário E2E por família

O JSON é a fonte normalizada. Referências alias:linha resolvem para arquivos com blob SHA fixado; candidatos têm tipo, unidade e labels. Resumo de lacunas e destino:

- **PC-01 — GAP (P0)**: No wall-duration around reducers in inspected source. Wrap direct calls at both orchestration sites; nested present separate scope; all exit paths. Referências: T:110-117, ST:15-36, H:181-194, R:148-158.
- **PC-02 — GAP (P1)**: Process CPU cumulative only in C, not attributable per reducer. Thread CPU inclusive/exclusive if isolation verified; otherwise unsupported per call. Referências: T:110-117, N:99-124.
- **PC-03 — PARTIAL (P0)**: Seal delay exists but includes scheduled wait; not cognitive compute. Measure assess_temporal/assess_sealed entry to computed return; publish local commit separately. Referências: E:202-223, ST:15-36, SE:74-127, N:144-163.
- **PC-04 — PARTIAL (P0)**: Event-time bounds, quality, refs, episodes & watermark; no unified verified evidence span. Derive contiguous eligible span by policy and independent oracle; unknown if incomplete. Referências: P:103-122, H:79-107, R:65-89, T:39-56, SE:116-124.
- **PC-05 — PARTIAL (P0)**: Final tick due to seal, no onset/eligibility to valid claim pairing. Freeze onset and eligible evidence separately, record first valid result or censored horizon. Referências: N:144-163, SE:109-124, DG4:74-86.
- **PC-06 — PARTIAL (P1)**: Legacy wall-clock first-alert delta; one-sided case can be 0; no pairing for SDK claims. Independent comparator same frozen input clock; signed paired delta in raw records, explicit censor/miss counts. Referências: APP:659-718, TR:25-83, DET:16-33.
- **PC-07 — PARTIAL (P0)**: Verdict quality, loss guard, test checks; no full frozen DG S/Q/D/F2 contingency results. Independent oracle; count expected/observed separately incl unknown, false nominal, critical preservation. Referências: T:58-108, D:136-143, N:69-97, DG4:74-86.
- **PC-08 — PARTIAL (P1)**: State cardinalities and bounded loops; no actual scans/refs counts per evaluation. Count visits separately, distinguish repeated scans vs distinct inputs; avoid additional scans just to count. Referências: S:66-69, H:181-194, R:148-158, P:143-233.
- **PO-01 — PARTIAL (P0)**: Closed synthetic packet cohort; unique request IDs and loss markers; outside committed cohort unresolved not fully observed. Reconcile offers/unique events/commands separately; count unknown, retries, pending, failures before receipt. Referências: I:40-101, D:94-143, N:69-97, CR:5-13.
- **PO-02 — PARTIAL (P0)**: Offered and forwarded rate in B, observed offer rate C; app business TPS separate. Compute boundary-specific unique rates per physical phase, valid conclusion goodput not inferred from forwarding. Referências: B:107-128, N:144-163, APP:638-645.
- **PO-03 — PARTIAL (P0)**: FIFO packet/byte bounds, peak/depth, pre-writer wait, overflow; no continuously sampled age/blocked time. Outer and inner queues isolated, depth and bytes separate; measure waits incl no receipt. Referências: I:19-101, C:131-145, N:31-60, N:69-97, N:113-117.
- **PO-04 — GAP (P0)**: Per-offer receipt and final tick due timestamps, no first/last qualifying receipt to valid conclusion. Correlate actual contributing receipts in sidecar, cutoff + unknown/censored; local commit vs computed completion. Referências: SE:109-124, N:99-124, N:144-163.
- **PO-05 — PARTIAL (P0)**: A/B owner commit-call durations include full call; C arrival-to-receipt; no transaction-only duration. Distinguish full command including compute & serialize, actual db.commit and catalog receipt; replay/idempotent separate. Referências: J:106-138, TJ:39-75, D:94-120, C:142-145, L:87-108.
- **PO-06 — PARTIAL (P1)**: Process CPU ns from after bootstrap to sampled final row; not phase-complete or normalized. Process delta, optional cgroup separately, report actual quota/cores & measured span. Referências: N:99-124, N:161-163.
- **PO-07 — PARTIAL (P1)**: Linux /proc/self/status VmRSS per window; nullable, no true peak/cgroup. Sampled RSS and high-water separate; unsupported missing not zero. Referências: N:62-67, N:117-117, N:161-163.
- **PO-08 — PARTIAL (P1)**: Main journal file size sampled; separate catalog adds storage, WAL/SHM and actual IO not captured. Measure file-role bytes separate; logical IO and OS physical IO counters with provenance. Referências: N:117-117, N:163-163, L:41-65.
- **PO-09 — PARTIAL (P0)**: Deterministic reopen/checkpoint and fault paths; no physical restart-to-ready/visibility timing. Separate interruption, open/replay, processing ready and evidence restored, censor when not restored. Referências: L:66-108, LR:26-71, DR:5-30, D:136-143.
- **PO-10 — BLOCKED_DG (P2)**: DG human/quorum protocol only; legacy active flag not authority measurement. Only simulated DG after freeze/isolation and implementation, no real action. Referências: DG:97-120, DG4:74-86, APP:678-695.
- **PO-11 — BLOCKED_DG (P2)**: Legacy flag not count of authorized decisions or proof zero external effects; DG contract not run. Separate revisions/votes/receipts/denials/effects. Independent deny and no-op evidence. Referências: DG:97-151, DG4:74-86, EX:60-66, APP:678-695.
- **PE-01 — PARTIAL (P0)**: Suite runner elapsed/log and WS measurement; no per-case timing artifact; not same as test-body duration. Record setup/body/teardown per attempt incl skip/cancel; bounded IDs only in records. Referências: CI:37-62, RG:30-37, SV:14-24, WS:23-46.
- **PE-02 — PARTIAL (P0)**: Workflow step structure and Actions job timestamps; no unified manifest. Read job/attempt/step metadata, queue time, critical path and runner sum separately. Referências: CI:14-173, RG:14-89, SV:1-38, G1:30-47.
- **PE-03 — GAP (P1)**: C process measurements not per isolated test/runner; no consistent suite resource capture. Attribute CPU/peak RSS/IO to test worker/job, never sum overlapping scopes. Referências: CI:37-62, SV:14-24, N:99-124.
- **PE-04 — PARTIAL (P0)**: Hash/frozen archives/replay, case asserts & test outcomes; DG 48 cases/99 variants NOT_RUN. Manifest distinct planned/executed attempts, outcomes, versions, checksums and canonical equality. Referências: AU:8-45, AL:11-38, AC:8-53, AB:8-55, N:126-172, DG4:148-151.
- **PE-05 — GAP (P0)**: Replay verifies outputs but no controlled instrumentation A/B. Same input order and clock, observer off/on/failure; compare canonical & latency/cpu/rss/goodput separate units. Referências: N:126-172, T:110-117, ST:15-36.
- **PE-06 — PARTIAL (P1)**: Full unittest discovery repeated; pytest SDK/audit subset and other suites may overlap; not proven redundant. Inventory collected node IDs/env/purpose and compare coverage before change; paired regression with calibrated budgets. Referências: CI:37-62, RG:35-37, SV:14-24, GR:30-39, G1:30-47.
- **PE-07 — PARTIAL (P0)**: Pacing, actual offers, late arrivals/ticks, duration, logical horizon; C physical_deadline_verified=False. Keep physical & virtual horizons separate, fixed rate varying duration only after lifecycle limits. Referências: B:107-128, N:31-60, N:144-176, CR:1-32.

## 4. Semântica, fonte e limites dos números que já existem

- A (concorrência): `offered_ns/taken_ns/commit_start_ns/commit_end_ns/ack_ns` no mesmo clock monotônico (concurrent_ingress.py:33–67); `handoff_to_receipt`, `owner_commit_call`, `pre_writer_wait` e tempo de janela (run_concurrency.py:127–145). Percentis nearest-rank, pressupõem população não vazia. O commit-call inclui execução inteira do comando, não somente fsync. Não comparar a janela diretamente a compute de motor.
- B (pacing): paced_ingress.py:24–55 e run_sustained.py:107–128: lag de oferta, late tick, taxa ofertada e encaminhada, latência receipt/commit. C (run_envelope.py:37–60,99–124,144–163): `arrived_ns`, `taken_ns`, `committed_ns`, handoff depth, offer rate, receipt latency, decisão desde due do último tick, CPU acumulada, VmRSS por janela, arquivo SQLite principal. `physical_deadline_verified=False` no resumo. P99 de recibo C sob overload 281,913 ms não é P99 de inferência. Os 60,000121 s históricos preservam 408 ofertas, 204 admitidas, 204 rejeitadas e 12 expiradas; seis janelas após redução continuam degradadas (CR). Não é nova execução.
- C bootstrapa antes do início da amostra; último CPU/RSS/bytes é amostra final de janela, não todo lifecycle, replay nem teardown. O número de ticks é fixo em 96; alterar --seconds no CLI alonga pacing, não mantém taxa de carga. Não tratar 300/900/3600 s como benchmark sustentado de mesma taxa. D mantém 617 comandos/25 checkpoints comprovados no relatório histórico; não há latência física de restart ou recuperação de visão medida.
- No app legado o percentil é indexado por int(n*p), não necessariamente nearest-rank (app.py:601–610), ausência de latência resulta 0, Wq/Ws e amplificação têm fallbacks. Lead time usa time.time e 0.0 quando só baseline alertou (app.py:697–718). São métricas de interface/simulação, não ground truth PEF. Não reutilizar como série de inferência, nem corrigir visualização nesta PR. O `prevented_downtime_sec` constante atribuído no ramo de mitigação não é medida experimental de tempo poupado.

## 5. Performance experimental: inventário de CI

| Workflow | Evidência estática | Decisão proposta |
|---|---|---|
| ci.yml | lint → unittest discover em Python 3.11 e 3.12 → Docker build, prontidão, WS, closed loop, benchmark e artefatos (14–173) | coletar tempos por step/job/amostra; separar provisionamento de testes e filas |
| resilience-gate.yml | timeout 10 min, unittest discover, server e carga sintética 120 TPS, relatório (18–89) | PR #38 permanece aberta na leitura; timeout != SLA; perfilar suíte e prontidão |
| sdk-validation.yml | pytest tests/defense tests/trajectory tests/audit, build e smoke fora do checkout (14–38) | registrar duração por caso/worker e mapa de cobertura; área Defensive não é alvo de alteração |
| grant-benchmark.yml | discovery e outros testes/runner (39,61,92,124) | domínio separado; mapear sobreposição antes de propor otimização |
| g1-prospective-validation.yml | gate prospectivo com unittest específico (30–47) | orçamento e cobertura separados |

Código repetido de discovery em CI/resiliência/grant é candidato a investigar, não prova redundância: ambiente, versão, dependências, escopo e propósito podem variar. Registrar a lista efetiva de casos, tentativas, checksums, status e tempo de fila/runner/steps. Não retirar teste, reduzir cobertura, modificar timeout ou mascarar erro. O CI de documentação não certifica performance.

## 6. Contrato de candidatos técnicos

- Prefixo lógico `arkhe_pef_`; campos em segundos, bytes e contagens, com ns inteiros no artefato bruto. Cada família de unidade mista foi separada. `record` é campo de artefato por tentativa, não instrumento vivo; deltas assinados, IDs, timestamps e resultados não pareados ficam em registros. Contadores monotônicos de tentativas não são contabilidade de coorte; reconciliar por identidade fora de labels.
- Histogramas para duração não negativa e contagens de trabalho; P50/P95/P99 e n da população, sem média de quantis. Resultado de ausência é explícito por evento/caso censurado/unknown, nunca observação 0. Buckets, taxa de amostragem, retenção, cardinalidade por instrumento e orçamento de overhead estão pendentes PEF-003/004.
- Listei vocabulários finitos de labels no JSON, não autorização de todas as combinações. Produto cartesiano teórico das famílias concretas não-record: 3.185 combinações **antes de buckets e dimensões do backend**; excessivo para adotar automaticamente. PEF-003 deve selecionar subconjunto alcançável por instrumento, sem IDs (event, claim, tenant, transação, run, seed, trace ou case) como labels, com limite explícito de séries e comportamento sob overflow do observador. Nada será exportado por padrão.
- Observador fora do domínio, preferir medição em harness/portas com monotonic_ns; tempo lógico não muda pelo observer. Nenhum dado de medição dentro de eventos, política, journal canônico, receipt, hash, envelope, decisão ou saída publicada original. CPU por thread só com atribuição válida. Falha do coletor gera lacuna no canal de medição, não suprime dados do domínio nem concede autoridade. Instrumentação não deve invocar novamente reducers, `check`, leitura com TTL, builder do app ou clocks de domínio.
- Medir rota direta e rota selada, replay separado de live, cold/warm e falhas; correlation sidecar com chaves internas protegidas e limitado em tamanho; incluir all-attempt accounting, perda de amostra e ausência de publicação. A validação A/B observer off/on/failure precisa comparar bytes/hash/estado/recibos e todos os invariantes, depois overhead sob entrada/clock congelados. O JSON é proposta de engenharia, não configuração de runtime ou esquema OTel obrigatório.

## 7. Próxima entrega recomendada: PEF-003 (em fatias)

Prioridade P0: 16 famílias (integridade, fronteiras e fidelidade); P1: 8 (atribuição, recursos e regressão); P2: 2 bloqueadas por DG. Ordem de proposta, não cronograma aprovado:

1. **PEF-003.A — Observer isolation & cognitive boundaries.** Verificar DG-004.01/PR #38 e congelar base. Criar proposta de adaptador passivo com chave desligada por padrão; teste off/on/failure no caminho direto e selado, PC-01/03/04/05/07, PE-05. Separar spans aninhados. Não usar endpoint legado.
2. **PEF-003.B — Admission, persistence & visibility.** PO-01–05/09; medir oferta, fila, commit-call vs db.commit, conclusão e recuperação por coorte; incluir interrupções e ausência de retorno saudável. PE-07 pacing. Sem quebrar journal/hash.
3. **PEF-003.C — Experimental telemetry.** PE-01/02/04, manifests, duração de casos/steps, cobertura e recursos P1 selecionados. Primeiro analisar custo por caso; sem reduzir testes. PC-02/06/08, PO-06–08, PE-03/06 avançam após validação de atribuição e orçamento. P2 (PO-10/11) somente cenário DG isolado, F3 sempre desabilitado.
4. **PEF-004** baseline física e calibração apenas após instrumentos aceitos, aprovação de perfil/limites e validação de não interferência. Nenhuma meta numérica ou regressão aprovada agora.

## 8. Aceite e limitações

- 26 IDs correspondentes ao PEF-001, uma classificação por família, 72 nomes candidatos únicos, âncoras de fonte e vocabulários finitos; validação estática de existência de caminhos e limites de intervalos no snapshot consultado.
- Cinco lacunas mais críticas de instrumento: parede por estágio, CPU por estágio, ingestão→conclusão, recursos por teste e overhead A/B. Duas famílias dependem de governança. Ponto de atenção P0 independente: scrape com efeito colateral possível.
- Não executar cenários de carga/mitigação nesta etapa. Não há certificação de capacidade, release, teste técnico aprovado, latência nova medida, budget calibrado ou autoridade de execução. Não assumimos exaustividade de pesquisa de todos os módulos do monorepo. PEF-003 requer revisão humana, escopo e plano de isolamento explícitos.

> Antes de medir a velocidade da inteligência, precisamos garantir que o ato de medir não modifique aquilo que ela conhece.
