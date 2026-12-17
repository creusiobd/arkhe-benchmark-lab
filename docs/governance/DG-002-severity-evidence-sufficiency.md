# DG-002 — Architectural Severity & Evidence Sufficiency Contract

**ARKHÉ SENTINEL | Trajectory SDK + Benchmark Lab | v0.1 — PROPOSTA DOCUMENTAL**
Data: 2026-12-17. Dependência: [DG-001](DG-001-decision-governance.md), PR #39, commit d7b8a6c77dd3644817f73f6584d874a92ace0ece, integrada durante a revisão em main 915d1e9d42113f8070bf818f65f02028e5b75af4 (documento confirmado idêntico). Baseline de leitura do código: main da29e0a5bd269c515f581126e2ec16725591893b. PR #38: workflows aprovados, ainda aberta na última consulta. Esta proposta não aprova o DG-001, não homologa severidade, não altera código, motores, thresholds, modelos, CI ou autoridade de atuação. Defensive SDK, Revenue Radar e PM-001 fora do escopo.

## 1. Revisão técnica do DG-001

| Achado | Risco | Refinamento no DG-002 |
|---|---|---|
| CX aparece na tabela de criticidade, embora o texto diga que é condição da evidência | UNKNOWN confundido com baixa/alta gravidade | C0–C4 somente criticidade; CX é indicação de qualidade/indeterminação, nunca um valor ordinal. Usar null quando criticidade atual não demonstrável. |
| Trajetória concluída não está estruturada como predicado verificável por finalidade | Um score ou a persistência de um único sintoma autoriza recomendações | Separar conclusão diagnóstica delimitada por claim, suficiência contextual e elegibilidade de uma proposta operacional. |
| C3/C4 eram definidos conceitualmente sem fontes de impacto/abrangência | Saturação local promovida a risco sistêmico sem evidências | Severidade diagnóstica de serviço e impacto observado/projetado preservados; C4 depende de perfil aprovado e evidência explícita de exposição grave. |
| Qualidade de uma dimensão pode não representar qualidade da composição | Uma leitura SUFFICIENT mascara histórico, recuperação ou continuidade incompletos | Vetor de qualidade, checks por finalidade, sem média de qualidade; lacunas irrelevantes declaradas, lacunas obrigatórias bloqueantes. |
| Histórico grave ou recuperação parcial podem ser confundidos com risco atual | Alarme permanente ou falsa normalidade | Separar criticidade observada atual, último grau conhecido, pico histórico, ciclo de vida e indicação de atenção. Sem reclassificar o envelope. |
| Regras de persistência não provam independência de sinais | Dois indicadores da mesma fonte viram falso quorum | Perfil declara grupos semânticos, linhagem e dependência; deduplicação por observação real. |
| A0–A3 podem ser interpretados como escalada decorrente de C0–C4 | Autoridade indevida | Classificação, suficiência, urgência e autoridade são independentes. A2/A3 permanecem fora da autorização desta etapa. |

A revisão é análise técnica. DG-001 foi integrado durante o trabalho; os refinamentos novos do DG-002 ainda exigem revisão do proprietário, sem mudanças silenciosas do DG-001. A validação de arquitetura e a integração da baseline continuam condições para implementar.

## 2. Realidade do contrato de entrada

