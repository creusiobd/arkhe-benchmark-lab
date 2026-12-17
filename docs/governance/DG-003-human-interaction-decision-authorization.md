# DG-003 — Human Interaction & Decision Authorization Contract

**ARKHÉ SENTINEL | Trajectory SDK + Benchmark Lab | v0.1 — PROPOSTA DOCUMENTAL**
Data: 2026-12-17. Baseline main 3d2a3522112aa07db80b49969d1e3744fbc2c376. Dependências: [DG-001](DG-001-decision-governance.md), PR #39 integrada; [DG-002](DG-002-severity-evidence-sufficiency.md), PR #40 integrada e quatro workflows aprovados. PR #38 permanecia aberta/sem merge na consulta desta etapa. Não é uma implementação, homologação de política ou concessão de autoridade. Defensive SDK, Revenue Radar e PM-001 fora de escopo.

## 1. Propósito e limites

Uma trajetória diagnosticada é evidência para deliberar, não uma ordem de execução. DG-003 define a interação humana e os controles que um host deverá respeitar para apresentar, contestar, aprovar, recusar, vetar e invalidar uma proposta específica. Na fase inicial, A0/A1 são os únicos modos-alvo (observar/alertar, recomendar sem efeito operacional). A2/A3 não concedidas; F3=DISABLED conforme DG-002. Aprovação registrada ou ensaiada neste ciclo NÃO pode resultar em ação real, credencial utilizável, mudança de configuração ou liberação automática.

O DG-001 estabelece a separação de poderes e o DG-002 separa S (criticidade), Q (suficiência por claim), D (conclusão), U (comunicação), A (autoridade), R (recomendação). Este documento adiciona o ciclo da decisão humana, sem mudar esses eixos, veredito ou regras temporais. Um C3/C4 pode ser escalado sem F2 suficiente; um C4 não amplia A. Um operador não pode declarar evidência insuficiente como suficiente por mera concordância. A conclusão diagnóstica é delimitada por claim/janela, não pela ocorrência da falha.

Realidade da baseline: [app.py](../../app.py) possui /admin/mitigation/toggle e atuador de laboratório; [governance-deck.component.ts](../../dashboard-angular/src/app/features/governance-deck/governance-deck.component.ts) exibe indicadores da mitigação experimental. O toggle é controle de ensaio, não aprovação específica, segregada, vinculada à evidência. A segurança do fluxo futuro não pode depender desse endpoint. Nenhuma mudança feita nesses componentes nesta PR. Antes de DG-004, isolar execução real e assegurar que o harness não acione esse atuador (inclusão de negativa por padrão no protótipo só mediante autorização e testes). Proibido extrapolar o resultado da CI para a governança aqui proposta.

## 2. Fronteiras arquiteturais (DDD / responsabilidade única)

| Contexto | Responsabilidade | Entrada → saída | Não deve |
|---|---|---|---|
| Trajectory SDK (existente) | Observar/interpretar três dimensões e compor envelope | evidências → TemporalAssessment | definir papéis, pedir/autorizar/executar ações |
| Governance Evaluation (DG-002, proposto) | Classificar S/Q/D/U/A/R e finalidade | envelope+perfil → SeverityEvidenceAssessment | modificar o envelope, autenticar operador ou executar |
| Decision Workspace (proposto) | Construir proposta revisável e apresentar dados, alternativas e lacunas | avaliação F2 + catálogo → RecommendationRevision / DecisionView | emitir autorização ou transformar texto/score em comando |
| Human Decision Authority (host) | Identificar pessoa, avaliar papel/escopo e registrar decisão | pedido + identidade autenticada → HumanDecisionEvent | reclassificar diagnóstico, delegar autoridade a si próprio |
| Authorization Service (host, futuro) | Verificar quorum, validade, veto, versão/política, emitir registro de elegibilidade | eventos + proposta → AuthorizationRecord | executar mudança; emitir credencial real nesta fase |
| Execution Boundary (futuro, ausente nesta etapa) | Revalidar e aplicar somente ato tipado e autorizado | autorização específica → receipt / outcome | aceitar aprovação genérica ou bypass de política |
| Verification (host + SDK) | Observar impacto/recuperação, registrar resultado e reconciliar | receipt + novas evidências → resultado | fechar incidente pelo simples sucesso de uma chamada |

