# PEF-001 — Performance Engineering Framework

**ARKHÉ SENTINEL | Trajectory SDK 0.2.0 + Benchmark Lab | contrato v0.1**
  
Data: 2026-12-17. Estado: **PROPOSTO — NÃO INSTRUMENTADO — NÃO EXECUTADO**. Base de leitura: `dec1451dd83a37b95cf03bd0c0b2698defcefe8d`.
  
## 1. Propósito e fronteiras

Escalar a inteligência sem escalar a incerteza das conclusões. Performance é a capacidade de produzir conhecimento operacional válido, no tempo necessário e com custo verificável. Rapidez sem evidência, recuperação aparente após perda de visibilidade ou redução de cobertura para acelerar CI não constituem progresso.

Este contrato estabelece o método E2E de medição, atribuição, comparação e regressão. Não define SLA, throughput garantido, orçamento numérico final, política de mitigação, arquitetura de produção ou novos motores. Não modifica SDK, simulador, workflows, configurações, autoridade ou critérios de evidência. Defensive SDK 0.3.0, Revenue Radar e PM-001 estão fora do escopo. O catálogo [PEF-001-metric-families.json](PEF-001-metric-families.json) é candidato semântico, não uma lista de instrumentos disponíveis.

**Dependências documentais:** [DG-001](../governance/DG-001-decision-governance.md), [DG-002](../governance/DG-002-severity-evidence-sufficiency.md), [DG-003](../governance/DG-003-human-interaction-decision-authorization.md), [DG-004](../governance/DG-004-experimental-governance-validation.md). PRs #39–42 integradas na base. A integração dos documentos não comprova comportamento de seus contratos. Preservar os limites faseados e a matriz experimental de DG-004. Nenhuma ação real é habilitada pelo PEF.

## 2. As três dimensões (SRP/DDD)

| Dimensão | Pergunta | Unidade lógica | Responsabilidade |
|---|---|---|---|
| Cognitiva (PC) | Quanto custa produzir uma conclusão epistemicamente válida? | avaliação, janela, trajetória, claim | decompor observação, interpretação e conclusão, sem alterar a lógica de domínio |
| Operacional (PO) | Quanto custa sustentar a inteligência sob carga e perturbações? | oferta, evento, commit, fluxo, episódio | admissão, fila, persistência, execução, disponibilidade e recuperação |
| Experimental (PE) | Quanto custa obter evidência reproduzível de confiabilidade? | caso, variante, repetição, job, workflow | fidelidade, cobertura, duração, recursos, comparação e publicação |

O domínio de trajetória permanece independente de relógios de performance, exporters, CI e mecanismos de atuação. Portas/adaptadores de observação são candidatos a investigar em PEF-002; não se assume que existam com esses nomes. Instrumentos observam e não decidem. Não incluir tempos de execução, IDs aleatórios de observação ou amostras de recursos no estado determinístico, hashes de decisão ou regras de risco. Não fundir saúde do serviço monitorado, saúde do SDK, saúde da evidência e saúde do laboratório.

## 3. Mapa de medição E2E

Fronteiras lógicas a localizar no inventário; não são afirmações sobre classes implementadas.

| Fronteira | Início → fim | Medidas e separações |
|---|---|---|
| B0 — fonte | oferta/agendamento → recebimento físico | taxa oferecida real, desvio de pacing, latência de transporte se clocks compatíveis |
| B1 — admissão | recebimento → decisão/recibo de admissão | aceitação, rejeição, expiração, espera, backpressure, resultado desconhecido |
| B2 — persistência | início de comando → confirmação durável contratada | custo de journal, IO, commit, recibo; confirmação não equivale a sucesso de negócio |
| B3 — entrada cognitiva | elegibilidade → entrada/saída de avaliação | latência de fila separada de computação, completude, atraso de janela |
| B4 — motores | início/fim de cada avaliação de estado presente, memória e recuperação | wall time, CPU atribuível, trabalho por motor, qualidade e divergências |
| B5 — composição | entradas dos motores → resultado publicado da avaliação | diagnóstico, suficiência, severidade, conclusão, abstenção e custo; sem sobrescrever as três leituras |
| B6 — governança | proposta/revisão → autorização ou bloqueio simulado quando aplicável | tempos de revalidação, vigência, espera humana separada; sem execução real |
| B7 — recuperação | interrupção → retomada do processamento e posterior visibilidade comprovada | dois marcos distintos; replay, perdas, duplicidade, nova evidência |
| B8 — laboratório/CI | preparação → execução → evidências publicadas | fidelidade do cenário, tempo individual, recursos, tentativas, cobertura, caminho crítico |