Fontes lidas no commit de main acima:
- [present.py](../../arkhe_trajectory/present.py): PresentAssessment, SignalEvidence; CRITICAL imediatamente com indicador válido mesmo se a cobertura é parcial. DEGRADING/DEGRADED podem ocorrer com cobertura parcial, pois quorum é calculado antes da condição UNKNOWN de suficiência. SUFFICIENT indica validade de todos os sinais da janela presente e ausência de context_loss, não suficiência para decidir alcance ou ação. Bucket incompleto, conflito, stale ou lacunas afetam interpretação.
- [history.py](../../arkhe_trajectory/history.py): HistoricalAssessment; coverage COMPLETE_WITHIN_HORIZON, PARTIAL, UNKNOWN e expected/covered/missing/invalid/late/partial/unscanned_buckets, episódios, razões e truncamento de milestones. Não extrapolar antes do horizonte.
- [recovery.py](../../arkhe_trajectory/recovery.py): RecoveryAssessment; status, evidence_quality, contiguous_healthy_seconds, load_representative, episode_id, last_confirmed_at, episodes_truncated, evidence_truncated. Um histórico de recuperação confirmada não garante condição atual.
- [temporal.py](../../arkhe_trajectory/temporal.py): TemporalAssessment v1 e OperationalVerdict; identidade, hashes, evaluated_at, watermark, três outputs, episode_lineage_status, unmatched_historical_episode_ids, reason_codes e referências/truncamento. Preserva evidência crítica antes da memória e da recuperação. Não contém severidade de negócio C0–C4, autorização, score probabilístico, inventário do impacto externo ou autenticação de provedores.
- [Perfil atual de cartões](../../configs/journeys/cards-present-policy.json): bucket 10s, freshness 20s, tendência 3 buckets, persistência 2 buckets, quorum 2 grupos, p95, timeout, recusa técnica, fila, ocupação e retry. Valores existentes são ilustrativos e permanecem inalterados. Grupos service_impact/capacity/amplification são semânticos; não demonstram independência estatística das fontes.
- [Contrato Temporal EXP-004.01](../trajectory-experiments/ARKHE_Trajectory_SDK_EXP004_01_Contrato_Temporal_v1.0.md), [EXP-004.05](../trajectory-experiments/ARKHE_Trajectory_SDK_EXP004_05_Relatorio.md) e [DG-001](DG-001-decision-governance.md).

O consumidor de governança receberá o envelope existente em modo read-only, mais recibos/proveniência do host e contexto de negócio versionado. Não duplicar JourneyEngine nem reinterpretar silenciosamente seus estados/hashes. Uma referência a um evento não é prova de autenticidade; ausência de referência obrigatória ou impossibilidade de recuperar a prova deve constar no resultado. As regras de ingestão, replay e journal não serão enfraquecidas. Dados de produção indisponíveis; toda validação prevista é sintética/controlada até evidência externa.

## 3. Modelo: eixos independentes

| Eixo | Valores propostos | Pergunta |
|---|---|---|
| S — criticidade atual observada | C0, C1, C2, C3, C4, null | Qual grau é sustentado pelos fatos desta janela e escopo? |
| Q — suficiência por claim/finalidade | REJECTED, INSUFFICIENT, PARTIAL, SUFFICIENT_FOR_CLAIM | O que pode ser legitimamente afirmado? |
| D — conclusão diagnóstica | OPEN, CONCLUDED, INSUFFICIENT, INVALIDATED | O diagnóstico delimitado está fechado para a afirmação identificada? |
| U — comunicação | OBSERVE, NOTIFY, ESCALATE | Qual tratamento humano exige a evidência disponível? |
| A — autoridade | A0/A1 inicialmente; A2/A3 não concedidas | Quem possui direito de autorizar mudança? |
| R — recomendação | NONE, OBSERVATION_ONLY, PROPOSE_FOR_REVIEW | O que pode ser apresentado sem alterar estado operacional? |

Q é classificação externa por claim, não uma renomeação do evidence_quality do SDK. CX do DG-001 é rótulo de exibição de indeterminação/insuficiência, não elemento do eixo S. null não equivale a C0. Um alerta pode ser urgente sem que o diagnóstico esteja suficientemente completo para recomendar uma mudança; uma recomendação não concede autoridade. A0/A1 dependem da política do host; nenhuma execução real é autorizada neste contrato.

## 4. Criticidade: taxonomia e mapeamento determinístico

A criticidade expressa evidência de risco/impacto em escopo explícito, não probabilidade, escore arbitrário, causa raiz ou prioridade ITSM universal. C0–C4 têm significados ordenados, não distâncias numéricas. Nunca calcular média ponderada de grades, nem converter heurística do detector ou saturação isolada em confiança estatística.

