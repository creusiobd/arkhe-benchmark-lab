# Candidato local 0.3.0a1 — EXP-002

Correções de integridade, não release oficial. A documentação histórica 0.2.0 segue abaixo para referência; utilize o build em `.review-build/trajectory-0.3.0a1` neste candidato.

- `arkhe-trajectory init --preset cards-transaction --tenant meu-banco --output transacao.json`
- `arkhe-trajectory init --preset cards-channel --tenant meu-banco --output canal.json`
- `cards` continua legado. Confira versão, identidade da jornada e configuração antes de enviar eventos.
- Freshness por regra: `max_age_seconds` e reset de continuidade após lacuna, com estado insuficiente e motivo explícito; 20s no perfil de canal é ilustrativo. O host aciona `check` para ausência de eventos.
- Leia [ADR-EXP002.md](ADR-EXP002.md) na árvore de código (a decisão e execução estão também no pacote de evidências).

# ARKHÉ Trajectory SDK 0.2.0 alpha

Núcleo observacional configurável para inteligência de trajetórias. Cartões é uma aplicação própria, com perfil específico; defesa de agentes permanece no pacote separado `arkhe-defense-sdk`. Distribuição local `arkhe-trajectory-sdk`, import `arkhe_trajectory`, sem dependências de execução além da biblioteca padrão Python 3.10+.

A arquitetura permite mapear telemetria de diferentes fontes ao contrato canônico. Aplicabilidade depende de identidade/correlação, eventos com horários confiáveis, sinais mensuráveis e regras calibradas para a jornada. Não existe garantia de cobertura de qualquer infraestrutura ou previsão universal.

## Começo rápido

Antes do build, instale ``setuptools>=77`` e ``wheel`` no ambiente de desenvolvimento. Veja [instalação completa](SDK_QUICKSTART.md).

Compile: `python trajectory-sdk/build.py`. Instale o wheel gerado em `.review-build/trajectory-0.2.0` usando pip.

```powershell
arkhe-trajectory init --preset cards --tenant meu-banco --output jornada.json
arkhe-trajectory validate-config jornada.json
arkhe-trajectory replay eventos.jsonl --config jornada.json --output avaliacoes.jsonl
arkhe-trajectory doctor
```

Presets instalados: `cards`, `infrastructure`, `fulfillment`. Todos os limiares e baselines são ilustrativos; ajuste com dados reais. `init` e exportação recusam sobrescrever arquivos existentes. JSON desconhecido ou inválido é recusado. Replay é local e não se conecta à infraestrutura. Ele simula o relógio histórico a partir de `ingested_at`; isso não autentica horários. No uso embutido, o relógio padrão é o do host.

Exemplo com os três perfis: `python examples/trajectory/demo.py --output-dir results/trajectory-alpha`. Na árvore fonte, configure `PYTHONPATH` para a raiz do projeto se o pacote não estiver instalado. Eventos e avaliações são exportados separados; toda a demonstração é sintética.

## Integração embutida

```python
import json
from arkhe_trajectory import JourneyConfig, JourneyEngine, TrajectoryEvent
config = JourneyConfig.from_dict(json.load(open('jornada.json')))
engine = JourneyEngine(config)
event = TrajectoryEvent.from_dict(payload_normalizado)
assessment = engine.ingest(event)
# Scheduler da aplicação chama check mesmo sem novos eventos:
assessment = engine.check(config.tenant_id, trajectory_id)
```

O host seleciona a configuração e autentica a fonte. O evento não pode trocar cliente, jornada ou versão da instância. Uma instância opera serialmente com configuração imutável; nova versão exige nova instância/histórico. Hash de configuração aparece nas avaliações para rastreabilidade; não é assinatura, nem há registro distribuído de versões.

`MappingAdapter(mapping, metric_mapping, dimension_mapping)` mapeia caminhos de dicionário, como `body.trace_id` ou `measurements.queue`. Sem scripts ou execução de expressões. É um adaptador local de formato; não é um conector ativo Kafka, OTLP, banco ou cloud. Coletores e transporte pertencem ao host.

## Configuração de jornada

