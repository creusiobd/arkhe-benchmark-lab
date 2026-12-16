# EXP-004.09.01 — Resultado experimental
Data: 2026-12-16. Baseline main: 290ddd00430fa7ddac11a3474a6c54be4cbcc95f.
Protocolo congelado antes de executar: 1bc26028f69f8017198ec908165255f0ea7da6f7.
## Resultados locais
- 8 arquivos do protocolo verificados por SHA-256.
- 11 testes unitários aprovados, incluindo subcasos de wire, semântica, qualidade, tempo, identidade e isolamento.
- Seed DES 105, sete cenários, 112 janelas: 82 COMPLETE, 30 PARTIAL, 0 REJECTED. 112 comparações idênticas da avaliação temporal completa contra ingestão direta.
- Controle nominal, pico legítimo e queda comercial não geraram CRITICAL. Cenários de degradação preservaram CRITICAL, RECOVERY_IN_PROGRESS e RECOVERED. Não mede ganho de antecedência.
- 234 testes de regressão do Trajectory SDK aprovados via unittest, e 2 testes do novo wrapper de auditoria aprovados localmente. Pytest não estava instalado no ambiente local; matriz CI deverá executar pytest.
- Artefatos: records.jsonl (métricas sintéticas, razões, identidade, hashes, verdictos e paridade), summary.json, logs e manifest. Bytes wire canônicos reconstruíveis de channel-1, t_s e métricas; hashes não autenticam a fonte.
- Resultado local: PASS no protocolo limitado. Não é homologação de produção. CI remoto será evidência separada.
## Limitações
A camada é independente e experimental, chamada em replay; não substitui o endpoint HTTP anterior. Qualidade de admissão não veta sozinha o veredito do domínio nem declara causalidade. Quarentena lógica não é armazenamento durável. Tolerância e suporte seguem políticas congeladas; janela e escopo fixos não generalizam a histogramas, temporality cumulativa nem OTLP binário/Collector. Autenticação, relógio real, watermark, deduplicação, limites operacionais e replay de transporte estão fora do escopo. Não há mudança de versão do SDK, motor, Defensive SDK ou políticas anteriores.
## Próxima etapa
EXP-004.09.02 — histogramas, representação de latência e cálculo de percentis com distribuição e suporte; sem inventar P95 quando a distribuição não permite.