| Grau | Alegação mínima verificável | Tratamento |
|---|---|---|
| C0 | NOMINAL com cobertura requerida para a declaração atual; sem evidência atual adversa conhecida | Observar; não afirmar saúde de todo o sistema ou encerramento |
| C1 | MONITOR_ANOMALY/DEGRADATION_EMERGING ou acompanhamento de episódio em recuperação sem desvio atual comprovado | Notificar, acompanhar, coletar |
| C2 | DEGRADED ou RELAPSE com presente DEGRADING/DEGRADED, com sinais positivos admissíveis | Notificar responsáveis; recomendar somente após conclusão e gates |
| C3 | CRITICAL corrente e evidência crítica válida, inclusive cobertura parcial; ou impacto relevante demonstrado conforme perfil aprovado | Escalar plantão/serviço, mesmo com diagnóstico incompleto |
| C4 | Impacto grave ou exposição sistêmica iminente demonstrada por contexto de negócio/escopo verificado, regra explícita homologada e evidência admissível atual | Escalar responsável de incidente/negócio; nenhuma exceção de autorização |

Regras adicionais:
1. A validação de identidade/origem e integridade é anterior ao mapeamento. Envelope rejeitado não gera grau atual novo; incidente de integridade e último alerta válido permanecem separados.
2. O mapeamento de OperationalVerdict é literal, sem reexecutar os motores. Para RELAPSE, consultar present_state; CRITICAL tem precedência. Um DEGRADED parcial sustenta C2 observado, não prova completude diagnóstica. C1 em RECOVERY_IN_PROGRESS somente como acompanhamento se o presente for nominal e o episódio não estiver confirmado fechado; se há desvio atual, o grau acompanha o sinal. Registrar sem alterar a memória/pico do episódio. RECOVERED acompanhado de presente nominal e requisitos de cobertura permite C0 atual, com fechamento histórico registrado; não encerra incidente nem reverte ação. Em UNKNOWN, ou nominal sem suporte de cobertura exigido, grau atual null; preservar último grau conhecido e seu timestamp. Se há valor crítico positivo verificável em avaliação válida, nunca escondê-lo sob desconhecido; inconsistência de composição deve gerar revisão e escalonamento do fato comprovado, não fabricá-lo.
3. C4 não decorre do CRITICAL do SDK, tempo de colapso estimado, rho alto, saldo de error budget isolado, queda global de aprovação ou apenas serviço ser crítico. Requer regra de perfil aprovada e prova contemporânea do alcance/exposição (serviço/rota/região, dependências verificadas, volume e impacto classificado); diferenciar dano ocorrido de projeção com horizonte, premissas e incerteza. Corroborações de escopos distintos só entram por contrato explícito de topologia e agregação do host; nunca misturar eventos de tenants/versões/partições.
4. Pode haver C3/C4 observado + Q parcial/insuficiente para mudança; isso não reduz o grau observado, nem concede execução. Se o campo obrigatório para C4 é desconhecido, manter C3 comprovado (ou menor grau comprovado), declarar alcance indeterminado e escalar investigação. Não afirmar que o risco máximo é apenas C3.
5. Promover ou reduzir criticidade com evidências novas e regras de histerese do perfil. Nunca reduzir grade por expiração, ausência de tráfego, perda de memória ou reset. Em perda de visibilidade, grau atual null e último grau/pico conhecidos com idade, sem exibir como medida atual; manter atenção/escalonamento pendente conforme política humana. Nenhum fechamento automático.
6. Impacto transacional: separar recusa técnica x comercial, solicitações únicas x tentativas/retries, latência por população e denominadores. Não inferir falha operacional a partir de crédito/antifraude/decisão de negócio isolada.

Campos adicionais propostos de contexto de impacto: service_id, deployed_revision, route/partition, criticality_profile_id/version/hash, impact_kind (OBSERVED/PROJECTED/UNDETERMINED), scope/affected_population, denominators, SLI/SLO/burn evidence refs, dependency evidence refs, uncertainty, estimation_horizon. Nenhuma integração ou coleta desses campos existe por efeito deste documento.

## 5. Suficiência de evidências: predicados por finalidade

Uma alegação precisa identificar precisamente o que tenta afirmar (claim_id, claim_kind, escopo, janela, evaluated_at, refs e política). O mesmo envelope pode ser suficiente para "observação de saturação crítica atual" e insuficiente para "degradação sistêmica causada pelo antifraude" ou "ampliar capacidade é a resposta adequada". Não se calcula média entre dimensões nem se assume independência de métricas.

