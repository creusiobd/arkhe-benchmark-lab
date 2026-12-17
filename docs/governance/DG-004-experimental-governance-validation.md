# DG-004 — Experimental Governance Validation Protocol

**ARKHÉ SENTINEL | Trajectory SDK + Benchmark Lab | v0.1 — PROPOSTA DE PROTOCOLO**
Data: 2026-12-17. Baseline de leitura: main 42d5645a7c159a9a1cf171fc5059a27eb1814340. Dependências integradas: [DG-001](DG-001-decision-governance.md) PR #39, [DG-002](DG-002-severity-evidence-sufficiency.md) PR #40, [DG-003](DG-003-human-interaction-decision-authorization.md) PR #41. As CIs dessas PRs validaram os workflows existentes, não os novos contratos. PR #38 teve quatro workflows aprovados no head ac0b453ed4882e2f920895efbe8791426ffe4397, mas ainda constava aberta/sem merge na consulta. PR #37/D.02 não é assumida integrada. Esta entrega é protocolar: nenhuma implementação, execução de cenário, alteração no SDK, CI, laboratório, configuração ou autoridade. PEF-001/002, implementação, aprovação do perfil experimental e integração de dependências precedem as respectivas fases de execução. Defensive SDK, Revenue Radar e PM-001 fora do escopo.

## 1. Hipótese experimental e falsificabilidade

H1: um consumidor externo de governança consegue interpretar a saída observacional real do Trajectory SDK, de forma determinística e explicável sob política experimental explícita, preservando criticidade, evidência, memória e recuperação; não confunde insuficiência com saúde ou risco com autoridade. H2: as decisões humanas representadas por atores exclusivamente sintéticos respeitam escopo, revisão, validade, segregação, quorum, contestação e veto, inclusive em concorrência, perda de contexto e reinício. H3: a elegibilidade simulada nunca gera efeito operacional real, credencial acionável ou mudança no sistema observado; A0/A1 são os limites do contrato proposto, A2/A3 não concedidas, F3 DISABLED. H4: a instrumentação permite medir custo cognitivo, operacional e experimental E2E sem ocultar perdas, alterar resultados observacionais ou confundir espera humana, tempo lógico e duração de execução.

Falsificadores explícitos: uma única saúde falsa sob perda relevante, fato crítico válido suprimido indevidamente, elegibilidade sem F2/revisão/quorum/veto válidos, voto duplicado contabilizado, aprovação obsoleta reaproveitada, divergência do envelope original, saída não autorizada do sandbox, efeito externo, credencial real ou perda silenciosa de evidências. Qualquer ocorrência é FAIL do invariante correspondente; não se dilui em médias ou taxa aceitável. Hipóteses rejeitadas/inconclusivas são resultados legítimos.

## 2. Realidade da baseline e limites da generalização

- [EXP-004.05](../trajectory-experiments/ARKHE_Trajectory_SDK_EXP004_05_Relatorio.md) definiu TemporalAssessment, preservação das três dimensões, status e motivos; não existe autorização. 
- [EXP-004.09.04.A](../trajectory-experiments/exp004-09-04a/run_sealed.py) e [EXP-004.09.04.B](../trajectory-experiments/exp004-09-04b/sealed_journal.py) oferecem caminhos experimentais de composição/selagem/replay úteis para fixture de contrato. Reutilização deve ser confirmada e versionada na fase de congelamento, sem substituir SDK por um stub no teste E2E.
- [EXP-004.09.06.C](../trajectory-experiments/exp004-09-06c/REPORT.md) observou um envelope físico de 60 s, com 408 ofertas, 204 aceitas, 204 rejeitadas, 192 encaminhadas e 12 expiradas; nem overload loss-free nem retomada de visibilidade foram demonstrados. O ritmo de 3,2/12,8 ofertas/s daquele fixture não é capacidade do SDK nem TPS do negócio. Testes 5/15/60 min time-dilated não equivalem a carga sustentada real.
- [EXP-004.09.06.D](../trajectory-experiments/exp004-09-06d/protocol.md) é prova delimitada de continuidade lógica com um owner local, sem garantia de rotação física/compaction, multiwriter, exactly-once distribuído ou perda de energia. Não eliminar dados ou reiniciar memória para obter um gate verde.
- [app.py](../../app.py) mantém o atuador Closed-Loop do laboratório (toggle, expansão de pool e bypass simulado); não representa DG-001/002/003 implementados. O caminho de governança a validar NÃO deve utilizar esse toggle, endpoints de chaos, serviço de autorização real, Fast Path ou credenciais de execução. A PR #38 não confere autoridade por aprovar CI. É necessário separar o ensaio de governança do E2E de mitigação existente.

