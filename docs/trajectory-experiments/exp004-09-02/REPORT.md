# EXP-004.09.02 — Resultado experimental
Data: 2026-12-16. Base main 839f8cf492ee045d5830d79eea8f98296956e367. Freeze pré-execução 9fca216c75620c3dece91df255fd498507a54876.
## Resultados
- 9 testes unitários aprovados (com subcasos); 234 testes de regressão Trajectory SDK e 2 testes do novo wrapper local via unittest.
- Seed DES 106, sete cenários, 112 janelas por perfil, 224 registros. 8400 transações concluídas por perfil; controles alimentados pela mesma população.
- FINE: 91 janelas não vazias com P95/P99 exatos, 21 vazias sem percentil; 82 COMPLETE, 30 PARTIAL; 112/112 avaliações temporais idênticas ao Gauge de referência.
- COARSE: 91 janelas não vazias com P95/P99 intervalares, 21 vazias; 112 PARTIAL; nenhuma projeção de P95 escalar; 112 diferenças na avaliação completa, 69 mudanças de veredito: 56 NOMINAL, 7 RECOVERED e 6 RECOVERY_IN_PROGRESS passaram a UNKNOWN. Os 13 CRITICAL e 30 UNKNOWN foram preservados. Não implica que todos os estados críticos futuros serão preservados.
- Os 182 pares não vazios de intervalos P95/P99 (91 por perfil) contiveram seus respectivos valores de referência; 0 rejeições legítimas, 0 falhas nos gates predefinidos.
- A perda de resolução foi tratada explicitamente; não retunamos o SDK nem promovemos limiar ou interpolação a dado exato. Perfis têm 2501 vs 13 limites; o primeiro é controle de resolução, não escolha de produção. Esta fase não mede overhead, antecedência ou custo de armazenamento.
## Limitações e decisão
Lattice inteiro de ms é premissa do simulador, não garantia de instrumentação real. Shards disjuntos são premissa de origem; nenhum ID transacional é dimensão de métrica. Sum validado apenas quanto à possibilidade pelos buckets; min/max não suportados. Fonte lógica, relógio virtual, DELTA sidecar, sem autenticação, Collector ou persistência de quarentena. Nenhum P99 é consumido pelo motor. SDK/políticas/Defensive SDK não alterados. Status local PASS limitado ao protocolo; CI remoto separado.
## Próxima etapa
EXP-004.09.03 — temporality cumulativa e conversão segura para DELTA, identificação de resets, continuidade e ausência de inventar deltas. Antes de produção, definir contrato de resolução e quantização por instrumento; investigar uso de intervalos em uma proposta separada, sem mudar limiares agora.
