# PEF-003.B.02 — Admission & Persistence Observer

ARKHÉ SENTINEL | Trajectory SDK + Benchmark Lab | candidato experimental v0.1  
Base: `5c451f3d67ba67054f12804108597d82fb8b26e3` (merge PEF-003.A / PR #45).  
Data: 2026-12-18. Estado: candidato local — teste focado PASS — CI e isolamento formal pendentes.

## 1. Escopo e contrato

PEF-002 exige PO-01–05/09 e PE-07 para a PEF-003.B. Esta fatia cobre **PO-05 parcialmente**, separando duração do comando externo de uma chamada explícita ao commit do journal v3. Não conclui PEF-003.B; demais fronteiras têm etapas próprias. Nenhuma alteração em SDK, journal, lifecycle, app, OTel, CI, config, histórico ou versões. Sem scrape de /metrics, atuador ou publicação.

A host chama `AdmissionObserver(enabled=True).run(target, ..., journal_db=owner.db)` para DurableAdmission, ou indica `owner.j.db` para Lifecycle.submit. Instanciar um observer por comando. O padrão é desligado. O alvo é chamado uma vez; retorno/exception de domínio inalterados. Report separado (dataclass frozen); sem payload, IDs, labels arbitrárias, frames retidos, exportação ou I/O próprio. A conexão é identificada por identidade; outra conexão ou autocommit não é medida como commit do journal. O observador não lê SQLite, nem classifica recibos, não conta eventos de negócio e não modifica relógio virtual.

Usa sys.setprofile CPython no thread corrente. Hook pré-existente não é substituído. Não usar em concorrência, async, reentrância, produção ou simultaneamente com PEF-003.A. Clocks injetados nos testes são puros, não atuadores. Observer não prova passividade temporal: o profiler recebe eventos de chamadas Python/C e acrescenta overhead. Se detach falhar, descartar processo experimental; se outro hook deslocar nosso callback, não sobrescrever o hook alheio. Não há suporte a clocks adversariais nem código que manipula deliberadamente o profiler para forjar medição.

| Campo | Semântica |
|---|---|
| status | not_run, disabled, complete, unsupported_target, blocked_existing_profiler, install_failed, observer_error, clock_invalid, multiple_commits, unbalanced, hook_displaced, detach_failed |
| command_outcome | returned / raised (sem declarar sucesso de domínio) |
| command_ns | perf_counter_ns local, intervalo inclusivo em torno da chamada externa; não tempo de fila |
| commit_calls | número de c_call reconhecidos enquanto houve coleta válida; se status incompleto, somente prefixo conhecido |
| commit_outcome | returned / raised para a chamada explícita de sqlite3.Connection.commit |
| commit_ns | diferença local entre c_call e c_return/c_exception da conexão-alvo; inclui custo da observação |

O máximo suportado é um commit explícito por observação. Segundo commit torna a população incompleta, com durações censuradas; o domínio continua. Para status diferente de complete, nenhum tempo é publicado. Complete com zero commits não significa automaticamente retry/replay, ausência de gravação, ou falha: confirmar por recibos e reconciliação externas. Complete com commit returned tampouco equivale a confirmação do catálogo ou fim do comando. Não inferir tempo de fsync, armazenamento físico, transação inteira, ACK externo, ou persistência remota. Lifecycle usa autocommit no catálogo; seu tempo está incluído na duração externa, não isolado por este observer.

## 2. Reprodução focada

Linux, Python 3.12.16; 52 blobs recuperados da base e validados pelo Git blob SHA-1, incluindo configs do laboratório. Env local limpo (env -i), sem chamadas de rede, serviço app, credenciais ou atuadores iniciados pelos testes. Não é prova de deny de egress ou de isolamento de volumes pelo OS: DG-004.01 continua pendente. O primeiro ensaio local retornou 3 erros de setup por duas configs do lab ausentes na cópia parcial; após recuperá-las e conferir seus hashes, os testes focados passaram. A versão final usa subprocesso isolado do discovery para reduzir colisão de módulos e hooks; não houve reexecução de gate GitHub.

```bash
PYTHONPATH=. python -m unittest discover -s tests/audit -p test_pef003b_observer.py -v
```

Resultado final: 1 teste de integração do discovery PASS, executando 12 testes focados PASS (0,152 s do unittest interno; 0,366 s do wrapper). Durações de execução da suíte não são latência ou benchmark.

- off/on/fault: igualdade canônica de recibos (inclusive repetição de request_id), snapshot, linhas do journal e binding, com 2 janelas; reopen verifica anchor e igualdade de registros.
- Cenários incluem ACCEPTED, BACKPRESSURE_ITEMS, INVALID, expiração, CRITICAL com visibilidade DEGRADED e ausência de retorno saudável após perda.
- Lifecycle: after_intent sem commit explícito e after_journal com commit explícito apesar de exceção externa; reopen e reconciliação com âncora anterior; igualdade canônica do catálogo/estado entre os três modos.
- Falha antes de commit: zero chamadas explícitas, exceção original, reopen confirma estado anterior; não confundir com ausência de persistência em caso geral.
- Clock inválido no meio da medição, erro inicial, hook já instalado, instalação negada, hook deslocado, detach negado, múltiplos commits, commit com exceção, conexão alheia/autocommit, observer one-shot e disabled sem relógio.
- Nenhuma alegação de igualdade byte a byte dos arquivos físicos SQLite, de durabilidade em crash físico ou de latência neutra. Equivalência restrita às coortes sintéticas testadas.

## 3. Pendências e gates

| Família | Estado |
|---|---|
| PO-05 | parcial: duração inclusiva do comando e commit explícito local; catálogo/autocommit, latência física, reconciliação abrangente pendentes |
| PO-01, PO-02, PO-03 | pendentes: contabilidade, taxas únicas por fronteira e filas |
| PO-04 | pendente: ligação causal de recibos a conclusão válida, cutoff e censura |
| PO-09 | parcial apenas em teste de igualdade de recuperação lógica; temporização de interrupção/reopen/ready/visibility pendente |
| PE-07 | pendente: pacing e horizontes separados |
| PE-05 / overhead | NOT_CALIBRATED |
| CI, matrizes Linux/Windows, DG-004.01 e G0–G7 | não executados para o candidato |

Próxima fatia PEF-003.B.03: filas externas/internas, conservação de eventos, perda e taxas por coorte, sem redefinir forward como conclusão. A publicação em branch/PR aguarda confirmação da main pós-merge; não modificar gates, não reexecutá-los em busca de resultado verde e não autorizar aprovação automática.