Fluxo de observação: sinais → admissão → persistência → avaliações/estado presente + memória + recuperação → composição → conclusão explicável → proposta (se autorizada pelo contrato experimental) → revisão humana simulada. B8 observa o ensaio inteiro. As etapas podem ocorrer parcialmente em paralelo ou em ordem diferente conforme a implementação: mapear o fluxo real, não impor serialização artificial. Medir diretamente a latência E2E; nunca calcular somando P95/P99 das etapas. Instrumentar a publicação de diagnóstico válido, inclusive conclusão de insuficiência, e distinguir essa conclusão de uma declaração de saúde ou degradação.

## 4. Semântica temporal e cognitiva

- Duração local: relógio monotônico, mesma origem/domínio de clock, unidade de armazenamento ns. Timestamp de negócio/evento é outra dimensão. Em processos/máquinas diferentes, só combinar relógios físicos sincronizados com erro e resolução registrados; se não for viável, medir em observador comum ou marcar indisponível.
- A duração de formação da evidência usa início/fim da janela de evento efetivamente observada e cobertura; não confundir intervalo lógico (inclusive time dilation) com tempo físico. Janelas ausentes não são evidência de estabilidade.
- Separar atraso de ingestão, fila, avaliação, publicação/confirmação durável e atraso de formação de evidência. Computação diagnóstica é entrada da avaliação → resultado calculado publicado, sem espera anterior; o inventário declara se persistência faz parte dessa fronteira e reporta também sua subetapa. Para CPU por avaliação, usar CPU da thread/worker quando a atribuição for demonstrável; CPU do processo concorrente só para agregado, nunca replicada por avaliação.
- Conclusão: fixar antes da execução o marco de referência (início da alteração conhecida pelo oráculo experimental e, separadamente, primeiro instante em que a evidência qualificada fica elegível). Medir tempo até a primeira conclusão válida por marco e categoria. Resultado ausente até o horizonte é censurado, com quantidade e horizonte; não eliminar casos, atribuir zero ou confundir abstenção com detecção válida. Distinguir conclusão de janela e conclusão de trajetória.
- E2E operacional: correlacionar conclusão à janela/coorte; medir da primeira e da última recepção admitida pertinente, com cutoff declarado, até publicação do resultado. Manter latência de ofertas rejeitadas/expiradas em seus próprios denominadores. Evitar seleção apenas dos sucessos.
- Antecipação contra baseline: no mesmo cenário, relógio, horizonte, escopo e política congelada do comparador, calcular instante do alerta convencional menos instante do primeiro alerta válido ARKHÉ; positivo significa antecipação, negativo atraso. Reportar pares elegíveis, falsos positivos, omissões, alertas não pareados e censura quando um ou ambos não alertarem. Não fixar 30 s como threshold universal.
- Espera humana e validade de autorização são métricas operacionais de governança, não tempo de inferência. Simular quando DG-004 permitir. Preservar ausência/negação, expiração, revogação e mudança de evidência como bloqueios, nunca contornar para obter melhor resultado.

## 5. Semântica operacional e integridade

Separar taxas planejadas, ofertadas fisicamente, admitidas, rejeitadas, expiradas, encaminhadas, confirmadas duravelmente e concluídas de forma válida. Cada taxa usa a unidade própria (ofertas/s, eventos únicos/s, commits/s, avaliações/s), duração física monotônica e limites de fase registrados. Goodput é quantidade de unidades únicas que atingem a saída válida contratada por segundo, não tentativas nem volume recebido. TPS de autorização de cartões não equivale automaticamente a throughput do SDK; retries e amplificação devem ser distinguíveis.

Conservação de uma coorte fechada (mapear as categorias reais no PEF-002): ofertas = aceitas + rejeitadas + pendentes de admissão + desconhecidas; aceitas únicas = terminais por resultado mutuamente exclusivo + pendentes de resolução + desconhecidas. Duplicidade, reprocessamento e tentativas de transporte são contabilidades auxiliares, não unidades novas. Se a identidade/conjunto de eventos não puder ser reconciliado, registrar a lacuna; não forçar equação apagando perdas. Estado pendente no encerramento da amostra não é perda provada. Rejeição/expiração corretamente registradas são resultados conhecidos, não decisão saudável.