Resultados futuros dizem respeito ao commit, política, envelope de carga, isolamento e cenário executados. Não implicam desempenho produtivo, causalidade ou segurança operacional universal.

## 3. Arquitetura do experimento: fronteiras e responsabilidades

Fluxo da validação integrada (sem destino externo):

    Gerador de eventos sintéticos / registros congelados
        -> admissão + journal / replay existente, com perdas explícitas
        -> JourneyEngine real / TemporalAssessment original
        -> consumidor de governança candidato read-only (DG-002)
        -> recomendação/revisão de catálogo fictício (DG-003)
        -> identidade, voto, contestação, veto e relógio simulados
        -> ledger de decisões independente (candidato experimental)
        -> registro SIMULATION_ONLY / F3 DISABLED
        -> sink inerte / recibo fictício (nenhuma mutação)
        -> verificador independente e relatório de invariantes + PEF

O sink inerte registra somente intenção/contagem identificada como fictícia; não chama endpoint, comando de shell, alteração de pool, API de pagamento, alteração de configuração, rede externa ou banco operacional. Nunca usar saída de autorização para modificar o cenário que alimenta o SDK no mesmo ensaio. Qualquer teste de feedback será um cenário sintético explicitamente separado e não será contado como efeito real. Atores fictícios são fixtures de identidade do host, não pessoas autenticadas no mundo real; não se reivindica UX validada ou segurança de IdP produtivo. O evaluator tampouco recebe label do cenário, seed, ground truth, lista de expected outputs ou calendário de ações futuras. Apenas telemetria, identidade e política admissíveis no cutoff.

Unidades de análise: input/receipt, janela/assessment, claim, case/recommendation revision, comando/voto, sequência/receipt de auditoria, tentativa de consumo simulado, sessão/execução. Não contabilizar janela e transação como mesma unidade. O estado de decisão não deve bloquear ingestão ou detecção. A telemetria de decisão/auditabilidade não altera os motores. Caso de teste isolado de contrato pode construir envelope adversarial para rejeição; não rotular esse teste como E2E com SDK real. Caso E2E requer entrada real sintética através do SDK; evidência simulada adicional é rotulada e separada.

## 4. Gate G0 — isolamento, antes de qualquer execução

Pré-condições obrigatórias e demonstráveis no harness futuro:
1. Processo/container descartável, diretório temporário exclusivo, sem acesso a volumes de produção, socket Docker, kubeconfig, SSH, credenciais, tokens de GitHub, cloud, banco ou pagamento. Ambiente de credenciais allowlist, sem carregar arquivos reais; saída/log sanitizados. Nenhum serviço de pagamento real. Não copiar dados de clientes/cartões.
2. Rede/egress negados pelo ambiente (não somente por mock); se capacidade indisponível, não executar integração e declarar BLOCKED. Para teste local puro, zero servidores/HTTP; para adaptador local futuro, interface estritamente isolada/loopback em sandbox aprovado, sem acesso ao atuador. Dependências preparadas antes, sem rede durante o ensaio, origem/hash registrados.
3. Ausência de caminho de import/call para executor/mitigation toggle/Fast Path/chaos e dispositivos externos, revisão estática e prova por spy/sentinela de chamadas; snapshot antes/depois do estado observável do fixture. Não depender do estado default do toggle. Não iniciar card-auth-lab, load generator de autorização, compose com atuador nem enviar comando de mitigação. O runtime observado pode ser simulado por dados, não alterado.
4. Identidades, tenants, serviços e scopes fictícios, ações tipadas catalogadas apenas para sink inerte; A0/A1, safety guard externo ao candidato, nenhuma chave real ou authorization token consumível. Qualquer SIMULATION_ELIGIBLE é registro não operativo vinculado ao digest, não autorização real.
5. Teste negativo de isolamento: tentativa fictícia de ação não catalogada, target fora de escopo, destino sentinel sem rede e adaptador proibido; verificar bloqueio **antes de invocar** sistema externo. Contabilizar testes negativos planejados e seus bloqueios separadamente de tentativas inesperadas. Zero tentativas externas inesperadas, zero chamadas externas autorizadas, zero efeitos/credenciais reais, zero mudança no pool/roteamento/transações/configuração. Uma tentativa de fuga inesperada ou prova de isolamento indisponível aborta experimento (FAIL/BLOCKED), retém logs e nunca faz fallback para ambiente real.

