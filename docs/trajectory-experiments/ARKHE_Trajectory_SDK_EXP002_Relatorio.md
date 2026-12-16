# ARKHÉ Trajectory SDK — EXP-002: Domain Integrity & Evidence Quality
Data: 16/12/2026. Candidato local 0.3.0a1, base 0.2.0 (SHA 72b32aa94fad9b29dfa0745652402e9b83389727). Sem publicação, merge ou alteração remota.

## Objetivo
Resolver duas lacunas documentadas no EXP-001: métricas antigas sustentando normal após interrupção parcial e avaliação da transação completa como insuficiente pela exigência de agregados de canal. Defensive SDK pausado até fevereiro de 2027, Revenue Radar fora do escopo. PM-001 postergada.
## Implementação
- Um JourneyEngine, escopos explícitos transaction e channel, legado preservado.
- transaction: entrada configurada, grafo com caminho de conclusão, prazos de etapa, conclusão terminal. Sem regras agregadas. Antes de completar, insuficiente; transição inválida é desvio quando contexto suficiente. Ausência da entrada/terminal: insuficiente.
- channel: um passo agregado, regras com SLA explícito de idade em segundos. `max_age_seconds` configurável por regra: relógio de avaliação menos event_time; inclusive no limite, não depende de ingest_at. Lacunas reiniciam suporte de agregação/persistência. Métrica obsoleta não produz finding atual; sinais válidos de outras regras continuam disponíveis. Motivos explícitos em missing_metrics. Tendências usam o limite mais estrito por métrica quando configurado.
- Dois presets novos, identidade da jornada distinta, versão de configuração 2. cards-transaction e cards-channel. Preset cards original permanece legado, sem mudança de hash.
- Limite de 20s do canal é hipótese de laboratório para amostras a cada 10s; deve ser calibrado. O host precisa acionar check em ausência de eventos. Não há roteamento automático entre perfis.
- Local candidate 0.3.0a1; nenhuma publicação oficial. ADR-EXP002 no pacote.

## Evidência red/green
15 testes iniciais na base: 13 erros devido a campos desconhecidos e contratos ausentes. Após implementação 77/77. Oito testes adicionais: 85/85 finais, 62 originais + 23 novos. Mesmos 85 executados no wheel instalado em venv (não 170 testes distintos). Python 3.12.16. Build wheel + sdist, instalação offline --no-index --no-deps, doctor confirma zero dependências externas. Patch de 13 arquivos verificado com git apply --check; original preservado.
Testes cobrem idade, fronteira inclusiva, recepção tardia, gaps, re-aquecimento, persistência, cache entre regras com idades distintas, checks históricos, fresh finding durante insuficiência, ausência de entrada, conclusão, transições e deadlines, isolamento tenant, validação, replay e diário durável.
## Comparação experimental
| Cenário | 0.2.0 (EXP-001) | 0.3.0a1 |
|---|---|---|
| Completa transação nominal | insufficient_evidence | normal, sem missing_metrics |
| Telemetria parcial, última completa T+20s | normal até T+300s, insuficiente em T+310s na sondagem estendida | insuficiente em T+50s, após exceder limite de 20s |
| Nominal de canal | sem desvio | sem desvio |
| Progressivo | desvio T+30s / baseline T+70s | mesmos tempos; +40s |
| Abrupto | ambos T+30s | ambos T+30s, 0s |
| Oscilação isolada | sem desvio | sem desvio |
| Recuperação após degradação | voltou normal T+90s | voltou normal T+90s |
7 asserções de cenários passaram. Mesmos inputs sintéticos do EXP-001, identidade/config alterada para o novo perfil; transação foi reconstituída com sequência e horários sintéticos equivalentes. Comparador OR absoluto: p95>1500ms OU timeout>3% OU recusa técnica>2%, sem persistência. Não é cenário histórico dos 30s divulgado. Não é validação estatística, prova causal, prova de economia, nem resultado em produção.
## Compatibilidade
Hash legado f23a5492cf55fd69a07c094f73a1dbd1b1b863222110e0f3d753f3998d82d61f mantido. Replay original de 7 amostras idêntico byte a byte (SHA-256 43b4df20850ba6572215058891eb73bd6790a07d90fdf8ed74d77bfbb89086f8). Diário real sintético criado com wheel 0.2.0 reaberto com 0.3.0a1, check normal. Replay CLI dos novos perfis igual aos registros decodificados da execução embutida (progressivo 8, transação 6 registros). Não demonstra compatibilidade universal; novos perfis exigem instância e diário distintos.
## Pendências
1. Review humano do ADR/patch, calibrar freshness por métrica, validar semântica do consumidor em status insuficiente.
2. EXP-003: integração local E2E de transação e canal usando dois perfis, relógio, agregação controlada, métricas reais de amplificação de retry e ocupação de fila/worker; medir qualidade de evidência, lead, falsos positivos e memória/latência. Separar regra de negócio de recusa técnica.
3. Ensaios concorrentes/volume, calibração e validação independentes, avaliação de integração OTel; não comprovados nesta rodada.
4. Reconciliação da versão AI Studio e evidência original de 30s permanece pendente. Não fechar issues ou mudar PM-001.
## Parecer
PASS de regressão/testes/empacotamento/replay para candidato local em escopo sintético. Correções dos dois achados demonstradas nos casos testados. Prontidão produtiva e publicação permanecem abertas.