Veja os exemplos completos em `configs/journeys/`. Campos:

| Campo | Uso |
|---|---|
| schema_version | `1`, versão do contrato |
| tenant_id / journey_id / version | Escopo e revisão controlados pelo host |
| steps | IDs livres, próximos passos permitidos e prazo opcional |
| window_seconds | Janela móvel em tempo de evento |
| baseline | Valores de referência manuais por métrica |
| rules | Comparação, agregação, severidade, amostras e persistência |
| max_lateness_seconds | Tolerância atrás do maior tempo de evento recebido |
| ttl_seconds | Retenção por inatividade no relógio do host |
| max_events / max_trajectories / max_payload_bytes | Limites de recursos |

`steps.expected_next` declara alternativas sequenciais permitidas. Não representa fork concorrente de DAG. Repetições consecutivas de um mesmo passo são observações do passo e não reiniciam seu prazo. Passos distintos no mesmo horário são ambíguos, produzindo insuficiência. Atraso ou falta de próximo passo tem evidência própria; ausência não prova falha do serviço. Para detectar ausência, o host deve chamar `check`; o SDK não inicia scheduler.

Regras suportam `gt`, `ge`, `lt`, `le`; agregações `latest`, `mean`, `min`, `max`, `slope`; referência `absolute`, `delta` ou `relative`. `delta = observado - baseline`; `relative = (observado - baseline) / abs(baseline)`, com baseline diferente de zero. Declínio adverso usa operador `lt` com limiar negativo. Para `slope`, a comparação é absoluta em unidades da métrica por segundo; baseline é apenas contexto da evidência, não uma inclinação.

Tendência usa regressão linear da janela com tempos de evento. Requer ao menos dois tempos distintos. `min_samples` controla aquecimento; `persistence` exige violações em prefixos consecutivos de amostras pertinentes. Duplicatas e chamadas a `check` não aumentam persistência. Ela serve para filtrar alertas, não estima probabilidade de incidente ou causalidade. Regra com `step_id` considera somente aquele passo; falta de amostras exigidas permanece explícita.

Não há aprendizagem automática ou reajuste silencioso do baseline. Thresholds absolutos não dependem do baseline; regras delta/relative dependem. Ciclos/regimes comerciais precisam de perfis separados e seleção explícita pelo host. Uma regra não modifica outra: findings conservam severidade, valor, baseline, comparação, limiar, amostras e IDs de evidência.

## Contrato de eventos e significado da avaliação

Evento: `tenant_id`, `journey_id`, `journey_version`, `trajectory_id`, `event_id`, `step_id`, `event_time`, `ingested_at`, `metrics`, `dimensions`, `outcome` opcional e `schema_version`. Horários ISO com timezone; `ingested_at` não precede `event_time`. Métricas numéricas finitas, dimensões escalares limitadas. Campos desconhecidos são rejeitados. Outcome/dimensões são contexto, sem regra semântica implícita.

`trajectory_id` identifica uma instância de fluxo **ou** uma série agregada estável. Nunca misture uma transação de cartão e janelas do canal no mesmo ID. Para dados agregados, o ID deve incluir partição relevante, por exemplo serviço/rota/região. Dimensões não particionam estado automaticamente. Separar jornadas não autentica clientes nem fornece isolamento de processo.

A avaliação inclui `evaluated_at` e `window_end`, distinguindo relógio de avaliação e fim da janela em tempo de evento. Telemetria mais antiga que a janela do relógio do host gera `telemetry_stale`; ela não comprova saúde atual.

Estados:

- `normal`: nenhuma regra desviou na evidência disponível; não certifica completude da jornada nem saúde de tudo o que existe.
- `deviation`: regra configurada ou transição/prazo observado desviou.
- `insufficient_evidence`: métricas/amostras ausentes, prazo de próximo passo sem evidência, ordem ambígua ou histórico perdido. Findings já conhecidos continuam presentes; consumidores devem inspecioná-los mesmo nesse estado.

