# ADR-EXP002 — Integridade de contexto e evidência
**Status:** proposta implementada em candidato local, pendente de revisão e publicação.
**Base:** arkhe-benchmark-lab commit 72b32aa94fad9b29dfa0745652402e9b83389727, Trajectory SDK 0.2.0. Candidato 0.3.0a1 (versão local, sem release).
## Decisão de domínio
- Uma instância de JourneyEngine observa um único tenant, identificação de jornada e versão. Mantém isolamento de trajetórias.
- `legacy`: padrão compatível com configuração anterior; regras e serialização permanecem iguais por padrão. Preset `cards` permanece legado.
- `transaction`: grafo estrutural, entrada explícita, pelo menos uma conclusão alcançável, caminhos para conclusão, prazos em etapas não terminais. Baselines/regras agregadas proibidos. Uma jornada em curso ou sem entrada é `insufficient_evidence`; uma jornada completa, sem desvios observados, é `normal`. Desvios conhecidos têm findings; falta de contexto prevalece no status. Normal não significa autorização aprovada nem saúde agregada.
- `channel`: um passo agregado terminal, regras explicitamente ligadas ao passo e cada regra com `max_age_seconds` obrigatório. Não injeta métricas do canal nas transações individuais.
- `cards-transaction` e `cards-channel`: configurações versão 2 com journey_id distintos. O host deve rotear e configurar instâncias distintas. Não há orquestrador/integração automática nesta entrega.
## Política de evidência
- `max_age_seconds`: limite positivo <= janela analítica; aplicável opcionalmente a regras legadas e obrigatório no escopo channel. Idade = relógio de avaliação menos event_time da última amostra válida da métrica, não ingested_at. Limite inclusivo. Dados dentro do limite podem ser reaproveitados; latência de recepção não rejuvenesce amostra.
- Após intervalo superior ao limite, apenas o sufixo contíguo recente suporta agregação, amostras mínimas e persistência. Um novo ponto não reconstrói artificialmente a continuidade. Quando a condição de desvio está presente, mas a persistência ainda não pode ser demonstrada por falta de amostras, status insuficiente.
- `missing_metrics` contém `metric:rule:stale` ou `metric:rule:persistence_warmup`, além dos motivos já existentes. Uma regra obsoleta não gera achado atual; outras regras com evidência válida podem gerar findings mesmo com status insuficiente. Histórico anterior permanece no diário. Tendências diagnósticas de métricas com SLA usam a idade mais estrita entre as regras dessa métrica; não confundem a janela histórica com evidência fresca.
- 20s é uma hipótese ilustrativa para coleta a cada 10s, não um valor universal nem SLA comprovado. O host precisa chamar check em cadência explícita quando não há novos eventos; SDK não agenda avaliações.
## Compatibilidade
Novos campos opcionais não aparecem no JSON legado quando unset/default, preservando hash de config e replay. Novas configurações têm hash distinto. Não reutilizar diário legado com o novo perfil; criar diário separado, preservar original. Não há migração automática, mudança de formato de eventos ou alteração da fórmula de riscos.
## Fora de escopo
Defensive SDK, Revenue Radar, IA adicional, novas integrações, ação automática de remediação, HA, storage distribuído, prova científica generalizada ou release oficial. Nenhuma escrita GitHub.