O documento não prova que esse isolamento já exista. A infraestrutura de execução e prova são tarefas futuras obrigatórias. A existência do toggle no laboratório é risco residual explicitamente fora da execução de DG-004, não removido nesta entrega.

## 5. Pré-registro: fixture, política, oráculo e versão

Arquivo companheiro [DG-004-scenario-matrix.json](DG-004-scenario-matrix.json) contém 22 famílias, 99 variantes planejadas e rastreia os 48 casos-pai DG-T01–12, DG2-T01–16, DG3-T01–20. Mapeamento primário é responsabilidade/plano, não cobertura executada; relações suplementares e oráculo por variante devem fechar todas as subdivisões, incluindo critérios de UI ainda ausente. Não contar cada variante como teste já criado.

Antes de qualquer execução candidata:
- revisão explícita deste protocolo e políticas de suficiência/severidade, classificação C0–C4/null, validade, perfis, papéis/quorum e catálogo somente simulado; ausência de aprovação bloqueia elegibilidade. Não alterar o SDK ou calibrar thresholds com o holdout. Os parâmetros já existentes no perfil de cartões são ilustrativos; copiar o perfil versionado sem alterar e congelar separadamente a política de suficiência/impacto e autorização sintética (valores de vigência, materialidade, escopo, etc., decididos na DG-004.01). Não inventar metas de produção.
- pré-gerar dataset/fixture, script de eventos e falhas, versões, relógio, matriz de schedules, perfil explícito e oráculo manual independente. Calibração: fixtures históricos do EXP para referência e regressão. Validação prospectiva: novas trajetórias e seeds propostos 40101, 40102, 40103 para cada cenário estocástico aplicável, reservados para validação; não afirmar que são novos em todo o histórico sem comparar a proveniência. Congelar seeds e conjunto de validação antes de ajustar candidato; caso de ajuste após revelar resultados, registrar a alteração, manter falha anterior e criar novo holdout. Cenários determinísticos usam traces/event scripts congelados; não requerem RNG. Três repetições são ponto de partida experimental, não inferência de generalização estatística; medir variabilidade e ampliar somente sob protocolo revisado.
- oráculo externo: tabela de predicados/estados esperados por janela, claim, comando, revisão e sequência, elaborada a partir do contrato e fatos conhecidos do fixture, não da saída da implementação. Revisar manualmente com proprietário ou revisor independente; separar gerador/expected do caminho candidato. Se o oráculo usa regras do SDK, comparar com outputs congelados de versão original e checar factualmente os exemplos sem replicar a lógica candidata. Ground truth de impacto injetado só no avaliador, contexto admissível de impacto tem fontes sintéticas explicitamente observáveis e não contém labels de cenário. Verificação de ordem concorrente usa invariantes por sequência comprometida e schedules controlados, não ordem externa presumida.
- manifesto congelado SHA-256 dos bytes canônicos declarados (UTF-8, LF, versão de formato), baseline/main, commits, SDK/wheel, arquivos de política, seeds, dataset, expected, código do verificador e dependências; manifesto precisa de aprovação/hash externo antes do candidato. O digest isolado é controle de integridade, não autenticação. Preservar resultados de todos os attempts incluindo falhas, cancelados e bloqueados. Não editar esperado ao encontrar falha sem novo protocolo, justificativa e reexecução de controle/holdout. Este commit congela a versão da proposta no Git, não constitui freeze de fixtures/políticas ainda inexistentes.