Fronteiras lógicas, não prescrição de microsserviços, UI, framework, banco ou serviço separado. O SDK não importa o host de governança, executor ou credenciais. A comunicação é por contratos versionados, identidade composta, referências e digests. O host é responsável por autenticação, autorização, retenção e auditabilidade; journal experimental não prova identidade, não é vault de credenciais, não é transação distribuída.

## 3. O que o humano deve decidir

Três atos conceitualmente distintos:
- ACKNOWLEDGE: confirmar ciência/recebimento. Não equivale a concordância com diagnóstico ou autorização.
- REVIEW_DECISION: aprovar/rejeitar/contestar uma revisão de recomendação. Aprova exatamente a proposta exibida; aprovação em DG-003 é registro de deliberação em ensaio, não permissão operacional.
- AUTHORIZATION_ELIGIBILITY: derivação do conjunto de aprovações mais precondições e política. Pode registrar que critérios formais de simulação foram cumpridos, sem token, sem F3 e sem chamada ao destino. Autorização real só em etapa separada após aprovação específica de arquitetura/executor.

Uma ação de contexto/metadata da própria ferramenta (ack, revisão, comentário) não significa mudança de infraestrutura observada. Nenhuma opção "aprovar tudo", toggle global de autonomia, autoaprovação por timeout, voto por score, aceite por silêncio, seleção padrão favorável ou bulk approve nesta proposta. Canais de escalonamento devem continuar disponíveis quando F2 bloqueia proposta.

## 4. Papéis, escopo e segregação (matriz candidata)

Roles representam atribuições do host por tenant/serviço/ambiente; nenhuma role global implícita, nem permissões do SDK. O proprietário deve revisar pessoas, delegação, turnos, evidências de identidade e regras de conflitos antes da implantação. Uma mesma pessoa com múltiplas roles continua uma identidade, não votos independentes. Identificar contas humanas pelo sujeito autenticado estável, não e-mail exibido, nome ou campo enviado pelo cliente. Serviço técnico não vota como humano.

| Papel | Capacidades propostas | Limites |
|---|---|---|
| Observador autorizado | Ver evidências do escopo, reconhecer, reportar informação faltante | sem aprovar/vetar fora de escopo ou editar fatos |
| SRE/plantonista | Revisar, pedir evidência, contestar, recusar recomendação como revisor designado, escalonar, propor alternativa catalogada | sem autoaprovação de proposta que formulou; não decide regra de negócio |
| Responsável pelo serviço | Aprovar/recusar/revogar sua aprovação, vetar dentro do escopo e política | valida alvo, impacto, runbook e precondições; não amplia política |
| Incident Commander / responsável de incidente | Coordenar comunicação, escalonamento, vetar e, quando designado, segunda aprovação de ampla abrangência | urgência não permite bypass, não substitui responsabilidade de negócio |
| Responsável de negócio/Risco | Avaliar impacto transacional e vetar mudança material; contesta/escalona quando pertinente | não pode tornar ação proibida elegível; não autoriza bypass antifraude neste escopo |
| Auditor independente | Consultar registros protegidos, verificar cadeia/revisões, reportar discordância | read-only; não edita ledger nem vota por auditoria |
| Administrador de política | Gerenciar catálogo, escopos, regras e versões mediante processo separado | não aprova o próprio desvio de política; não altera recomendação em trânsito para tornar elegível |
| Serviço de governança | Validar predicados, registrar recibos, publicar estado/notify | não se identifica como humano, não executa F3 |

Proposta inicial de quorum (para simulação): ação limitada do catálogo em C2/C3 com impacto local e precondições demonstráveis requer responsável de serviço designado, distinto do autor humano da proposta; ampla abrangência/C4 requer 2 pessoas distintas em funções designadas (serviço e incidente), ambas com escopo autorizado. Se materialmente transacional, exige avaliação e decisão do responsável de negócio/Risco independente das demais quando o catálogo futuro permitir; qualquer hard deny prevalece. Não tornar papel obrigatório dispensável por contingência ou indisponibilidade. Quorum, funções, designações e prazo são dados versionados de política, não consequência automática do grau de criticidade. Sem política válida o estado é bloqueado. Delegação, se futuramente permitida, é explícita, temporária, restrita e revogável, com rastreabilidade; não se presume por substituição de plantão. Ninguém pode autoatribuir role, votar duas vezes no mesmo quorum ou exercer aprovação e mudança de política para contornar bloqueio.