Dados ausentes nunca recebem defaults saudáveis. Tendências históricas fora da janela não influenciam métricas atuais. Verificação histórica exclui eventos conhecidos apenas depois de `as_of`; não é restauração completa de snapshots. Eventos atrasados dentro da tolerância recalculam a avaliação atual sem revisar resultados anteriores. Atraso além da tolerância, TTL e evicção marcam perda de contexto; a instância/ID não retorna a uma afirmação limpa após essa perda. Duplicata idêntica retorna a decisão original com seu horário histórico; use `check` para estado atual após perda de contexto; mesmo ID com conteúdo diferente é conflito.

## Frente de cartões

O perfil declara receipt → validation → fraud_check → limit_lookup → authorization → response, com prazos próprios. `channel_window` permite observar latência p95, fila, retry, timeout e **recusa técnica**. Recusa comercial não equivale a degradação; não use queda global de aprovação como falha sem classificação adequada. IDs individuais de jornada e IDs de série do canal ficam separados.

p95 e taxas dos presets já são agregados upstream. O motor não calcula p95 por transação nem faz média ponderada por volume; `mean` é média simples das observações. Mantenha denominador, tamanho de janela, unidades e partição estáveis. Não envie PAN, CVV ou dados pessoais: o SDK não faz anonimização automática. Sem chamadas a adquirente/emissor, decisão de crédito, bloqueio ou mudança de autorização.

## Limites e validação

Alpha observacional, estado serial em memória. Sem `DurableJourneySession` (abaixo), não há recuperação após reinício. Não há backfill durável, assinatura de configuração, scheduler, exportação assíncrona, alertas enviados ou implantação de infraestrutura. Limites de contagem não são orçamento de performance comprovado; avaliação percorre histórico e regras. Testes de carga e perfil de memória são etapa própria.

Exemplos e testes demonstram comportamento determinístico. Sinais de tendência antes de um threshold absoluto em dados sintéticos não provam antecipação real. Piloto deve medir falsos positivos, incidentes perdidos, lead time, cobertura, qualidade de correlação e regime sazonal com separação temporal entre calibração e validação.


# Retenção e durabilidade — 0.2.0 alpha local

`max_evidence_refs` (padrão32) limita referências por achado; `max_findings` (padrão128) limita achados exportados por avaliação. `evidence_truncated`, `total_findings` e `findings_truncated` tornam o corte explícito. Estatísticas e status usam o conjunto completo antes do corte. Duplicatas preservam avaliações históricas.

`DurableJourneySession(config, db_path, clock=None, max_rows=100000)` oferece `ingest`, `check`, `close` e context manager. Um diário protegido por cliente registra ingestões e checks, inclusive duplicatas, e recupera estado por replay com horários originais. Configuração é imutável por diário; esgotamento do orçamento rejeita novos registros. Entrada recusada pelo motor (`EventRejectedError`: tenant, jornada ou versão diferentes, passo desconhecido, horário futuro, payload acima do limite, `event_id` reutilizado com outro conteúdo, `check` com tenant ou `as_of` inválidos) não altera estado, não é gravada e não encerra a sessão. Regressão do relógio do host e falha de gravação encerram a sessão.

O diário SQLite é texto claro, serial e local. Hashes detectam corrupção acidental; não autenticam um arquivo controlado por adversário. Não há compactação automática nem coordenação distribuída. Consulte SECURITY.md e reports/team/durable-journals-2026-10-06.md.

## EXP-004.02 candidate 0.3.0a2 — opt-in present assessment

No behavior change to existing ingest/check, legacy/transaction or journal contracts.
For a channel engine with a versioned profile, ingest aligned complete observations, then call
`engine.assess_present(tenant_id, trajectory_id, policy)`, where `policy` is a validated
`PresentPolicy.from_dict(...)`. An explicit example policy and channel configuration are
in the source distribution bundle under configs/journeys/cards-present-policy.json and
cards-channel-present.json. The new output is a separate immutable PresentAssessment
with configuration_hash and policy_hash. The caller must not reinterpret NOMINAL as
recovered, or replace the legacy status automatically. Present quality requires support
counts and coverage for configured signals. Missing data stays explicit; critical valid
evidence is preserved even under partial coverage. Same-bucket conflicting observations
are not merged; current and recent trend use contiguous aligned buckets only.
Bucket timestamps are UTC Unix-epoch aligned; bucket_duration_s and bucket_complete are
trusted host assertions, not independent proof of coverage. For this experiment all
rules share one freshness bound; per-rule freshness, durable temporal-output journaling,
episode memory, recovery and composed operational verdict are future gates.