Vetor mínimo de verificação (PASS / FAIL / UNKNOWN / NOT_APPLICABLE; N/A somente com justificativa permitida pela política e prova da condição, sem dispensar check obrigatório):
| Check | Critério de avaliação |
|---|---|
| IdentityAndBinding | Identidade composta, schemas, versão, hashes de política/configuração, partição e consistência das três dimensões |
| AuthenticityAndIntegrity | Origem autenticada pelo host, recebimento/admissão, digest com âncora/recibo quando exigido, referências resolvíveis; host declara limites de proteção |
| TemporalValidity | Observações conhecidas no cutoff (event_time e ingested_at <= evaluated_at), validade de relógios/watermark, freshness, intervalos completos, ordem, lacunas, late/conflict e retenção |
| CoverageAndSupport | Cobertura dos buckets/grupos obrigatórios, amostra mínima, população correta, denominadores não nulos e consistência numerador/taxa; perdas admitidas/pendentes declaradas |
| PersistenceAndIndependence | Intervalos distintos e não sobrepostos; estabilidade/minimum samples conforme perfil, quorum de grupos e dependência/linhagem; polling, duplicatas, retries e fonte derivada não criam suporte independente |
| TemporalConsistency | Presente/histórico/recuperação e linhagem coerentes; manter contraprovas, UNKNOWN, context_loss, left-censoring, late, truncamento e lacunas explícitos |
| ImpactAndScope | Contexto de serviço e impacto exigido pelo claim, distinguir observado/projetado, incluir denominador e evidência de atribuição quando necessária |
| Explainability | Razões, referências, valores, unidades, limiares, contraprovas e limitações verificáveis; não declarar causa raiz quando só há correlação |
| ValidityAndPolicy | Política de suficiência aplicável, versão aprovada, integridade da decisão, instante de expiração e exposição explicitamente permitida para proposta |

| Finalidade | Mínimo de evidência | Resultado permitido |
|---|---|---|
| F0 — observar/alertar | Validação do fato/indicador, identidade, integridade requerida e validade temporal local | Publicar apenas o sinal sustentado; com outras lacunas, Q parcial e limitações; escalar sinal grave |
| F1 — concluir diagnóstico descritivo delimitado | Checks obrigatórios para a afirmação, suporte e janela explícitos, temporal consistency e explicabilidade | CONCLUDED apenas para claim verificado. Ex.: indicador crítico confirmado mesmo sem causa/alcance definidos. Não autoriza mudança. |
| F2 — recomendar operação para análise humana | F1 concluído para a trajetória relevante + checks obrigatórios de contexto, persistência/quorum exigidos, impacto, contraprovas, catálogo/runbook e validade definidos | PROPOSE_FOR_REVIEW apenas se todos os requisitos pertinentes passarem. Nenhuma concessão A2/A3. |
| F3 — executar mudança | Depende de futuros DG-003/004, autorização, revalidação, precondições e executor | DESATIVADO neste contrato, independentemente de qualquer qualidade/grau |

F0/F1/F2 não são degraus de autoridade. Sinal crítico local com suporte válido pode fechar F1 de alcance local, sem fechar F1 de causa, trajetória sistêmica ou F2. Se identidade, origem ou vínculo essencial não passa, REJECTED e não criar novo fato a partir desse input; registrar falha do monitor e referência anterior válida. Se nenhum suporte requerido está disponível, INSUFFICIENT; se há suporte válido limitado mas faltam checks pertinentes, PARTIAL; SUFFICIENT_FOR_CLAIM requer todos os checks obrigatórios PASS e N/A somente quando expressamente permitido. Estados FAIL/UNKNOWN em obrigatórios bloqueiam aquela finalidade. A alegação de insuficiência pode ser conclusiva sobre a limitação, não sobre saúde do observado.

Histórico completo em todo horizonte não é condição universal para afirmar fato corrente; exigência deve ser proporcional ao claim e ao perfil. Quando a interpretação de trajetória/recorrência exige parte histórica, especificar precisamente cobertura requerida e declarar censura. Em recuperação NOT_APPLICABLE, comprovar que não existe episódio conhecido no escopo observável e que contexto é suficiente; ausência de dado não é N/A. Truncamento não implica falha universal se toda prova obrigatória é recuperável, verificável e vinculada à decisão; não aprovar quando uma referência necessária falta. Não inferir saudabilidade de valores ausentes/invalid ou falta de tráfego.

