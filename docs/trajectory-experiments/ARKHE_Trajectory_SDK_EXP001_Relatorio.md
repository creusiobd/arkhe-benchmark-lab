# ARKHÉ Trajectory SDK 0.2.0 — EXP-001
**Data:** 16/12/2026 | **Responsável pelo produto:** Creúsio Kizua  
**Escopo:** validação local e sintética. Não representa homologação produtiva.

## 1. Decisão de portfólio
- Trajectory SDK: único produto ativo, prioridade P0, foco cartões e pagamentos.
- Defensive SDK 0.3.0: produto e domínio independentes, trabalho pausado até fevereiro de 2027, condicionado ao retorno aguardado. Não foram executados seus testes.
- Revenue Radar/ARKH-: fora do escopo ativo, preservado. Nenhum arquivamento remoto foi executado.
- PM-001: postergada. Não foram criadas/fechadas issues, modificados branches, código remoto ou executados merges.
- Bounded contexts, SRP, DDD e independência de versões. A separação física dos repositórios é atividade posterior, sujeita à preservação da história e revisão humana.

## 2. Evidência de origem e execução
Snapshot: [commit Git](https://github.com/creusiobd/arkhe-benchmark-lab/commit/72b32aa94fad9b29dfa0745652402e9b83389727). Extração seletiva de 30 arquivos de fonte, testes, exemplos, manifesto, config e licença; cada arquivo verificado pelo SHA-1 de objeto blob Git. Não é cópia integral do repositório. Runtime Python 3.12.16; build via setuptools 84.2.1 e wheel 0.48.0. Instalação do wheel em venv sem dependências externas e sem index de pacotes.
- 62/62 testes unittest na árvore fonte (0,074 s), 62/62 dos mesmos testes no pacote instalado (0,066 s). Tempos de execução locais, não benchmark de latência.
- Build wheel e sdist: exit 0; manifesto e hashes no arquivo de evidências.
- CLI doctor: sdk=0.2.0, mode=observe, network_required=false, runtime_dependencies=[]; persistência padrão em memória.
- Configuração cards, versão 1, hash f23a5492cf55fd69a07c094f73a1dbd1b1b863222110e0f3d753f3998d82d61f.
- Demo de cartões original: 7 amostras. Desvio em T+30s por queue-rising; limiar absoluto de latência não rompido nesse exemplo. Replay via CLI idêntico byte a byte às avaliações da demo.
- Journal SQLite, idempotência, janela temporal, limites, replay, rejeição de conflito, isolamento de histórias e demais invariantes constam entre os testes aprovados. Não foram testadas HA, integração OTLP real, carga produtiva ou segurança distribuída.

## 3. Experimentos adicionais
Harness externo com perfis determinísticos escritos nesta auditoria, horário sintético fixo e amostra a cada 10 s; configuração original de cards sem alteração. Baseline ilustrativo OR: latência p95>1500ms OU timeout>3% OU recusa técnica>2%; primeira ultrapassagem, sem persistência. Comparação do mesmo fluxo, sem afirmar equivalência a um monitor comercial. Resultado não é o experimento de 30 segundos anteriormente publicado.

| Cenário | Primeiro desvio SDK | Baseline absoluto | Lead | Final |
|---|---:|---:|---:|---|
| Nominal | nenhum | nenhum | N/A | normal |
| Progressivo | 30s | 70s | 40s | deviation |
| Abrupto | 30s | 30s | 0s | deviation |
| Oscilação autorrecuperável | nenhum | nenhum | N/A | normal |
| Degradação + recuperação | 30s | 70s | 40s | normal |
| Telemetria parcial após warmup | nenhum | nenhum | N/A | normal |
| Telemetria parcial desde início | N/A | N/A | N/A | insufficient_evidence |

6 asserções explícitas no harness foram satisfeitas. Não é suíte de validação estatística. Detecção refere-se ao status deviation, não qualquer finding em avaliação de evidência insuficiente. No progressivo o primeiro finding foi queue-rising (inclinação 1/s, limiar 0,5/s, persistência 2); p95=570ms em T+30s. A recuperação voltou a normal em T+90s, primeira observação desse estado. Dados nominais apresentam 2 amostras iniciais insuficientes devido a warmup. Sem novo alerta em oscilação isolada, mas não generalizar FPR.
 
## 4. Achados de engenharia
### EXP-F01 — Atualidade por métrica
Após 3 amostras com todas as métricas, foi mantida apenas a latência, em intervalos de 10s. O motor permaneceu normal até T+300s; em T+310s passou a insufficient_evidence (amostragem insuficiente para fila/retry). Métricas anteriores permanecem válidas dentro da janela de 300s, ainda que a amostra recente seja incompleta. Com métricas faltantes desde o início, a avaliação é insuficiente imediatamente. Comportamento consistente com a implementação atual por janela; risco de interpretação de normal como saúde atual quando parte da telemetria não está atualizada. Definir SLA de frescor por métrica, frequência esperada, cobertura e motivo explícito de evidência insuficiente. Não tratar como erro de código confirmado sem definir contrato de negócio.

### EXP-F02 — Fronteira transação vs canal
Uma jornada individual nominal completa (receipt → validation → fraud_check → limit_lookup → authorization → response), dentro dos prazos, terminou insufficient_evidence porque o preset cards possui regras de métricas agregadas no step channel_window e as mesmas regras são avaliadas em cada trajetória. O SDK particiona por trajectory_id e não mistura históricos. Logo, a semântica de saúde de transação e de saúde agregada do canal requer contratos de configuração/especificação separados. Não adicionar métricas inventadas ou duplicar agregados em cada transação. Proposta: configurações dedicadas para contexto Transaction Journey e Channel Health, e composição explícita de evidências no nível de aplicação. Avaliar desenho de regras aplicáveis por contexto e garantir ausência de vazamento.

### EXP-F03 — Antecipação condicionada
Progressivo +40s, abrupto 0s. Comparador usa limites pré-especificados do preset; vantagem resulta da regra de tendência/persistência (não prova predição causal, nem redução de perda financeira). Próximo gate deve usar matriz com diversidade de regimes, baseline de tendências competitivo, igual janela e qualidade de evidência, calibração separada da validação, lead quando ambos detectam, recall, falsos positivos e censura.

## 5. Próxima atividade prioritária — EXP-002 Contrato de domínio e frescor
1. ADR: separar Transaction Journey e Channel Health, mantendo biblioteca JourneyEngine única.
2. Formalizar contratos: identidade, event time, ingest time, dimensão, cobertura, freshness, cadência, escopo e SLO por perfil.
3. Especificar testes red/green para ausência parcial de telemetria após warmup, perda prolongada, transação completa sem métricas de canal, isolamento de tenants, atraso e duplicata.
4. Propor correção só após aprovação do contrato; preservar snapshot 0.2.0. Não incrementar versão sem mudança e validação efetivas.
5. Repetir EXP-001 no candidato e avançar para harness representativo E2E (autorização, amplificação de retentativas, fila, workers, saturação).
6. Reconciliar artefato histórico TypeScript/AI Studio; os 30s originais e os 190/274 testes ainda não foram reproduzidos. MVP Python 0.1.0 distinto não foi executado nesta rodada; priorizou-se SDK 0.2.0.

**Parecer:** PASS para build, instalação isolada, 62 testes e replay. PASS limitado aos cenários sintéticos definidos. Gate de prontidão operacional permanece aberto pelos achados de semântica/frescor e ausência de teste produtivo. Nenhuma issue técnica foi fechada.