## EXP-004.03 local candidate 0.3.0a3 — retrospective history

An opt-in channel-only call, `engine.assess_history(tenant_id, trajectory_id,
present_policy, historical_policy, as_of=None)`, reconstructs what could be
observed at aligned bucket closes from retained raw evidence. Load
`HistoricalPolicy.from_dict` from the explicit example
`configs/journeys/cards-history-policy.json` in the bundle. No extra engine,
persistent store or change to the prior assessment contract. Results include
coverage, historical signal peaks and weighted ratios, milestones and an
OPEN_UNCONFIRMED episode anchor. Only one episode can remain open in this
stage: nominal observations do not close it. Recovery/relapse transitions
are deferred to EXP-004.04. Retained late receipts are reported without
backfilling past buckets. Reported change markers are not causal findings.
The scan is bounded; full retention loss or truncated lineage cannot prove
prior health. The 300s configured summary is not a 24-hour memory.

## EXP-004.04 local candidate 0.3.0a4 — recovery trajectory

Opt-in channel-only `engine.assess_recovery(tenant_id, trajectory_id,
present_policy, historical_policy, recovery_policy, as_of=None)`, using
`RecoveryPolicy.from_dict` and the host example under
configs/journeys/cards-recovery-policy.json. Uses the same retained validated
observations and explicit policies; no new engine or state store. All three
previous API outputs remain unchanged. Recovery ledger is retrospective and
bounded, with OPEN_UNCONFIRMED/CLOSED_CONFIRMED lifecycles in the new output
only; the 0.3.0a3 history API still has its original semantics.
Healthy confirmation requires complete on-time distinct contiguous buckets,
all configured signals within exit thresholds, and representative load
(host-provided unique-arrival count, at least 50/10s in example). Three full
10s buckets prove 30s observation, not three calls to check. Late buckets
cannot count. Positive adverse evidence can open/reopen an episode despite
partial telemetry. Retrospective recomputation after retention loss can
invalidate previously inferred closure; durable temporal journal and
composition are EXP-004.05, not in this candidate. No real operations.

## EXP-004.05 local candidate 0.3.0a5 — temporal composition and durable ledger

`TemporalPolicy.from_dict` loads the explicit present/historical/recovery policy
bundle (example source/configs/journeys/cards-temporal-policy.json in package).
Use `JourneyEngine.assess_temporal(tenant_id, trajectory_id, policy)` for the
immutable composite envelope; three independent assessments remain intact.
Episode lifecycle is authoritative only in the recovery ledger within the
composite; raw historical OPEN_UNCONFIRMED is retained as observed context.
Positive current critical/degraded evidence has precedence. UNKNOWN prevents
a misleading claim of current health when evidence or lineage is missing.

For durable use, open a **new** local SQLite path with
`DurableTemporalSession(config, policy, db_path, clock=...)` (schema 2).
Call `ingest_temporal(event)` for atomic legacy ingest + composite output;
`assess_temporal(tenant_id, trajectory_id, as_of=None)` appends a separate
evaluation. The host must stamp ingested_at at receipt (exact still-retained
retransmissions excepted). Header binds configuration, full policies, row and
record-size limits. Reopens by replaying and comparing exact canonical
outputs and chain. Schema-1 journals remain separate and unchanged.
`read_episode_records(tenant_id, trajectory_id, episode_id=None, after_seq=0,
limit=100)` returns detached committed audit snapshots (one item per matching
ledger row, episodes includes all matched episodes; episode is last match).
Page via next_after_seq and has_more. Archive preserves prior IDs/closures
after TTL/eviction; does not restore active certainty or infer new links from
expired context. No external exactly-once, authentication, encrypted storage,
external trust anchor, compaction, concurrent writer guarantee or production
claim. Archive scan is bounded by max_rows; journal fails closed on capacity.