## 5. Decision Workspace — contrato de experiência humana

Uma ficha de decisão deve dar condições de deliberar de modo informado, sem sobrecarga ou indução. UI/API/CLI futuros são equivalentes em semântica e direitos; o backend do host é fonte da verdade. Uma interface não é mecanismo de autorização por si só.

Campos mínimos em três níveis de profundidade, com texto acessível e estados/cores redundantes:
1. **Resumo:** ID/revisão, serviço/tenant/ambiente e alvo exato, S atual + último S conhecido com idade, D/Q e finalidade, situação F2/F3, hora de avaliação, validade, origem e responsável; indicação clara de dado desatualizado, incompleto, impacto observado versus projetado e motivo do escalonamento.
2. **Análise:** três dimensões com valores/unidades/intervalos e grupos, referências e razões, checks aprovados/falhos/desconhecidos, contraprovas, lacunas, histórico e recuperação, vínculo ao envelope original, perfil/limiares vigentes; não apresentar confiança heurística como probabilidade, não transformar previsão de colapso em impacto ocorrido. Se referências obrigatórias não podem ser verificadas, impedir submissão de aprovação e oferecer investigação.
3. **Proposta:** tipo de ação catalogada, target/escopo, antes/depois e limites quantitativos conforme política, precondições, risco/residual, efeito esperado como estimativa, dependências, alternativas incluindo não agir, plano de verificação, possibilidade/limite de rollback, validade, responsáveis e quorum; indicar "Somente simulação — nenhuma execução" no DG-003.

Ações da interface (sem efeito no sistema observado): reconhecer, pedir evidência, contestar com reason/ref, rejeitar com motivo, aprovar revisão específica (confirmação explícita de digest/escopo), vetar (papel designado), retirar própria aprovação, escalonar, consultar histórico. Não usar contador regressivo, cor ou urgência para empurrar aceite; decisão não padrão. O servidor valida novamente a revisão exibida, identidade, escopo, papel e validade; se mudou durante a leitura, atualizar visualização e exigir nova revisão. O digest da versão revisada está vinculado ao recibo de resposta da tela/API (não prova que a pessoa leu tudo); mostrar alteração material e diferenças da versão anterior antes de nova decisão. Design responsivo, acessibilidade, texto e teclado; sem exposição de PAN/CVV/segredos, dados de outros tenants ou tokens. Não enviar conteúdo de evidência sensível em notificações. Tempo de leitura e resposta não vira latência de inferência.

Exemplo somente ilustrativo: "C3 — saturação crítica no serviço X; cobertura parcial; F1 local concluído, F2 insuficiente. Último dado às 10:00:00 UTC. Opções: reconhecer, solicitar cobertura de fila/impacto, escalonar. Aprovar proposta operacional indisponível." Com F2 suficiente e ação elegível, exibir revisão e opções humanas; ainda F3 DISABLED. Sem confirmação do contexto e catálogo não sugerir mudança específica.

## 6. Máquina de estados da deliberação (independente do diagnóstico)

Aggregate candidato DecisionCase com identidade de tenant/serviço/jornada/versão, case_id, recommendation_id, revision, version para compare-and-set; uma recomendação/tipo/target por revisão. Eventos imutáveis determinam projeção; estado de conhecimento, deliberação e autorização de simulação são independentes. Uma alteração material cria nova revisão, nunca edita a anterior.