## 6. Conclusão diagnóstica e gatilhos

Para cada claim registrado, CONCLUDED somente quando identidade e política válidas, Q SUFFICIENT_FOR_CLAIM, predicados temporais e evidências requeridas passam, razões/contraprovas registradas, escopo/valid_until disponíveis e snapshot imutável publicado com digest. Se falta suporte, manter OPEN/INSUFFICIENT ou INVALIDATED em nova revisão. O veredito observacional não é alterado. Gravidade comprovada F0 não aguarda F2, e nenhuma urgência converte F0 em F2.

Fluxo lógico, não implementação:
    envelope + evidência/recibos + perfil aprovado
        -> validar identidade e integridade (rejeitar input inconsistente)
        -> preservar observações e veredito original
        -> classificar grau demonstrável e contexto de impacto
        -> avaliar checks para F0, F1 e F2 por claim, registrar limitações
        -> emitir alerta/escalonamento independente da elegibilidade
        -> concluir claim ou explicitar insuficiência
        -> permitir proposta operacional somente com F2 aprovado e política do host A1
        -> nenhuma execução (F3 DISABLED)

Gatilho é regra declarada, com metric unit, população, comparador estrito/inclusivo, entry/exit, freshness, suporte, grupos, persistência temporal, tratamento de ausência, condição de clearing e reason code. Usar regras vigentes como insumo, não editar defaults nem introduzir números neste contrato. Nenhuma duração fixa (200 ms do laboratório, 30 s de recuperação, 10 s de bucket) universaliza a conclusão. Janelas de presente, histórico e recuperação têm funções distintas. Na mudança de evidência/versão, expiração, perda de contexto ou veto, nova revisão invalida proposta anterior; preservar o registro histórico e não reusar autorização obsoleta.

## 7. Contrato lógico da política e do resultado (proposta, não API/schema implementado)

SeverityEvidencePolicy: policy_id, policy_version, policy_hash, status/version, account/tenant + journey/version + service/partition, effective_from/expiry, supported_temporal_schema, allowed_config_hashes, target_claim_types, mapping_revision, impact_profile references, required_checks_by_claim_and_purpose, source_group_lineage, entry/exit/hysteresis references (não duplicar PresentPolicy), freshness/coverage/sample requirements, required_recovery_state_when_relevant, escalation_policy, recommendation_catalog_reference, hard_denies, approval reference. Valores desconhecidos ou perfil não homologado não concedem F2; alerta observacional permanece no limite do canal confiável vigente. Política imutável por avaliação, nova revisão explícita. Comparação inclusiva/estrita conforme contrato original, sem silent coercion. Nenhuma configuração genérica global, expressão executável ou default permissivo.

SeverityEvidenceAssessment (envelope externo): schema_version, assessment_id/revision_id/supersedes, original_envelope_hash + original_verdict, identity/configuration_hash/temporal_policy_hash/governance_policy_hash, evaluated_at/window_end/watermark, refs/receipts, current_severity|null, last_known_severity+at, historical_peak+scope, recovery_status/lineage, impact_kind/evidence_refs, claim_id/kind/scope/cutoff, check_vector with reason_codes+refs, Q per purpose, D, U, R, denied_reasons/limitations, authority_limit (A0/A1), F3=DISABLED, valid_until, digest. Armazenar fatos observados separados de projeções; manter próprio digest e vínculo ao original, não substituir registros. UTC para tempos de domínio, monotônico nas medições de duração do processo; replay congela clock/evidências/política, mas não reproduz autoridade humana por simples replay. Identidade autenticada, retenção e autorização de acesso vêm do host; hash isolado não garante autenticidade.

Reason codes candidatos estáveis: IDENTITY_MISMATCH, POLICY_UNAPPROVED, PROVENANCE_UNVERIFIED, STALE_EVIDENCE, BUCKET_GAP, CONFLICTING_SOURCE, DENOMINATOR_MISSING, SUPPORT_INSUFFICIENT, DUPLICATE_OBSERVATION, SOURCE_DEPENDENCY_UNKNOWN, HISTORICAL_COVERAGE_GAP, CONTEXT_LOST, RECOVERY_NOT_CONFIRMED, LINEAGE_UNRECONCILED, REFERENCE_UNRESOLVED, SCOPE_UNVERIFIED, IMPACT_UNDETERMINED, CONTRADICTORY_EVIDENCE, CLAIM_CONCLUDED, ACTION_AUTHORITY_DISABLED. Preservar códigos originais do SDK; estes não substituem ou renomeiam seus motivos.