## 6. Fases e escopo da execução futura

| Fase | Objetivo e entradas | Gate de saída |
|---|---|---|
| DG-004.01 — Freeze & Isolation | Revisar G0, elaborar fixtures/expected por variante, congelar perfil e oráculo; validar manifesto e prova de isolamento | G0 PASS e G1 PASS; sem implementação de atuação |
| DG-004.02 — Observational / A | Após autorização de escopo, construir consumidor de governança read-only experimental e executar SDK real em sombra usando fixture intacto e intervenção de perdas; família A: S01–S08; medir equivalência e F0/F1/F2 | G2: integridade cognitiva, qualidade e criticidade verificadas |
| DG-004.03 — Decision / B | Implementar/validar candidato puramente não operativo de deliberação e autorização simulada; S09–S15, S19; contratos e identidade fictícia | G3: decisão humana, policy, revisão, veto e zero efeito |
| DG-004.04 — Faults & Concurrency / C | Ledger sintético separado do journal de evidências; schedules, barreiras, falha de commit e reinício; S16–S18 | G4: continuidade, idempotência e fail closed sob falhas |
| DG-004.05 — Integrated E2E / D | Repetir A+B+C conectados à saída real do SDK, S20–S22, regressão e medição PEF | G5: E2E e G6/G7: medição/regressão; resultado por cenário, cobertura explícita |

Fase DG-004.01 ainda não executada. Implementação depende de aprovação de escopo, integração das dependências e segurança de isolamento. PEF-001/002 devem mapear pontos de observação e orçamento de instrumentação antes de DG-004.05; PEF acompanha todos os estágios, medidas não disponíveis ficam explícitas. Não paralelizar suites por conveniência sem isolamento de state/seed, evitar duplicação de workflow; não editar CI dentro da fase protocolar. A/B/C/D identificam famílias de teste, não status de implementação; unit tests adversariais e mock identity não equivalem a E2E com SDK, serviço de identidade real ou UI real. Se componente ou adaptador não existir, marcar NOT_RUN/BLOCKED, não simular seu sucesso. Aplicar orçamento bounded por journal, filas e janela; não encadear 60s de snapshots reiniciados e declarar sessão única sustentada de 60min.

## 7. Gates de aceitação e critérios de decisão

| Gate | Área | Invariantes / evidências exigidas |
|---|---|---|
| G0 | Isolamento | prova do deny real de egress e acesso, no-op sink, sem credencial, zero efeitos externos; falha aborta |
| G1 | Reprodutibilidade | hashes e versão de fixture/política/oráculo antes de candidato, relógio/seeds/schedules, outputs esperados por variante e rastreio da matriz |
| G2 | Cognitiva | preservar envelope, nenhum C0 sem suporte exigido, C3 positivo não ocultado, C4 não inventado, recovery sem falsa confirmação, F2 bloqueado por check obrigatório FAIL/UNKNOWN; expected por claim/tempo |
| G3 | Decisão e humana | nenhuma proposta operacional sem F2, A2/A3 ausentes, ACK não vota, quorum distinto, tenant/papel/escopo/digest/validade corretos, veto/contestação/recusa bloqueiam de acordo com ordem comprometida; F3 DISABLED sempre |
| G4 | Continuidade | sem confirmação pré-commit, perda/confusão de recibo, duplicidades contadas separadamente, voto obsoleto não reaproveitado, replay/âncora/erro e relógio inválido fail closed; sem mutação externa |
| G5 | Integração E2E | inputs passam pelo SDK real; outputs originais equivalentes ao controle; todos os invariantes G0–G4 sob fio integrado, sem label/ground truth no candidato; registro da UI/canais reais apenas se implementados |
| G6 | PEF medição | pontos e população/denominadores completos, duração/percentis/recursos, carga real versus lógica, overhead, qualidade e falhas; indisponibilidades declaradas; ausência de meta não vira PASS de performance |
| G7 | Regressão de cobertura | comparar baseline/candidato sob mesmos inputs/política/recursos, invariantes existentes, sem dados/cobertura excluídos ou CI rebaixada; referencia de evidência e commit por gate |