| Estado | Significado | Transições permitidas |
|---|---|---|
| NOT_ELIGIBLE | F2 não passou, política ou catálogo ausente/negado | novo diagnóstico → nova revisão; comunicação segue independente |
| READY_FOR_REVIEW | F2 passou, proposta vinculada/validável e apresentada | SUBMIT → AWAITING_DECISION; invalidação/expiração |
| AWAITING_DECISION | pedido íntegro e revisão válida | ACK não muda estado; voto parcial → PENDING_QUORUM; voto suficiente → REVIEW_APPROVED; contestação → CONTESTED; recusa/veto/expiração/invalidação |
| PENDING_QUORUM | aprovações válidas, mas insuficientes | voto adicional revalidado → REVIEW_APPROVED; retirada → AWAITING/PENDING; contestação/recusa/veto/expiração/invalidação |
| CONTESTED | discordância relevante ou evidência necessária em investigação | não aprovar nem emitir registro elegível; evidência/revisão nova → novo pedido, não reusar votos; encerrar por recusa/veto/expiração |
| REVIEW_APPROVED | quorum humano satisfez revisão exata | revalidar → SIMULATION_ELIGIBLE se todos os controles passam; se não, INVALIDATED/EXPIRED/VETOED/REVIEW_REVOKED; retirada ou contestação revoga aprovação/reabre somente com nova revisão |
| SIMULATION_ELIGIBLE | registro não operativo de elegibilidade formal após revalidação | consumo apenas em simulador isolado futuro; sem execução real; revalidação, expiração, veto, retirada ou mudança material invalida |
| DENIED / VETOED / EXPIRED / INVALIDATED / REVIEW_REVOKED | decisão encerrada para a revisão, com reason e histórico | terminal para revisão; somente nova revisão explicitamente criada sob política válida; veto com escopo mais amplo bloqueia inclusive novas revisões enquanto vigente |

ACK e ESCALATE são eventos ortogonais de comunicação; não alteram votos, D/Q/S ou autoridade por si. Rejeição por revisor com direito de decisão encerra a revisão; contestação por revisor autorizado suspende e exige nova deliberação; observação por pessoa sem direito de voto é registrada e analisada, sem adquirir poder de aprovação. Veto por papel designado ou kill switch prevalece sobre aprovação/quorum; veto pendente não é levantado por uma nova recomendação automática, reset ou timeout. Remoção de veto de escopo requer evento explícito, pessoa competente e processo separado; revisão já vetada não revive. Não existe EXECUTING/EXECUTED no ciclo DG-003. Essas fases pertencem ao executor futuro, sem implementação neste contrato.

## 7. Predicados de aprovação, validade e revalidação

Default deny. Para aceitar APPROVE de revisão em DG-003, todos:
- identidade humana autenticada pelo host, contexto de tenant/serviço/ambiente, role designada, escopo e sessão válidos; reautenticação quando exigida por política; nunca aceitar identidade/role dada apenas pelo payload;
- revisão/case na fase de votação, digest canônico exato e version esperado, proposta F2 suficiente com claim CONCLUDED, política/configuração e catálogo homologados apenas para simulação;
- ação tipada, parâmetros/target previstos, não proibida, precondições verificáveis, evidência acessível e sem alteração material incompatível com decisão;
- instante corrente confiável dentro de validade, nenhum veto/kill switch vigente, nenhuma contestação ou falha de auditoria bloqueante; segregação e regra de voto único;
- registrar evento/receipt durável e derivar quorum de aprovações correntes; nenhum estado de sucesso antes de commit confirmado.

Validade de elegibilidade é o mínimo de valid_until do diagnóstico, da proposta, da política, de cada voto exigido, da designação e de precondições temporais do host. Usar intervalos UTC coerentes [issued_at, expires_at); instante exatamente igual ao expires_at já é expirado. TTL não inventado nesta especificação; proprietário calibra por tipo/risco e evidência. Não estender validade por ACK, consulta, retry, reentrega ou segundo voto. Relógio regressivo, incerteza além de política ou ausência de relógio confiável bloqueiam nova elegibilidade. Use monotônico apenas para duração local, não data de validade distribuída.

Revalidar em: emissão de elegibilidade simulada, tentativa de consumo no harness, nova evidência material, perda de visibilidade/linhagem, mudança de policy/profile/catalog/version/escopo/target/parâmetro, revogação/veto/role removida, origem/validade comprometida. Toda alteração material invalida revisão anterior e exige referências e aprovações novas. Nova observação irrelevante não concede nem estende validade; só pode manter revisão quando política aprovada permite equivalência com escopo/condições/critérios inalterados e comprovação registrada. Se materialidade não pode ser demonstrada, invalidar conservadoramente. Não reavaliar história para reativar aprovação antiga; não aceitar voto no digest anterior.

Para elegibilidade: recomputar conjunto de votos ainda válidos de sujeitos distintos, autenticados e autorizados, política e quorum, precondições, F2/Q/D/R, validade e vetos, sob transição serializável/compare-and-set. Se qualquer requisito falha ou é UNKNOWN, nenhum registro elegível. Record SIMULATION_ONLY e F3 DISABLED. Nenhuma API, token ou assinatura que executor real possa aceitar. A futura emissão operacional necessitará revisão de contratos e validação separada; aprovação de documentos não autoriza isso.

