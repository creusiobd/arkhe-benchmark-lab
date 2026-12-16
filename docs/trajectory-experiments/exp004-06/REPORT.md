# ARKHÉ SENTINEL — EXP-004.06 — Validação experimental prospectiva local
**Data:** 16/12/2026 | **Candidato:** Trajectory SDK 0.3.0a5 (sem alterações do SDK) | **Resultado:** PASS local, com ressalvas. Não é validação independente nem de produção.

## Rastreabilidade
- Checkpoint de código/contratos/testes EXP-001 a 004.05: 4758cdef549c5dbcc3f95fc2995f97c3ddbc7593 (44 arquivos).
- Protocolo, harness, simulador, configurações e hashes committed ANTES dos resultados: e7c5dabd3572d55fa7daa36f35405deeb284d1c7.
- Política congelada 4bcba905d52fabf89c2cd93d821d21ad6148a1be8bfe6155a1a3092aa9f7bfb0; config 02dcd9e67cf6c04fcd9fd66250e6b703bc761f4d46fe43d9c3a9ef55fc60a21f. Referência autoritativa para config: proof.json (hash completo).
- Wheel SHA-256 ba39a2a330fdcb852ca7668d2a2632275e756ec202722174341576c53296ae68; 19 arquivos do pacote instalado idênticos byte a byte ao wheel. Primeiro comando com Python -I não importou o simulador local; nenhuma avaliação executada nessa tentativa. Reexecução sem -I, PYTHONPATH removido, sem mudar harness ou policy. Setup-error.log preservado.

## Resultados
24 execuções DES (seeds novas 101/102/103): 9 degradações sem mascaramento, 12 controles saudáveis e 3 degradações com perda parcial de informação. 8 sondagens dirigidas de contratos (não simulador DES). 32 journals, 483 ingestões + 1 leitura registrada. Dois passes determinísticos iguais (484 registros cada; não contar reruns como novos casos). SHA-256 canônico dos registros 1a4e625bb0462c4ba2abce7e6e2bb5e16d04b9353ea9433e2f07c6e05d326c97. 99/99 critérios automatizados do harness (incluindo 32 reaberturas, 32 integrity_check). 234/234 testes SDK instalado e 12/12 regressão laboratório. Sem mudança de parâmetros.

| Grupo | Detecção confirmada | Recuperação / ressalva |
|---|---|---|
| Progressivo | 50/50/40 s | 110 s |
| Abrupto | 50/50/50 s | 100 s |
| Progressivo sem retries | 50/50/40 s | 110 s; seed101 alerta 10 s depois dos dois baselines |
| Controles saudáveis | 0/12 alertas confirmados | 9/144 janelas UNKNOWN, todas no pico legítimo |
| Progressivo mascarado | 50/50/40 s | 120 s; nenhum RECOVERED em 50–90 s |

8/9 casos não mascarados empataram com os baselines absoluto e estendido; 1/9 atrasou 10 s. Não há demonstração de antecipação superior. A baixa carga do pico legítimo pode impedir evidência suficiente: UNKNOWN não é falso positivo nem confirmação de saúde. Os controles de classificação são sintéticos.

| Sondagem contratual | Evidência |
|---|---|
| Recuperação lenta | DECELERATING observado, RECOVERED aos 90 s |
| Flapping | sem fechamento precoce, RECOVERED aos 100 s |
| Interrupção de demanda | UNKNOWN aos 40/50 s, RECOVERED aos 80 s |
| Perda parcial de telemetria | UNKNOWN aos 40/50 s, RECOVERED aos 80 s |
| Reincidência dentro do horizonte | fechamento aos 50 s; RELAPSE na recuperação aos 70 s, veredito CRITICAL e vínculo ao episódio anterior |
| Reincidência fora do horizonte | novo episódio sem vínculo aos 370 s, CRITICAL |
| Recebimento tardio/conflito | sem RECOVERED aos 41/50 s; fechamento aos 80 s |
| Retenção | UNKNOWN aos 7250 s; fechamento arquivado consultável |

## Custo observado (local, serial)
Ingestão p50 2,69 ms e p95 4,80 ms (483 operações); reabertura p50 40,32 ms e p95 49,87 ms (32 journals); tamanhos SQLite 72–492 KiB. Medições descritivas desta máquina, não throughput, teste de capacidade, SLO ou benchmark real.

## Limites e próximo gate
Não executados: teste real de integração OTel, concorrência entre hosts, throughput sustentado, fault injection de energia, observabilidade de infraestrutura real, validação independente. Não afirmar superioridade temporal nem promover candidato a beta/estável. Prioridade EXP-004.07: integração controlada OTel + stress/limites e diagnóstico de UNKNOWN no pico legítimo, sem tuning retrospectivo da 004.06. Se qualquer política mudar, criar nova versão/ciclo de avaliação. PM-001 adiada; Defensive SDK e Revenue Radar fora de escopo.

## Reprodução
O wheel congelado segue junto das evidências. Criar venv Python 3.12, pip install --no-deps o wheel, entrar no diretório exp004-06, executar com PYTHONPATH vazio: python probe.py. Verificar hashes de arquivos em freeze.sha256; ali o caminho do wheel preserva o layout local original, mas o wheel no GitHub está em evidence/. Descompactar records.jsonl.gz para consultar os envelopes completos. O hash canônico se refere ao array JSON de registros, não ao gzip. Os tempos variam em reexecução.