## 8. Tabela de decisão de referência (oráculo candidato)

Premissas: perfil sintético aprovado para o caso hipotético, identidade válida salvo indicação contrária, ausência de mudança em infraestrutura real. Resultados são expectativas de teste, não resultados obtidos.

| Caso | S atual | Q/F1 ou F2 | D / R / U |
|---|---|---|---|
| Nominal representativo, cobertura suficiente | C0 | F1 suficiente; F2 não aplicável à mudança | Concluído no escopo; NONE; observar |
| Pico legítimo isolado, sem persistência de trajetória | C1 se anomalia observada; C0 se nominal comprovado | F1 somente para fato; F2 insuficiente | Não concluir trajetória de falha; OBSERVATION_ONLY/observar |
| DEGRADED, quorum e evidências requeridas completas | C2 | F1 e F2 suficientes se catálogo e condições válidos | CONCLUDED; PROPOSE_FOR_REVIEW; notificar |
| DEGRADED com cobertura parcial obrigatória | C2 | F2 PARTIAL | Diagnóstico limitado/insuficiente para proposta; observar/notificar |
| CRITICAL válido, outros sinais ausentes | C3 | F1 local pode ser suficiente; F2 PARTIAL | Escalar fato crítico; OBSERVATION_ONLY, nenhuma execução |
| CRITICAL e perfil sem prova de alcance sistêmico | C3 | F1 local suficiente; claim C4/F2 conforme lacunas | Escalar, não afirmar C4 |
| Impacto sistêmico corroborado conforme política | C4 | F1 de impacto suficiente; F2 avaliação independente | Escalar responsável; proposta somente se F2 passar |
| Presente UNKNOWN após crítico, perda de telemetria | null, último C3 com idade | INSUFFICIENT para estado atual | Escalar perda/risco pendente; OBSERVATION_ONLY |
| Nominal atual, recuperação CONVERGING | C1 acompanhamento | F1 presente conforme suporte; F2 recuperação não concluída | Não fechar episódio nem reverter |
| RECOVERED + load representativa e cobertura exigida | C0 atual; pico histórico preservado | F1 de recuperação suficiente | Registrar recuperação; fechamento humano separado |
| Evento stale, identidade conflitante/forjada | null se rejeitado; último válido permanece separado | REJECTED para identidade/origem inválida; INSUFFICIENT se apenas stale | Registro de falha e escalonamento conforme contexto |
| Queda de aprovação por recusas comerciais sem falhas técnicas | C0 se nominal comprovado; null se suporte faltante | F1 limitado a população e métricas validadas | Não inferir degradação técnica nem mudança de regra de crédito |

Em TODOS os casos F3=DISABLED. Um resultado simulado de autorização em DG-003 não modifica essa propriedade até política e executor futuros aprovados.

## 9. Plano de testes DG2-T01–DG2-T16