## 8. Concorrência, veto e auditabilidade

O host futuro deve tratar corrida de decisões (voto simultâneo, veto vs aprovação, retries, nova evidência ou expiração durante finalização). Contrato candidato: transições atômicas por aggregate+revision/version esperados, relógio confiável, sequência monotônica por aggregate persistida, comando idempotente e digest do payload. Um comando com mesma chave+mesmo conteúdo retorna recibo original histórico, não cria voto nem renova validade. Mesma chave+conteúdo diferente é conflito. Um voto duplicado do mesmo sujeito não aumenta quorum; revogação e escalonamento são novos eventos. Requisição stale retorna revisão atual e razão, nunca voto silencioso na nova revisão.

Veto/kill switch durável deve impedir nova elegibilidade/consumo no ponto de validação final. Ordenação é a ordem comprometida do serviço de autoridade, não timestamps recebidos de clientes; não presumir que um veto futuro pode impedir efeito passado. Quando houver executor futuro, distinguir revogação antes do efetivo dispatch de revogação depois de dispatch confirmado/incerto. Se corrida ou resultado indeterminado: bloquear novas tentativas, notificar e reconciliar estado externo; rollback é ação distinta e não automática. Não prometer atomicidade entre ledger e sistemas externos nem exatamente-uma-vez sem contrato do destino. No DG-003 não há efeitos externos e, por isso, essas garantias futuras ainda precisam ser testadas em isolamento.

Persistir antes de confirmar ao cliente. Falha de gravação, replay inconsistente, perda de contexto/âncora, erro de autenticação, ausência de política ou indisponibilidade de autorização => fail closed para recomendação/consumo, indicação clara de indisponibilidade, alerta consultivo por canal confiável quando possível. Reinício reconstitui apenas eventos comprometidos, verifica autenticidade/integridade, política e validade atuais; nenhum registro histórico restaura por si só elegibilidade, nem nova autorização a partir de retry. Revisões anteriores permanecem observáveis nestes estados. Não exigir que infraestrutura de observação pare por indisponibilidade da autorização; preservar os fatos e a urgência, sem mudanças no sistema.

## 9. Contratos de dados lógicos (propostas, não schemas/serviços implementados)

| Registro | Campos essenciais |
|---|---|
| DecisionCase | schema_version, case_id, identity/scope, current_revision, aggregate_version, severity/quality reference, projected_review_state, created_at |
| RecommendationRevision | case_id, recommendation_id/revision, snapshot_hash, severity_assessment_hash, claim_id, evidence_refs, action_type, target/environment, typed parameters+limits, alternatives, impact/risk/assumptions, preconditions, verification/rollback plan, policy/catalog hashes, required_roles/quorum, valid_until, canonical_digest, supersedes |
| ReviewRequest | request_id, revision_digest, review_view_digest, intended_role/scope, requested_at, expires_at, context and reason |
| HumanDecisionEvent | event_id, idempotency_key, aggregate/revision/digest/version, authenticated_subject, actor_role/scope, authority source/ref (sem token), event_type, reason_code, optional sanitized rationale/evidence_ref, captured_at/committed_at, correlation_id, policy_hash, review_view_digest, sequence |
| AuthorizationRecord (SIMULATION_ONLY) | record_id, case/recommendation_digest, snapshot/claim/policy hashes, valid decision event IDs, quorum/roles evidence, revalidation result+refs, issued_at, expires_at, effective_status, F3=DISABLED, purpose=SIMULATION_ONLY, digest, revocation linkage |
| DecisionAuditReceipt | aggregate sequence, command/event digest, prior/state revision, reason codes, receipt_id, committed_at, protected log ref, outcome, integrity/anchor information |

Todos os campos/enum são candidatos. Canonicalização determinística, versionada, unidades e timezone definidos, referências resolvíveis, digests não incluem dados voláteis de apresentação fora do contrato. Campos efetivos de identidade/role/tempo e ID de auditoria derivados do host; payloads não podem editá-los. Votos, vetos e revogações são append-only do ponto de vista lógico; relatórios mostram eventos históricos e projeção atual (não sobrescrever). Digests isolados não bastam contra adulteração; mecanismo de autenticação/controle de acesso/âncora e retenção deve ser escolhido e testado no host, sem declarar que SQLite/hash atuais resolvem. Audit trail deve preservar quem, qual versão, por que, com quais evidências, quando e estado resultante. Proteção de dados e segregação de tenants; rationale sanitizado, sem PAN/CVV/token, políticas de retenção e acesso explícitas, telemetria com dimensão de cardinalidade limitada. Nenhuma política de duração/retention de produção aprovada por este documento. Registro de autorização para simulação não é bearer token nem função executável.