Métricas de recurso: CPU em segundos de CPU acumulada e, para utilização, denominador declarado (tempo de parede e capacidade de cores/quota); RSS em bytes com amostragem e pico observado distintos de high-water do SO; footprint do processo e do container não somados se sobrepostos. IO lógico vs físico, bytes de journal principal vs WAL/SHM ou equivalentes, tamanho final vs crescimento e espaço máximo temporário; escopo e ausência de acesso explicitados. Medir fila (profundidade e idade), tempo bloqueado, overflow, rejeição e backlog remanescente.

Recuperação mede reinício, reprocessamento, resolução de admissão e restabelecimento de visibilidade por evidência suficiente. Primeiro processamento não prova visibilidade restabelecida. Pressão, perda de sinais, expiração e filas devem permanecer explícitas. Nominal com visibilidade insuficiente, autorização indevida, atuação anterior à conclusão ou perda silenciosa são violações de integridade, mesmo com excelente latência.

## 6. Semântica experimental e CI

Medir duração de setup (checkout, dependências, imagens, serviços), aquecimento, cada caso e suíte, coleta/publicação de artefatos e teardown; registrar fila de CI, tempo de parede do workflow, jobs/attempts e caminho crítico. Soma de duração dos jobs é consumo agregado, não wall time quando há paralelismo. Diferenciar timeout de execução, espera por prontidão, infraestrutura externa e lentidão do código. Logs de CI e segundos de job não são latência cognitiva. Recursos e eventual custo financeiro requerem origem e unidade verificáveis; não inferir custo quando não disponível.

Otimização experimental: inventariar repetição de casos, parâmetros, cobertura e dependências compartilhadas; qualquer desduplicação ou paralelização exige equivalência de cobertura e isolamento comprovados. Não apagar testes, aumentar tolerâncias de erro, forçar retries até verde, reduzir evidência ou mascarar falhas para acelerar a CI. Retentativa é nova tentativa registrada, não substituição da observação original. Timeout é limite defensivo, não SLA de aplicação.

## 7. Protocolo de coleta, comparação e baseline

1. Congelar antes do ensaio commit/versão do SDK, laboratório, dependências, políticas, parâmetros, oráculo/resultado esperado, comparador, versão de instrumentos, dataset/seed e hash, relógios, pacing e ambiente (CPU/quota, memória, SO/runtime, storage, concorrência, runner, caches). Declarar diferenças inevitáveis. Nunca regular thresholds no conjunto reservado de validação.
2. Testar coleta passiva com replay determinístico: instrumentação ligada/desligada sob mesmas entradas e clocks de domínio controlados; comparar decisões, estados, evidência, ordens relevantes e hashes determinísticos. Medir overhead de CPU, memória e latência; falha de exportação/observação deve ser registrada e não elevar autonomia.
3. Usar perfis nominais, pico legítimo, drift progressivo, choque abrupto, recuperação sustentada, oscilação, queda de demanda, dados atrasados/ausentes, sobrecarga, reinício com perda/durabilidade e carga sustentada. Condições de DG-004 governam cenários de decisão. Não misturar carga real, replay acelerado e tempo lógico. Preservar pelo menos um cenário nominal sem falsa intervenção.
4. Definir warmup, estado inicial, drenagem, horizonte e política de parada antecipadamente. Separar cold/warm. Não reiniciar memória entre fases para ocultar incerteza; comparar coortes e fases preservando histórico. Fazer primeiro um ensaio físico breve controlado; ensaios físicos de 5/15/60 min somente conforme ciclo de vida, capacidade de journal e critérios de segurança comprovados, não uma promessa de execução nesta etapa.
5. Comparar baseline/candidato com mesmos perfis, recursos, entradas e contratos; intercalar ordem de execução de forma controlada, registrar seeds fixas e perfil independente de validação. Usar ao menos três repetições independentes no piloto descritivo; definir amostra maior pela variabilidade e resolução de cauda antes de concluir. Não confundir repetição com generalização; runners compartilhados podem introduzir ruído e devem ser identificados.
6. Distribuições P50/P95/P99 por execução e fase, n, unidade, escopo, min/max e média quando útil. Para amostras brutas completas, método nearest-rank com índice ceil(p*n), p entre 0 e 1; caso agregado/histograma aproximado, explicitar buckets e erro. P99 de poucos dados tende ao máximo: sinalizar baixa resolução, não declarar cauda estável. Nunca fazer média de percentis; se houver pooling, justificar população/pesos e recalcular de dados compatíveis. Reportar incerteza/variabilidade entre repetições, falhas, censura, descartes e amostras ausentes.
7. Reportar delta absoluto e relativo quando denominador não nulo e semântica comparável. Baseline não é meta. Limites de regressão e tetos/objetivos por perfil serão propostos após aferição e revisão humana (PEF-004/007). Sem critério predefinido de comparação não declarar regressão tolerável nem PASS numérico.