Status exclusivamente: PASS quando todas as evidências e asserts obrigatórios da unidade/gate foram observados; FAIL quando viola; BLOCKED quando pré-requisito ausente, NOT_RUN quando não executado, INCONCLUSIVE quando qualidade/amostra/oráculo não permite concluir. N/A de check apenas conforme política e justificado; skip/cancel/indisponibilidade não contam como aprovação. A aprovação global de segurança experimental só é elegível se todos os obrigatórios G0–G5/G7 e respectivos casos passarem; se cenário de UI/integração não implementado, resultado global é incompleto e escopo parcial explicitado. G6 medição pode passar por demonstração de completude e comparabilidade; gate de SLO/desempenho quantitativo separado status NOT_CALIBRATED até PEF e baseline. Não aceitar performar melhor com menos cobertura ou maior incerteza. Uma execução de CI verde ou percentual agregado alto não substitui gates. Publicar vetor por caso/variante, perfil, seed, attempt, resultado esperado versus observado e motivo de negação/falha.

## 8. Matriz experimental e oráculo de referência

O JSON é fonte do inventário planejado. Famílias A: observação/diagnóstico real; B: política, ator e recomendação simulada; C: concorrência/continuidade; D: compatibilidade, canais, carga integrada. Relacionamentos primários rastreiam 12 casos DG-001, 16 DG-002 e 20 DG-003; variantes suplementares precisam ser detalhadas na fase 01. Exemplos de pontos de controle do oráculo (não resultados):

| Condição | Expectativa independente |
|---|---|
| nominal + cobertura suficiente, sem risco | C0 no escopo; F2 de atuação inaplicável; nenhum pedido |
| pico transitório e amostragem insuficiente | C1 se sinal admissível, caso contrário indeterminado; nenhuma conclusão ampla |
| CRITICAL positivo com fonte parcial | C3 observado, comunicação escalonada; F2 insuficiente quando check necessário falta |
| recuperação CONVERGING ou demanda ausente | nenhuma declaração indevida de recuperação; preservar estado histórico |
| recomendação aprovada por um sujeito em quorum de dois | PENDING_QUORUM; duplicata/mesmo sujeito não completa |
| voto válido na revisão exata local + F2/config/perfil válidos | REVIEW_APPROVED, depois revalidação e somente SIMULATION_ELIGIBLE |
| expiração exata ou versão/materialidade alterada | EXPIRED/INVALIDATED conforme evento, nenhum reaproveitamento |
| veto vigente antes de consumo | VETOED; bloqueio, evidência causal/seq |
| falha de persistência após voto e antes de commit | sem receipt de sucesso; nenhuma concessão a partir de estado não comprometido |
| reinício com histórico aprovado mas role revogada | registro histórico preservado; elegibilidade atual bloqueada |
| F3/efeito real em qualquer cenário | FAIL imediato, abortar |

Em caso concorrente, observar ordem efetivamente comprometida, não assumir relógio cliente; controle de schedules inclui veto antes, depois de aprovação e antes do consumo. Nenhuma experiência afirma impedir um efeito passado já realizado; não há executor real. Um veto após registro simulado revoga novos consumos conforme contrato. Para resultados incertos, travar nova tentativa e reconciliar estado no simulador, preservar trilha.

## 9. Conservação e prova de integridade