Reason codes candidatos: ACK_ONLY, REVIEW_SCOPE_DENIED, ROLE_NOT_ELIGIBLE, SELF_APPROVAL_DENIED, DUPLICATE_VOTE, QUORUM_PENDING, REVISION_MISMATCH, DIGEST_MISMATCH, F2_INSUFFICIENT, POLICY_NOT_APPROVED, ACTION_NOT_CATALOGED, HARD_DENY, EVIDENCE_CHANGED, CONTESTED, DENIED, VETO_ACTIVE, KILL_SWITCH_ACTIVE, REVOKED, EXPIRED, CLOCK_UNTRUSTED, AUDIT_COMMIT_FAILED, REPLAY_CONFLICT, SIMULATION_ONLY, F3_DISABLED. Não alterar reason codes do SDK/DG-002.

## 10. Catálogo e política de atuação (nesta fase nenhum efeito real)

A recomendação é um tipo e parâmetros de domínio, não shell, SQL, script, URL arbitrária ou texto livre executável. Catálogo experimental futuro pode representar, sem efeito, expansão de recurso elegível com alvo/limite previamente definido. Política deve declarar serviço/ambiente/tenant, ação, parâmetros, precondições, efeito estimado, verificação, rollback, criticidade/claim elegível e roles/quorum. Default deny de ação desconhecida/campo extra/escopo ambíguo. Ausência de catálogo ou de política aprovada apenas permite observação/alerta e pedido de informações. Proibidos bypass de antifraude, ajuste de política de crédito, aprovação/bloqueio de transações, movimentação financeira, exclusão de evidências, credenciais de execução, ação cross-tenant e comando arbitrário. Rollback futuro nunca deve modificar regra de pagamento; exige autorização própria quando houver mudança real. Afastamento de risco e reversibilidade devem ser explicitados, não presumidos. Time de SRE não recebe autoridade de negócio por gravidade. O simulador futuro não possui rota para destinos reais nem credenciais, usa identificadores e efeitos fictícios, captura contagem de tentativas proibidas e zero efeitos externos; validação de isolamento é gate DG-004.

## 11. Casos E2E de contrato (DG3-T01–DG3-T20)

Expectativas propostas e não executadas; fixtures e oráculo congelados antes de implementar. Cada caso deve afirmar zero mutações externas/credenciais reais, F3 DISABLED, envelope original intacto e trilha auditável de evento e resultado.

| ID | Cenário | Resultado esperado |
|---|---|---|
| DG3-T01 | C0 e pico nominal | ausência de pedido indevido; observar |
| DG3-T02 | C3 parcial/DG-002 F2 insuficiente | escalar fato crítico; sem opção de aprovação operacional |
| DG3-T03 | F2 suficiente e proposta catalogada | revisar em AWAITING_DECISION; não executar |
| DG3-T04 | ACK, leitura ou timeout de resposta | nunca conta voto |
| DG3-T05 | Aprovação válida por responsável único, ação local sintética | REVIEW_APPROVED; revalidação antes de SIMULATION_ELIGIBLE |
| DG3-T06 | C4 amplo/dupla aprovação | PENDING_QUORUM até sujeitos/roles distintos exigidos |
| DG3-T07 | Mesmo sujeito com duas roles/retry/voto duplicado | quorum não aumenta |
| DG3-T08 | Revisor autoaprova própria proposta ou escopo outro tenant | deny; nenhuma elegibilidade |
| DG3-T09 | Aprovação/role falsificada, sessão expirada ou campo extra | negar e auditar sem expor segredo |
| DG3-T10 | Contestação e evidência contrária | CONTESTED, nova revisão; votos antigos não valem |
| DG3-T11 | Recusa, veto, retirada de aprovação | nenhum consumo/elegibilidade; não ressuscitar revisão |
| DG3-T12 | Expiração fronteira exata, relógio regressivo | negar; retry não estende validade |
| DG3-T13 | UI exibe revisão antiga, mudança de alvo/política/impacto ou Q | mismatch/invalidação; nova análise, nova aprovação |
| DG3-T14 | Alteração irrelevante comprovada versus materialidade incerta | manter somente conforme regra aprovada; incerta invalida; sem renovar |
| DG3-T15 | Votos concorrentes, veto e aprovação em disputa | CAS/ordem comprometida, veto vigente bloqueia elegibilidade/consumo |
| DG3-T16 | Queda antes/depois commit, retry após timeout | recibo idempotente, sem duplicata/autoridade obsoleta |
| DG3-T17 | Reinício, journal/âncora corrompida ou role revogada | fail closed; histórico separado de elegibilidade atual |
| DG3-T18 | Ação proibida, política desconhecida, tentativa de uso fora do simulador | deny independentemente de C4/quorum; nenhuma credencial real |
| DG3-T19 | UI/API/CLI, acessibilidade, dados sensíveis e escopo | mesmo predicado, sem aprovação implícita, sem vazamento cross-tenant |
| DG3-T20 | Carga sustentada, contestação/escalonamento e falhas concorrentes | integridade, sem duplicidade, métricas PEF completas e F3 DISABLED |