## 8. Evidências históricas e lacunas verificadas

Estas observações descrevem execuções específicas, não certificam os gates do PEF.

- [EXP-004.09.06.C — relatório](../trajectory-experiments/exp004-09-06c/REPORT.md): uma execução física medida de 60.000121 s, 408 ofertas, 204 admitidas e 204 rejeitadas (inclui 6 overflow externos); 204 admitidas = 192 encaminhadas + 12 expiradas. São três fases: 15 s baseline a 3,2 ofertas/s (48/48 admitidas), 22,5 s sobrecarga a 12,8 (84/288 admitidas), 22,5 s carga reduzida a 3,2 (72/72). Seis janelas da fase reduzida ainda apresentaram visibilidade degradada: retorno de carga não comprovou recuperação de percepção.
- P99 de recibo reportado 1,259 / 281,913 / 1,734 ms nas três fases; resulta da fronteira do ensaio, não de inferência. P50 de decisão desde o tick físico final devido: 306,690 / 445,718 / 306,408 ms; inclui espaçamento programado e não pode ser interpretado como CPU/compute. CPU total 1,203 s; RSS primeiro/último amostrado 25.239.552 / 28.631.040 bytes; arquivo principal do journal 6.795.264 bytes; não representa todo IO/footprint transitório nem high-water de RSS.
- Cenários dilatados de 5/15/60 min não comprovam carga sustentada física nessas durações. Uma execução de 60 s não determina saturação máxima, throughput de produção ou curva de capacidade. Continuidade lógica de EXP-004.09.06.D não comprova compactação/rotação, múltiplos escritores ou capacidade ilimitada.
- [PR #38](https://github.com/creusiobd/arkhe-benchmark-lab/pull/38): no snapshot de leitura ainda aberta; head ac0b453ed4882e2f920895efbe8791426ffe4397 com workflows aprovados conforme histórico consultado. A main ainda conserva timeout de 10 min no workflow de resiliência, enquanto a mudança de 30 min está na PR. O [run anterior de unit](https://github.com/creusiobd/arkhe-benchmark-lab/actions/runs/50042064124) registrou 581 testes em 554,094 s (Python 3.11) e 651,128 s (3.12); [run de resiliência](https://github.com/creusiobd/arkhe-benchmark-lab/actions/runs/50042064197) cancelado por timeout. São durações de testes, sem atribuição de causa ou orçamento cognitivo. Reavaliar integração da PR #38 antes do freeze experimental e investigar a duração individual das suítes; não aumentar timeout neste contrato.
- DG-004 contém matriz protocolar, não evidência de execução. As CIs anteriores verificaram workflows existentes, não todas as novas regras documentadas.

## 9. Gates PG — critérios de avaliação

| Gate | Obrigação | Critério e estado inicial |
|---|---|---|
| PG-01 — Integridade | conservação, identidade, perdas explícitas, igualdade de replay | nenhuma violação em casos aplicáveis executados; NOT_RUN |
| PG-02 — Cognitiva | fronteiras, P50/95/99 com n, CPU/trabalho atribuível, tempo de formação/conclusão, qualidade | completude e validade da coleta; orçamento NOT_CALIBRATED; NOT_RUN |
| PG-03 — Operacional | taxas por fronteira, goodput, filas, recursos, persistência e overhead | contabilização e perfil de carga real; orçamento NOT_CALIBRATED; NOT_RUN |
| PG-04 — Resiliência | interrupções, recuperação de admissão/visibilidade, distinção entre retomar e restaurar | evidência de continuidade e ausência de falsa saúde; orçamento temporal NOT_CALIBRATED; NOT_RUN |
| PG-05 — Experimental | fidelidade, cobertura, isolamento, duração e recursos | evidências reproduzíveis, custo/tempo registrados; orçamento NOT_CALIBRATED; NOT_RUN |
| PG-06 — Regressão | comparação emparelhada e regra congelada | delta e incerteza, nenhum ganho às custas de qualidade; limites NOT_CALIBRATED; NOT_RUN |
| PG-07 — Governança | decisão só com evidência suficiente, interação/autorização e limites DG | nenhuma violação em casos aplicáveis executados; NOT_RUN |

PG-01 e PG-07 são invariantes absolutos, não tolerâncias compensáveis por ganho de velocidade. PG-04 também bloqueia falsa saúde e perda silenciosa. PG-02–05 permitem revisar completude de medição independentemente de orçamento, com resultado separado. PG-06 não pode aprovar regressão sem limite predefinido. Zero ocorrências em amostra incompleta não prova zero risco. Estados: NOT_RUN, BLOCKED (pré-condição ausente), INCONCLUSIVE (evidência insuficiente), FAIL (violação), PASS (somente critério explicitamente avaliado e comprovado). NOT_CALIBRATED é estado de orçamento, não aprovação de teste. Não divulgar PASS global de performance antes de calibração, execução e revisão. Registrar critério avaliado, evidência e versão por gate/caso.

O PEF complementa G0–G7 do DG-004, não os substitui: congelamento e isolamento (G0), integridade dos sinais e comportamento cognitivo (PG-01/02/04), governança das decisões (PG-07), telemetria de performance (G6/PG-02–06) e encerramento fundamentado (G7). A matriz DG tem precedência em suas próprias condições; nenhum gate de performance concede autoridade, contorna fases ou altera o oráculo.

## 10. Evidência, auditoria e modelo de observação

Manifesto de execução futuro: run ID, commit base/candidato e SDK, IDs dos casos/variantes/seed/repetição, versões/hashes de política/oráculo/dataset e instrumentos, relógios e ambiente, carga prevista/observada, configuração, início/fim/encerramento, perdas de amostra, cobertura, dados brutos, resultados/percentis por fase e denominador, contabilidade final, limitações, status de cada gate e comandos/reprodutor. Arquivos imutáveis por tentativa; registrar checksum dos artefatos, referências do CI e vínculo entre resumo e dados. Não sobrescrever execução falha por retry posterior.

IDs de evento, trace, claim, incidente, usuário/transação e run não são labels de métricas de alta cardinalidade. Usar conjunto finito de dimensões como etapa, resultado e perfil controlado; mapear cardinalidade máxima, proteger dados sensíveis e correlacionar por referência em logs/traces/artefatos autorizados. Exportação, sampling, perdas e custo do observador precisam ser medidos; ausência de evidência é explicitamente desconhecida, não zero. A coleta de integridade não deve ser amostrada de forma a impedir conservação. Nomenclatura, tipo, unidades e labels concretos serão inventariados em PEF-002.

## 11. Sequência de trabalho e aceite desta entrega

| Etapa | Entrega | Dependência/limite |
|---|---|---|
| PEF-001 | contrato e catálogo semântico | revisão humana; somente documentação |
| PEF-002 | inventário real E2E | localizar arquivos/classes/funções, métricas existentes, fronteiras, unidades, evidências, lacunas, riscos e candidatos limitados; não instrumentar ainda |
| PEF-003 | instrumentação proposta e validação de não interferência | aprovar inventário, verificar isolamento e políticas DG |
| PEF-004 | baseline física reproduzível e calibração inicial | precondições DG-004.01, planos de coleta e limitação de carga |
| PEF-005 | profiling e identificação de gargalos | baseline e análise por dimensão; não inferir gargalo do timeout |
| PEF-006 | otimização isolada e comparação | regressão funcional/epistêmica e de performance |
| PEF-007 | gates automatizados de regressão | critérios calibrados, versionados e revisados |

DG-004.01 (Freeze & Isolation) deve coordenar as revisões e integrações pendentes e preceder experimentos que dependam do protocolo DG. Etapas posteriores são propostas, cada uma com revisão e versionamento independente. Não há autorização para ativação autônoma ou implantação real.

Aceite documental de PEF-001: três dimensões e fronteiras explícitas; critérios temporais/conservação/reprodutibilidade; gates com estados reais e budgets não calibrados; catálogo coerente; limitações históricas rastreáveis; escopo restrito à documentação. Revisão do conteúdo não equivale à aprovação de testes ou capacidade. Próximo passo após aprovação: PEF-002, sem criar novos motores.

> A inteligência só é escalável quando o custo de conhecer e os limites do conhecimento permanecem mensuráveis.