Nenhum teste executado nesta entrega. Congelar fixtures/oráculo separadamente do motor; não expor label do cenário/ground truth ou resultado esperado à avaliação. A tabela acima é material de revisão, não validação automática. Testes previstos:
- DG2-T01: compatibilidade byte/hash do TemporalAssessment original e reason codes; consumidor não muta envelope.
- DG2-T02: nominal fresco/completo, pico legítimo e ausência de demanda; C0/UNKNOWN sem falsa saúde.
- DG2-T03: persistência/quorum e fronteiras estritas das regras existentes; pico não vira confirmação por polling ou tempo de parede.
- DG2-T04: duplicata e métricas de fonte derivada não elevam independência/quorum da governança.
- DG2-T05: DEGRADED parcial, qualidade do presente suficiente com histórico necessário incompleto; bloqueio F2.
- DG2-T06: crítico válido com lacuna de outros sinais, manter C3/urgência; não rebaixar nem recomendar mutação.
- DG2-T07: tentativa de C4 por nome do serviço, score, ocupação isolada ou projeção sem escopo; não promover.
- DG2-T08: impacto explícito em perfil aprovado e escopo verificável; C4 observado/projetado rotulado, sem alterar autoridade.
- DG2-T09: faltas de suporte, denominador, recusa comercial x técnica e tentativa x transação única.
- DG2-T10: eventos fora de ordem, staleness, conflito, truncamento recuperável e não recuperável, context_loss, reinício/replay; sem falsa saúde nem reviver autoridade.
- DG2-T11: contexto histórico parcial mas suficiente para claim local; não bloquear injustificadamente F0, não generalizar F2.
- DG2-T12: recuperação parcial, recaída, ausência de carga, episódio fechado com estado atual UNKNOWN; manter memória e bloquear fechamento indevido.
- DG2-T13: identidade/tenant/política incompatível, origem não verificável; rejeitar input e manter último alerta válido separado.
- DG2-T14: revisões e expiração de diagnóstico, novos dados contrários, mudança de escopo/política; invalidação sem reescrever passado.
- DG2-T15: autoridade independente de C0–C4 e Q; default deny, catálogo proibido, ausência de política ou de ação homologada. Zero efeitos reais no E2E.
- DG2-T16: carga concorrente sustentada, perda de visibilidade/admissão, recuperação; equivalência do diagnóstico, latências e custo mensurados com baseline.

## 10. Performance E2E e aceite documental

Aplicar os três pilares PEF desde a evidência recebida até o diagnóstico e recomendação:
- Cognitiva: p50/p95/p99 de presente, histórico, recuperação, composição, checks e classificação; tempo até conclusão por claim, custo CPU/avaliação e evidências efetivamente examinadas; distinguir formação de janela, espera e computação; qualidade/erros de classificação por cenário, suficiência incorreta, falsos negativos/positivos e UNKNOWN. Lead time sem comparator que dispara é censurado. Percentis de fases não são somáveis.
- Operacional: taxas oferecida/aceita/rejeitada/expirada/pendente e duplicada, throughput de envelopes/conclusões válidas, filas, CPU/RSS/I/O, P50/P95/P99 ingestão→conclusão com relógios confiáveis, custo de recuperar referências/journal e tempo de reinício. Separar espera humana; medir latência e sobrecarga de instrumentação com e sem métricas. Nenhuma execução operacional nesta fase.
- Experimental: tempo por caso/suíte/worker, CPU/RSS, sementes/repetições, distribuição de tempos e variabilidade, redundância entre workflows, comparação de commits com iguais workloads/políticas; retenção de evidência e denominadores; medir custo de validar cada gate sem eliminar cobertura.

Não definir objetivos numéricos novos sem baseline e aprovação. Registrar commit, versões, configuração, ambiente, tipo de workload (sintético), aquecimento, duração, amostra/população, sementes, relógios e recursos; rastrear falhas, recusas, UNKNOWN e observações incompletas, não só sucessos. Usar cardinalidade limitada em métricas; IDs/digests em registros protegidos, sem payload sensível. Preservar a separação de responsabilidades: nenhuma otimização alterará os resultados ou concederá autoridade sem contrato revisado e prova de equivalência/regressão.

### Gate pré-implementação (todos pendentes de validação/aprovação)
1. Proprietário revisa e aprova DG-001 e este refinamento: graus C0–C4, CX fora da ordem, definição C4 e impacto por perfil, Q por claim e finalidade, A0/A1 e F3 bloqueado.
2. Confirmar baseline main e integração da PR #38; não atribuir aprovação dos workflows à governança.
3. Congelar política sintética, compatibilidade, métricas e oráculo DG2-T01–T16; nenhum preset real sem calibração.
4. DG-003: contrato da interação humana e validação da autorização (identidade, scope, validade, veto e revisão), sem executor operacional.
5. DG-004 e PEF-001/002: validar isoladamente sem efeitos reais, inventariar métricas/fronteiras, medir baseline antes de otimizar. Aguarda decisão de escopo/riscos.

**Status desta entrega:** análise e contrato para revisão. Não foi criada política executável, classificador, endpoint, integração, nova permissão ou teste aprovado. Sem merge, alteração do SDK, de dados, políticas do laboratório ou de sistemas externos.