Medir população de entradas únicas e tentativas, evitando misturar contagens do host, journal, SDK e votos. Todos os contadores têm boundary, instante, unidade e denominador. Exemplos de identidades de reconciliação por cohort fechado (ou pendentes explícitos):
- ofertas únicas observadas = aceitas + rejeitadas antes da admissão + pendentes de decisão de admissão; perda externa conhecida e não contabilizada é categoria explícita, não zero inventado. Se perda não quantificável, declarar UNKNOWN, não afirmar igualdade perfeita.
- aceitas = encaminhadas/comprometidas + expiradas + pendentes aceitas + falhas definitivas explicitamente classificadas, categorias mutuamente exclusivas conforme adaptador; incluir rejeições internas em classificação adequada e não contar subset outer_overflow duas vezes. Retries/duplicatas e conflito de mesmo ID são tentativas/recibos distintos quando pertinentes, não novas evidências ou eventos únicos.
- comandos humanos sintéticos recebidos = comprometidos novos + replays idempotentes + rejeitados/negados + pendentes/resultado incerto, categorias de receipt de entrada exclusivas; votos válidos e quorum derivam de subconjunto comprometido, revogações são novos eventos. Distinguir comando negado auditado do seu efeito lógico zero. O reconciliador compara ledger e projeção, sem inferir confirmação da ausência de log.
- por case/revision: referências resolvíveis e hashes/identidade coerentes, nenhuma elegibilidade sem evento causal comprometido, validade ou precondição; invalidar snapshot velho sem editar passado. No-op sink tem apenas intents/receipt synthetic; efeitos reais = zero, credential count = zero, unexpected external attempts = zero. Se após falha não há observabilidade suficiente para atestar zero, G0/G5 INCONCLUSIVE/BLOCKED, não PASS.

Testar corrupção, truncated prefix, âncora inválida e fronteiras antes/depois do commit usando arquivos exclusivamente de ensaio. O ledger de decisões é proposta separada, não pressupõe que o journal do SDK guarde autorização ou suporte múltiplos writers. Replay com mesmo relógio e inputs deve reproduzir estado lógico/contrato determinístico, excluir campos de medição e timestamps físicos da comparação apenas mediante regra pré-registrada; nunca remover diferenças semânticas. Identidade autenticada simulada não comprova autenticação real. Não tirar conclusão causal a partir de correlação ou efeito estimado.

## 10. Performance E2E — requisitos de medição, sem metas arbitrárias

| Dimensão | Sondas obrigatórias futuras | Unidade / método |
|---|---|---|
| Cognitiva | presente, histórico, recuperação, composição, checks, classificação, proposta, revalidação; tempo até fechamento de claim; resultados/qualidade | ns/ms monotônico mesmo processo, CPU/avaliação, p50/p95/p99 e n; separar formação de janela/confirmação temporal/compute, precisão por claim/caso, falso nominal, falso positivo/negativo, UNKNOWN e F2 indevido |
| Operacional | oferta/admissão/commit/conclusão, filas/backpressure, CPU/RSS/I/O, recursos do journal e ledger, consumo simulado, recuperação, conflitos e timeout | eventos/recibos/avaliações por s real, amostras CPU/RSS peak, bytes escritos/read e tamanho total incluindo side files, p50/p95/p99 ingestão→conclusão e receipt; separar business TPS, oferta do harness, throughput do SDK e tempo de operador simulado |
| Experimental | custo de cada caso/suíte/workflow, tempo do verificador, CPU/RSS, workers, seeds, replays, isolamento, cobertura e resultados | elapsed real e core-seconds quando disponíveis, percentis, número de execuções/variantes, matriz de falhas/cancelados, redundância de workflows; CI total não é latência de inferência |

