# PEF-003.A — Observer Isolation & Cognitive Boundaries

ARKHÉ SENTINEL | Trajectory SDK + Benchmark Lab | candidato experimental v0.1
Data: 2026-12-17. Base: `98909e3ef540ed08a536bfa1c85ed260d05a56bd` (merge PEF-002/PR #44). PR #38 integrada na base.
Status: IMPLEMENTADO EM LABORATÓRIO — TESTE LOCAL FOCADO PASS — CI E GATES E2E PENDENTES.

## 1. Decisão arquitetural

Observar sem interferir, medir sem distorcer e otimizar sem comprometer a integridade do conhecimento.

PEF-002 identificou dois caminhos cognitivos e a sobreposição retrospectiva de presente dentro de memória e recuperação. O journal experimental v3 guarda behavior_manifest dos arquivos Python do SDK e dos módulos congelados (EXP-004.09.05.A durable_admission.py:15–22); modificar esses arquivos, mesmo sem mudar output, altera identidade de comportamento e pode invalidar banco ou freeze. Portanto **não se modifica nenhum arquivo do SDK, journal, sealed_temporal, evidências históricas, app, OTel ou CI**. A versão 0.3.0a5 continua inalterada. A instrumentação inicial fica fora do domínio, em `docs/performance/pef003a/cognitive_observer.py`.

Não usar /metrics nem build_telemetry_payload: mesmo na base pós-PR38, esta entrega não comprova passividade desse caminho. Não inicializar serviço/operador/mitigação, não autorizar ações. Esta etapa é teste local puro do SDK e do avaliador selado, não DG-004.01 nem execução integrada das fases de governança. Defensive SDK, Revenue Radar, PM-001 fora do escopo.

## 2. Contrato do adaptador

CognitiveObserver é one-shot, **desligado por padrão**; o host experimental chama `run(call, *args, **kwargs)`. A função alvo é chamada uma única vez e seu resultado original ou exceção é devolvido sem transformação. `report()` é um artefato separado, imutável em memória. Não há exportação, IO, rede, payload, referências de evidência, IDs, alteração de clocks de domínio ou política. Nenhum novo motor.

Foi escolhido o hook CPython `sys.setprofile` no thread corrente, delimitado ao call e restaurado em finally; não é um hook permanente, não instala threading.setprofile, não altera reducers/SDK nem usa monkeypatch de produção. A instrumentação reconhece identidades de code objects de evaluate_temporal (direct) ou assess_sealed (sealed), evaluate_present, evaluate_history, evaluate_recovery, compose, e só registra filhos durante a raiz. Não suporta concorrência, await, reentrância ou uso em processo produtivo. A implementação do profiler entrega eventos de todas as chamadas Python/C nesse thread durante a seção; overhead potencialmente importante, ainda não calibrado. Não aceitar o perfil como medida neutra de produção nem comparar com spans OTel já existentes.

| Campo | Semântica |
|---|---|
| route | direct ou sealed |
| stage | diagnostic (raiz computacional), present, history, recovery, compose |
| scope | root: raiz ou filhos diretos; nested: avaliação sob outro estágio |
| outcome | ok (retorno não None), no_result (retorno None, incluindo saída excepcional; não significa classificação de negócio) |
| duration_ns | diferença perf_counter_ns local, inclusiva, por chamada observada; inclui overhead da observação |
| status | disabled, complete, overflow, observer_error, clock_invalid, depth_limit, unbalanced, blocked_existing_profiler, install_failed, detach_failed, hook_displaced, no_root ou not_run |
| roots_started/stages_started/dropped | contagem de callbacks reconhecidos; dropped = stages_started - amostras retidas; chamadas após falha desconhecidas |

MAX_SAMPLES=4096 (selecionável 1..4096) por observador, MAX_DEPTH=8, vocabulário fixo. Sem frame retido, argumentos, resultado, identidade de evento, rótulo de cenário, exceção textual ou IDs de dados. Overflow não bloqueia processamento e marca população incompleta. Falha de relógio/observer desabilita coleta e conserva erro separado; não confundir amostra perdida com duração zero ou ausência de trabalho. Profiler existente não é substituído: chama domínio sem medição e declara bloqueio. Se o ambiente negar detach ou outro hook substituir o nosso, declara lacuna; o host descarta o processo experimental e não reutiliza o observer. Não captura KeyboardInterrupt/SystemExit do domínio. Não produz agregados/percentis quando coleta incompleta. Não proclamar isolamento temporal: medir consome recursos.

Raiz computacional não mede publicação, journal commit, fila, início de incidente ou formação de janela. Duração inclusiva de history/recovery contém evaluate_present aninhado; não somar inclusive, P95s nem CPU. Esta primeira versão separa por escopo e conta chamadas; não atribui tempo exclusivo ou CPU, não estima overhead de produção.

## 3. Testes e evidência local

Base de leitura dos 16 arquivos reais necessários: SDK Python, duas configurações de canal e avaliador selado recuperados pelo commit acima, mais os dois arquivos candidatos. Execução Python 3.12.16 (Linux), processo local com ambiente `env -i`, sem dependências externas, credenciais injetadas, processos de serviço, rede/HTTP ou atuadores invocados pelo teste. **Não certificado deny de rede/volumes no nível OS**; G0 e DG-004.01 continuam NOT_RUN/BLOCKED para execução integrada. Não usar este resultado como prova de sandbox de produção.

Comando na árvore de trabalho:
```bash
PYTHONPATH=. python -m unittest discover -s tests/audit -p test_pef003a_observer.py -v
```

Resultado local final: **10/10 testes PASS**, 1,347 s relatados pelo unittest (não duração de inferência). A suíte entra no discovery existente e no pytest da validação SDK; não editar workflow. Não rodamos a suíte integral nem cenários de carga, CI ainda não executada no candidato.

Comparação off/on/fault para 8 janelas sintéticas por rota, com esperado explícito: NOMINAL → CRITICAL → RECOVERY_IN_PROGRESS (duas janelas) → RECOVERED → CRITICAL (recaída) → UNKNOWN (amostras insuficientes e perda de contexto). Não é holdout DG, oráculo independente prospectivo nem benchmark físico.

| Resultado | Direct | Sealed |
|---|---:|---:|
| Janelas por modo | 8 | 8 |
| Equivalência canônica off/on/fault | 8/8 | 8/8 |
| Amostras retidas on | 112 | 112 |
| Avaliações present de topo | 8 | 8 |
| Avaliações present aninhadas | 72 | 72 |
| History / recovery / compose / diagnostic (cada) | 8 | 8 |
| Amostras perdidas on | 0 | 0 |
| Janelas com falha injetada reconhecida | 8 | 8 |

SHA-256 da sequência canônica (resultados de domínio, não medidas):
- direct: `216c6ed79a0f431cb484f6fdbb8d10e2da673e779a8c8e4591469b2f1b24f35d`
- sealed: `309633da8c6f9fe67e0707061fa1f09d7f158b5261394b61a6b2e0c58a2bcb82`

Tests também verificam ausência de chamada ao clock do observer em modo disabled, capacidade 1 com perda explícita, falha no meio de avaliação com amostra prévia, falha de instalação, ausência de raiz, one-shot, preservação de profiler existente, erro de domínio propagado, no-result, missing/late no seal. JourneyEngine mantém estado e número de chamadas de clock no teste. DurableTemporalSession (SDK schema 2): cinco ingestões por modo com comparação de hashes dos resultados, todas as linhas SQLite ledger, stats antes/depois de reopen e quantidade de chamadas clock. Não afirmar igualdade dos bytes físicos do SQLite nem novo teste do journal v3. Evidência e fontes históricas permanecem byte a byte no diff. Não há medição nova de P99, orçamento de regressão ou gate global.

## 4. Rastreabilidade PEF

| Família | Estado após candidato |
|---|---|
| PC-01 | implementado no adaptador de lab (durações por estágio inclusivas, amostras brutas) |
| PC-03 | parcial: duração da raiz computacional; não publicação nem tempo de conclusão E2E |
| PC-04 e PC-05 | pendentes de oráculo/cutoff e tempo de formação/conclusão; sem inferência derivada da duração da raiz |
| PC-07 | parcial: equivalência canônica e estados esperados sintéticos, não validação completa de criticidade DG |
| PE-05 | parcial: evidência de igualdade observer off/on/fault; overhead quantitativo, variabilidade e budgets NOT_CALIBRATED |
| PG-01/02/06/07 e G0–G7 | não aprovados globalmente; testes locais específicos PASS; gates formais NOT_RUN |

## 5. Critério de aceite e continuidade

Revisar efeitos do profiler, escopo de teste e fronteiras; CI completa do novo head antes de integrar. Não usar esse profiler em produção, nem misturar com outro observador ou chamadas de /metrics. Pré-requisito antes de integração de medição/autorização DG: Freeze & Isolation DG-004.01 com prova de egress deny e isolamento real; ainda não executado. Próxima fatia PEF-003.B após revisão: admissão, persistência e visibilidade por fronteira externa, preservando hashes do journal v3. A avaliação de overhead requer um ensaio físico emparelhado e calibrado separado; não otimizar reducers a partir do número de chamadas isoladamente.

> Igualdade de conhecimento foi demonstrada nos casos testados; igualdade de custo ainda precisa ser medida.
