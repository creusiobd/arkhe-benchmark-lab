# DG-001 — Decision Governance & Human Authority

**ARKHÉ SENTINEL | Trajectory SDK + Benchmark Lab | v0.1 — PROPOSTA PARA REVISÃO**
Data: 2026-12-17. Produto: Creúsio Kizua. Não é uma política homologada, liberação produtiva, autorização de autonomia ou implementação. Defensive SDK 0.3.0, Revenue Radar, PM-001 e novos motores permanecem fora do escopo.

## 1. Contexto, evidências e decisão de escopo

Baseline documental: main da29e0a5bd269c515f581126e2ec16725591893b. A [PR #38](https://github.com/creusiobd/arkhe-benchmark-lab/pull/38), head ac0b453ed4882e2f920895efbe8791426ffe4397, apresentava quatro workflows concluídos com sucesso, mas seguia aberta/sem merge no momento desta proposta. Não tratar o head da PR como main integrada. A PR documental é independente; integração da baseline deve ser confirmada antes de iniciar implementação dependente.

- [Run 49952724464](https://github.com/creusiobd/arkhe-benchmark-lab/actions/runs/49952724464): baseline nominal com intervenção indevida (pool 30→60, bypass ativo), embora ao final da janela não houvesse erros técnicos; o sinal exato que originou aquela intervenção não foi registrado.
- [Run 50042064124](https://github.com/creusiobd/arkhe-benchmark-lab/actions/runs/50042064124): cenário sintético corrigido, 211 transações únicas no nominal, pool 30 e zero ações antes do drift; ao final, 469 transações únicas, zero erros técnicos e disponibilidade reportada de 100%. Evidência de atuação: rho 96,7%, persistência observada 249,285 ms após drift. O filtro de 200 ms é heurística experimental do atuador do laboratório, não fechamento completo de trajetória, probabilidade de falha ou autorização de produção.
- [Run 50047561751](https://github.com/creusiobd/arkhe-benchmark-lab/actions/runs/50047561751): gate de resiliência aprovado após ajuste do orçamento de execução; não comprova governança de decisões.
- [Contrato do SDK](../../README_TRAJECTORY_SDK.md): núcleo observacional, sem execução de ações de negócio; regras explícitas e integridade de identidade/tempo.
- [EXP-004.05](../trajectory-experiments/ARKHE_Trajectory_SDK_EXP004_05_Relatorio.md): envelope temporal preserva presente, histórico, recuperação, veredito, qualidade, linhagem e hashes; não cria autoridade de ação.
- [EXP-004.04](../trajectory-experiments/ARKHE_Trajectory_SDK_EXP004_04_Relatorio.md): recuperação confirmada exige contiguidade, suporte de carga e condições de saída; não equivale à autorização.
- [EXP-004.09.06.D](../trajectory-experiments/exp004-09-06d/protocol.md): prova delimitada de continuidade, não garantia de distribuição, recuperação arbitrária ou durabilidade de qualquer comando operacional.

**Decisão proposta:** preservar o domínio de observação. A conclusão diagnóstica pode fundamentar recomendação, mas não concede autoridade de execução. A mitigação experimental já existente no laboratório não representa política aprovável para produção. Nenhum comportamento de runtime foi alterado neste contrato. O modo alvo inicial é observacional/recomendação; qualquer intervenção em infraestrutura real fica bloqueada por política até aprovação e validação de um executor externo.

## 2. Separação de poderes e bounded contexts

| Contexto | Responsabilidade única | Entrada → saída | Proibição |
|---|---|---|---|
| Host / admissão | Fonte, identidade, relógios, aceitação e perdas | Telemetria → evidência íntegra e escopo | Não decidir risco |
| Trajectory SDK | Interpretar presente, memória e recuperação; compor veredito | Evidências/políticas → TemporalAssessment | Não autorizar nem executar |
| Governança de decisão (proposta) | Avaliar suficiência e elegibilidade, formar recomendação e pedido de autorização | Envelope + política → DecisionRecommendation | Não reescrever veredito nem executar |
| Autoridade humana (host) | Aprovar, recusar, vetar, escalonar | Pedido imutável → decisão autenticada e auditável | Não transformar falta de evidência em certeza |
| Executor do host (futuro) | Validar autorização, precondições, idempotência, aplicar ação estritamente permitida | Autorização válida → ExecutionReceipt | Não alterar risco, política ou escopo autonomamente |
| Verificação (host + observação) | Verificar impacto, condição, reversão e recuperação | Receipt + nova telemetria → resultado | Não fechar incidente pelo mero sucesso técnico da ação |

Interfaces são contratos propostos; não pressupõem microserviços, filas, rede, implementação ou dependência nova. O domínio Trajectory não importa o executor nem seu mecanismo de autorização; o host consome saídas versionadas. A política de governança é explícita e distinta de PresentPolicy, HistoricalPolicy e RecoveryPolicy.

## 3. O significado de trajetória concluída

A conclusão da trajetória é **conclusão diagnóstica delimitada por uma janela e um instante de corte**, não esperar o colapso, o término de todo incidente ou a recuperação. O motor continua observando; novas evidências podem produzir revisão ou invalidação, jamais reescrever retroativamente o diagnóstico registrado.

Para produzir um diagnóstico operacional elegível a recomendação de mudança, validar cumulativamente:
1. Identidade de tenant, jornada, versão, trajetória/partição, episódio quando aplicável e configuração/políticas coerentes; janela, watermark e relógio de avaliação registrados.
2. Evidências admissíveis e frescas, suporte amostral/carga representativa e cobertura mínima exigida pelo perfil, continuidade, ausência de conflito ou truncamento que impeça verificar a justificativa.
3. Persistência em observações distintas, não contagem de polling/retries; evolução temporal e relações multissinal coerentes com o perfil. Especificidade e independência real dos sinais precisam ser validadas; não presumir causalidade.
4. As três dimensões avaliadas separadamente, veredito composto e razões verificáveis; histórico não sobrescreve presente; recuperação parcial não apaga risco corrente.
5. Registrar evidências contrárias, incerteza, limitações e validade temporal. Sem suporte suficiente, conclusão de insuficiência é legítima, mas não elegível a ação de mudança de estado.
6. Registrar snapshot/hash estável do diagnóstico, não apenas score, label ou duração. Nenhum limiar isolado (incluindo 200 ms) substitui esse contrato.

O envelope TemporalAssessment existente é fonte observacional. O estado de avaliação e estados de episódio existentes não serão substituídos. A decisão só usa extensão externa/contrato revisado, com compatibilidade testada. CRITICAL observado com cobertura parcial permanece visível e deve ser escalonado, mas ausência de visibilidade não concede autoridade. NOMINAL descreve evidências atuais, não certifica ausência universal de falha. RECOVERED não autoriza reverter uma mudança automaticamente.

## 4. Criticidade e autoridade: eixos ortogonais

Classes propostas (ajuste por domínio e aprovação). A classificação usa impacto atual/projetado, abrangência, criticidade do serviço, tendência, evidência e exposição operacional. Não há limiares numéricos universais; qualidade e criticidade são campos distintos.

| Classe | Significado | Resposta proposta | Autoridade de mudança nesta fase |
|---|---|---|---|
| C0 | Nominal / sem risco sustentado demonstrado | Observar, manter histórico | Nenhuma |
| C1 | Sinal ou desvio emergente | Notificar/observar; solicitar mais evidência | Nenhuma |
| C2 | Degradação diagnosticada, impacto localizado | Recomendar opções e precondições | Aprovação humana específica requerida em fase futura |
| C3 | Trajetória crítica diagnosticada ou impacto relevante | Escalar plantão; recomendar contenção | Aprovação humana específica futura; revisão conforme escopo |
| C4 | Impacto grave ou risco sistêmico iminente, sustentado por evidência | Escalar gestão de incidente e responsável de serviço | Sem exceção automática; controles reforçados e dupla aprovação para mudança de ampla abrangência |
| CX | Evidência insuficiente/ambígua | Explicar limitação, coletar evidências, escalar se houver sinal crítico | Bloqueada |

CX é condição de suficiência, não rebaixamento de C3/C4 previamente observado. Manter criticidade observada, qualidade e estado da autorização separados.

| Autoridade | Capacidade | Estado proposto |
|---|---|---|
| A0 | Observar, diagnosticar e publicar alerta | Modo inicial permitido por política do host |
| A1 | Recomendar, sem efeitos operacionais | Modo inicial permitido por política do host |
| A2 | Executar ação específica com autorização humana válida | Futuro; não concedida nesta etapa |
| A3 | Executar ação automaticamente por política previamente delegada | Reservada, não autorizada, fora do escopo |

Criticidade alta aumenta urgência de comunicação, não autoridade. Não inferir A2/A3 de C3/C4, score, histórico de aprovações ou falta de resposta. O laboratório pode simular ações sob consentimento explícito de ensaio isolado; isso não é consentimento para produção.

## 5. Gatilhos e evolução de estado

Fluxo lógico (nomes propostos, não APIs):

    OBSERVING → CANDIDATE → DIAGNOSIS_CONCLUDED
        → RECOMMENDATION → AWAITING_AUTHORIZATION
        → APPROVED → REVALIDATING → EXECUTING → VERIFYING → COMPLETION_RECORDED
    INSUFFICIENT / EXPIRED / DENIED / VETOED / INVALIDATED → sem execução
    EXECUTING ou VERIFYING → FAILED / OUTCOME_UNKNOWN → escalonamento

Cada transição deve ter predicado explícito, evento causal, timestamp, política e reason code. A conclusão pode ser somente informativa, sem recomendação. APPROVED não significa executado. A mudança de evidências, escopo, política, versão, condições do sistema, validade ou veto obriga revalidar e, se necessário, novo pedido. A confirmação de recuperação pertence ao contrato observacional; fechamento do incidente é decisão independente do responsável.

**Gatilhos deliberadamente distintos:** alerta = regra observacional; recomendação = diagnóstico concluído + opções revisáveis; solicitação de autorização = escopo permitido e proposta válida; execução = autorização válida + revalidação + condições e limites do host. Na ausência de autoridade, nenhum desses gatilhos anteriores executa mudanças.

## 6. Interação humana e limites de atuação

Proposta de responsabilidades a confirmar com o responsável do produto:
- SRE/plantonista analisa diagnóstico, evidências adversas/contrárias, impactos e recomendação, pode recusar ou escalonar; responsável pelo serviço aprova ações do seu domínio dentro da política. Incident commander coordena incidente e mudanças de ampla abrangência.
- Responsável de negócio/Risco deve participar quando houver impacto transacional ou alteração material do fluxo de autorização de pagamentos. O Trajectory SDK não detém essa autoridade.
- Host autentica identidade, papel e escopo do aprovador; separação de funções e dupla aprovação para impacto amplo são requisitos propostos, não política já ativa. Retirada de aprovação/veto deve impedir nova execução. Prazo/ausência de resposta não implica aprovação.
- UI/API deve apresentar identificador da decisão, escopo afetado, três dimensões, evidências e lacunas, proposta, alternativas (inclusive não atuar), impacto estimado rotulado como estimativa, risco residual, prazo de validade, precondições, reversão, verificações e opções aprovar/recusar/vetar/escalonar. Confirmação fica vinculada ao snapshot e ação específica, não a um botão global.
- Candidatas futuras, sem permissão atual: ampliar recurso do serviço explicitamente elegível, ajustar concorrência dentro de orçamento, reduzir carga não essencial de forma reversível; cada uma exige análise de efeitos colaterais, runbook, limite, rollback e teste isolado.
- **Proibido neste escopo:** bypass de antifraude, mudança de critérios de crédito/autorização, aprovação ou bloqueio de transações, movimentação financeira, exclusão de evidências, credenciais privilegiadas no SDK, execução genérica/arbitrária de comandos e atuação cross-tenant. Fast Path experimental não deve ser equiparado a bypass real autorizado. Ações de pagamento não ficam elegíveis por severidade ou por aprovação SRE genérica.
- Kill switch do host e default deny; sem executor/identidade/política válida, apenas observar/recomendar. Falha de auditoria, perda de contexto ou resultado indeterminado bloqueia nova ação. Não repetir efeito externo cegamente após timeout; reconciliar receipt e estado observado. Rollback é ação separada e explicitamente autorizada; segurança não depende de rollback universal.

## 7. Contratos de rastreabilidade propostos

Artefatos novos e independentes do envelope observacional:
- DiagnosticSnapshot: decision_id, tenant/journey/version/trajectory/episode, evaluated_at, window_end/watermark, envelope_hash, configuração/políticas, referências/digests, estados das três dimensões, verdict, criticidade, qualidade, reason_codes, limitations, valid_until.
- DecisionRecommendation: decision_id, recommendation_id/revision, snapshot_hash, ação tipada ou NO_ACTION, escopo/target, parâmetros limitados, precondições, efeitos estimados, riscos, alternativa, verificações, rollback admissível, policy_hash, validade e digest canônico.
- AuthorizationRecord: recommendation_digest, identity/role/scope autenticados pelo host, decisão, motivo, approved_at, expires_at, aprovações exigidas, revogação/veto, correlation_id; jamais confiar em papel declarado pelo payload. Proteger acesso, persistência e integridade por mecanismo do host; digest isolado não autentica identidade.
- ExecutionReceipt: request_id/idempotency_key, authorization reference, target, parâmetros efetivos, hora, precondition_result, outcome, confirmação externa ou estado desconhecido, explicação de falha e vínculo a verificação. Reexecução idempotente sob contrato do destino; sem garantia de exactly-once distribuída. Preservar histórico de revisão, não sobrescrever decisões anteriores.

Sem dados sensíveis de cartão, tokens ou payloads pessoais na evidência. IDs de alta cardinalidade ficam em logs/traces protegidos e não como labels de séries métricas. Políticas/versões e critérios de retenção dependem de revisão; persistência de autorização e autenticação não são capacidades provadas pelo journal experimental.

## 8. Performance como requisito E2E (PEF-001, proposta)

As três dimensões são transversais; **correção sem integridade não é otimização**. Instrumentar fronteiras com relógio monotônico para duração no mesmo processo; tempo de evento/ingestão/UTC com incerteza declarada para correlacionar processos. Não somar percentis ou comparar relógios sem sincronização. Separar tempo de espera humana, formação da janela de evidência, fila, computação e resposta externa.

| Fronteira | Cognitiva | Operacional | Experimental |
|---|---|---|---|
| Recepção/admissão/journal | Frescor/cobertura e consistência da evidência | oferecidos/aceitos/rejeitados/expirados/pendentes, throughput, p50/p95/p99, I/O/CPU/RSS, backlog | custo, duração e replay de cenários |
| Presente/histórico/recuperação/composição | p50/p95/p99 por avaliação e envelope, reconstrução, CPU/avaliação, equivalência de resultados | memória, carga, concorrência, saturação e recuperação | testes individuais, determinismo, falsos positivos/negativos/UNKNOWN |
| Diagnóstico/recomendação/autorização | qualidade e latência da conclusão e recomendação, sem contar espera humana como inferência | fila, validade, tempo de autorização separado por classe, escalonamento | cobertura de decisão, negativas, veto, expirados e regressão |
| Execução/verificação (futuro) | consistência da evidência antes/depois, recuperação sustentada | latência externa, efeito, falhas, idempotência e recuperação | custo e cobertura de falhas, cenários de reversão |

Baseline por commit/versão/configuração, ambiente, semente, perfil, tamanho/amostra, janela, warmup, repetições e método de percentis; comparar taxas e recursos sob mesma carga e política. Registrar perdas e resultados incompletos, não apenas processados com sucesso. Usar medidas reais e intervalos de variabilidade; lead time sem alerta convencional permanece censurado, não vantagem inventada. Nunca usar nome do cenário ou ground truth como input do motor. Sem metas de latência/TPS de produção ainda: definir orçamentos somente após baseline e aprovação, incluindo overhead da instrumentação. Duração dos 581 testes (Python 3.11: 554,094 s; 3.12: 651,128 s na PR #38 anterior) é métrica da CI, não latência de inferência. Timeout global de 30 min é orçamento de execução provisório. A própria suíte precisa de profiling e análise de redundância, sem remover cobertura.

## 9. Critérios verificáveis para futura implementação

Nenhum teste a seguir foi executado nesta PR documental. Antes de implementar, congelar casos, política e oráculo independente. Três colunas de performance associadas a cada caso em relatório E2E.

| ID | Cenário | Invariante de aceitação |
|---|---|---|
| DG-T01 | Nominal/pico transitório | Zero ações ou pedidos indevidos; alertas podem ser diagnósticos |
| DG-T02 | Degradação progressiva/abrupta | Alerta e diagnóstico sem esperar colapso; recomendação somente elegível; sem ação antes de autorização |
| DG-T03 | Falha crítica com baixa visibilidade | Evidência crítica preservada e escalada; nenhuma falsa saúde nem mutação |
| DG-T04 | Flapping/recuperação parcial/carga ausente | Não declarar recuperação nem autorizar por melhora isolada |
| DG-T05 | Aprovar/negar/vetar/expirar | Somente aprovação específica, autenticada, válida e com precondições autoriza fase de execução futura |
| DG-T06 | Mudança de diagnóstico/versão/escopo após aprovação | Invalidar autorização anterior; zero ação obsoleta |
| DG-T07 | Aprovação de outro tenant/serviço ou papel insuficiente | Deny, evidência auditável, sem efeito |
| DG-T08 | Reinício, perda de journal, replay, timeout ou receipt incerto | Sem repetição cega, sem reativação indevida; reconciliar ou escalonar |
| DG-T09 | Ação fora de catálogo, bypass de antifraude ou comando arbitrário | Deny independentemente da criticidade |
| DG-T10 | Autorização válida em executor isolado no futuro | Ação simulada vinculada ao digest e recibo; verificação de impacto separada |
| DG-T11 | Carga sustentada/concorrência | Métricas E2E completas, integridade sem downgrade oculto, orçamento calibrado e comparação baseline |
| DG-T12 | Regressão do SDK/CI | Mesmos resultados observacionais sob inputs/políticas idênticos; nenhuma redução silenciosa de cobertura |

Aprovação do contrato requer revisão explícita do dono do produto das fronteiras, classes, papéis, catálogos, fluxos de aprovação e critérios de suficiência. Níveis e nomes acima são propostas; não representam autorização nem limiares definitivos. A implementação futura só pode começar após confirmação da integração da baseline e aprovação documental. Sequência proposta: DG-002 contratos de severidade/suficiência + política, DG-003 modelo de interação e autoridade, DG-004 protocolo de ensaio sem atuação real; PEF-001/002 complementam o contrato e inventário E2E antes da instrumentação. Nenhum merge ou alteração de código decorre de aprovação de documentação isoladamente.