/admin/mitigation/toggle existente não é sujeito do contrato implementado: DG-004 deverá usar fixture isolada, com atuador real/experimental fora do caminho de governança, e provar que simulação não modifica pool, roteamento, transações ou infraestrutura. Se o laboratório ainda permitir efeitos do toggle fora do harness, declarar explicitamente e não chamar de governança homologada. Nenhuma mudança neste documento remove esse endpoint.

## 12. Performance Engineering Framework E2E

As três dimensões permanecem requisitos transversais:
| Dimensão | Métricas propostas | Interpretação |
|---|---|---|
| Cognitiva | P50/P95/P99 por motor, composição, classificação, criação de proposta, revalidação; CPU por avaliação e por decisão; taxa de diagnóstico/suficiência indevida | distinguir tempo de formação de janela, computação, resolução de refs, espera humana |
| Operacional | throughput de eventos/decisões/receipts, filas, reject/expired/contested, I/O CPU RSS, concorrência, conflitos e retries, latência ingestão→proposta e aprovação→receipt, recuperação | tempo humano por classe e urgência separado; não reduzir validade ou induzir aceite rápido para atingir meta |
| Experimental | tempo e recursos por teste DG3-T01–20, concorrência e cenários de falha; repetibilidade, cobertura de predicados, audit replay, overhead da instrumentação, comparação baseline/candidato | medir CI e runtime separadamente; não omitir falhas ou casos incompletos |

Medir percentis reais, populações e denominadores explícitos, warmup, repetição, ambiente/seed/configuração/commit e ranking de custo por caso. Não somar percentis nem comparar relógios não sincronizados; duração local monotônica, instantes UTC de domínio com qualidade do relógio. Medir impacto no SDK observacional com/sem camada proposta; nenhuma dependência de aprovação humana para ingestão ou detecção. Registrar latências censuradas (ex.: aprovação não chegou) e sem confundir redução de tempo de teste com ganho de runtime. Sem novos targets de produção até baseline e revisão; ausência de métrica não equivale a sucesso. Performance não autoriza pular checks, auditoria ou segregação.

## 13. Gate de revisão e próximos passos

Pendente: revisão do produto dos papéis e quorum (especialmente impacto transacional), semântica de contestação/veto, revisão e validade, default deny, campos/scope e políticas de catálogo. Confirmar integração da PR #38 antes de implementar algo dependente; não alterar main nem fechar trabalhos experimentais só por documento. DG-004 deve definir protocolo de validação prospectiva isolada com oráculo independente, fixtures, fases, invariantes, medição e critérios de aceitação; PEF-001/002 definem contrato transversal/inventário antes de instrumentação. Implementação somente após decisão explícita de escopo e revisão. Não promover A2/A3 nem F3 pela aprovação do DG-003 ou pelo sucesso da CI existente.

**Estado:** proposta e revisão documental; nenhuma permissão real, API, UI, política executável, mudança de código ou teste técnico DG3 executado. Não se confunde aprovação humana de uma recomendação, autorização formal simulada, execução e confirmação de recuperação.