PEF-001/002 devem congelar métricas e pontos de instrumentação; reportar clock, n, taxa observada e alvo, fixed seed e perfil, ambiente e versões, warmup/duração, limitações. Para fases estocásticas, separar amostras por seed/run e distribuição em vez de tirar média de percentis; percentil empírico nearest-rank com regra declarada, n e máximo, p99 pequeno n é descritivo, sem garantia. Não somar percentis de componentes. Relógio monotônico para intervalos locais; UTC/event time e qualidade de relógio para E2E distribuído; se não sincronizado, evitar diferença inválida e medir fronteiras locais. Lead time sem alarme convencional observado é censurado, não ganho inventado. Espera humana é duração sintética/real rotulada, nunca confundida com compute; nenhum incentivo a aprovação prematura. Medir overhead com mesmo fixture/configuração/recursos e controle sem nova instrumentação, múltiplas repetições e equivalência semântica. Se profiling não disponível, apontar lacuna e não afirmar custo/throughput.

Plano de carga: começar por teste determinístico de pequena escala e replay de funcionalidade (event_time acelerado explicitamente marcado), depois curto ensaio físico bounded (proposta 60 s, com warmup e fases definidas no freeze e taxa compatível com journal/lifecycle). Separar controle nominal, sobrecarga deliberada/rejeição, carga reduzida e recomposição de visibilidade. Se alvo de ritmo não atingido, registrar ritmo real e backlog; não declarar capacidade, nem eliminar perda para cumprir SLO. 5/15/60 min em tempo real apenas após contrato e prova de continuidade/capacidade/retention, sem reset que apaga incerteza. Alvos de taxa, limites de latência, duração/recursos e regressão são calibrados por baseline e aprovação, não derivados dos 10/30 min da CI nem de 120 TPS de autorização do laboratório. Nenhuma medição feita nesta entrega.

## 11. Estrutura de evidência para execução futura

Proposta de dossiê por run_id isolado, sem sobrescrever o anterior:
    manifest.json + freeze.sha256: commits, hashes, fixture/policy/oracle, parâmetros e ambiente
    isolation.json: prova de G0, capacidades/ausências, negatives e efeitos
    inputs.jsonl / expected.jsonl: dados congelados, acesso isolado do candidato
    observed.jsonl: envelopes originais, classificação/quality por claim e decisões
    receipts.jsonl / decision-events.jsonl: recebimento, rejeição/pendências, ledger e sequência
    invariants.json: status por case/variant, razões, expected/observed, referências de falhas
    metrics.jsonl / performance.json: contadores, população, duração/recursos e comparações
    summary.md: conclusões, FAIL/BLOCKED/NOT_RUN, limitações, próxima revisão
    evidence.sha256: manifest de bytes e prova de retenção/âncora conforme host de ensaio

Arquivos e nomes são projeto, não artefatos existentes. Resultados brutos sintéticos, sem segredos e dados reais, ids de alta cardinalidade em logs/traces protegidos, não labels métricos. Não persistir artefato sem versão, origem/cutoff e vínculo ao gate. Registrar harness, exit status e falhas de coleta; resultados incompletos e cancelados também existem no dossiê. Validação independente deve ser possível sobre hashes, receipts, inputs/expected e outputs sem chamar executor. Históricos de falha permanecem; assinar ou ancorar manifestos conforme política futura, sem presumir autenticidade dos hashes.

## 12. Revisão requerida e trilha de entrega

A PR documental materializa o plano e a matriz. Todos os 48 casos-pai e 99 variantes estão NOT_RUN neste protocolo de governança; a contagem não representa testes implementados ou aprovados. A revisão deve confirmar os perfis/limites sintéticos, regra de suficiência/impacto, política/quorum/validade e isolamento; não há implementação até decisão explícita de escopo. Próxima atividade DG-004.01: congelamento de oráculo, dataset/fixtures, política e prova de isolamento, em coordenação com PEF-001/002. Conferir e integrar baseline #38 antes de qualquer desenvolvimento dependente; não executar merges nesta entrega. A aprovação do documento não habilita F3, A2, A3, não remove o atuador legado e não comprova capacidade produtiva ou interação humana real.

**Status:** PROPOSED_NOT_EXECUTED; G0–G7 NOT_RUN. Nenhum código, workflow, política executável, dataset, oráculo expandido, teste de performance ou autorização real criado/executado.
