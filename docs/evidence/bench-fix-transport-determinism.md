# BENCH-FIX — Determinismo experimental e integridade do transporte

Data: 2026-12-18. Base main: `5c451f3d67ba67054f12804108597d82fb8b26e3`. Incidente observado no head da PR #47 `946571aa04c1efcc4161072ce10984008c64cd95`. Entrega independente do SDK/PEF-003.B; não modifica o mecanismo de admissão, persistência ou decisão do produto.

## 1. Evidência original e hipótese causal

[CI anterior da PR #47](https://github.com/creusiobd/arkhe-benchmark-lab/actions/runs/50310679240), [main](https://github.com/creusiobd/arkhe-benchmark-lab/actions/runs/50303100476), [CI com falha](https://github.com/creusiobd/arkhe-benchmark-lab/actions/runs/50319029209). A [evidência do incidente](https://github.com/creusiobd/arkhe-benchmark-lab/actions/runs/50319029209/artifacts/17238435802) contém 355 registros com cadeia íntegra, último evento INCONCLUSIVE, sem manifesto SEALED. Round 3/seed 40203: 4025 admissões/terminais, 3948 aprovações, 58 erros finite_buffer_full, 19 gateway_timeout_504; cliente: 3948 HTTP 200, 58 HTTP 503, 17 HTTP 504, dois transport_unknown correlacionados por digest (ordinais 2956/2962, 4262,463/4186,946 ms). Observer timeout 4 s, gateway 1,5 s. Zero pendências no servidor. Três divergências reproduzidas pelo reconciliador original. Não imputar os dois 504 como respostas efetivamente recebidas. Os runs anteriores da mesma semente tiveram 2365 e 2475 admissões; seus hashes e tempos de exposição diferem.

Um risco estrutural observado no código: serialização, append e fsync síncronos do journal de benchmark eram executados no mesmo event loop que possui as tarefas HTTP do gerador. Uma pausa de armazenamento pode impedir progresso de coleta; não há evidência suficiente para atribuir especificamente a esse risco os dois timeouts históricos. O diagnóstico de falha física permanece INCONCLUSIVO. Outro risco: a semente fixa determina os gaps/payloads planejados, não a quantidade de ofertas quando o horizonte depende do alerta, nem o pacing realizado.

## 2. Correções (não relaxam o gate)

- Enquanto o produtor está ativo, gravar eventos sequencialmente por worker thread com confirmação aguardada antes de seguir. Preservar append, fsync, ordenação, hashes, falha de storage e cancelamento. Após pedido de cancelamento, esperar a escrita em curso antes de novas escritas; não proclamar RECONCILED quando cancelado no DRAINING. Não há fila assíncrona de evidência nem alteração no formato histórico.
- `ManagedLoad(..., planned_offers=N)`, 1..10000: modalidade diagnóstica opt-in. Registrar digest planejado antes de executar, emitir no máximo N ofertas, manter tentativa/retry e stop/drain existentes, e regenerar independentemente o hash a partir de seed/TPS/N na reconciliação. Coorte interrompida ou hash divergente = falha; transporte desconhecido permanece falha. O plano é de ofertas (não de tentativas de retry); não assegura latências, pacing, fase de admissão, desfechos, igualdade física ou comparabilidade científica entre runtimes. Se a regeneração em outro runtime for diferente, não aceitar como comparável.
- Métricas de produção diagnóstica: máximo atraso do wait de pacing (inclui scheduler/overhead, não mede isoladamente event loop lag), máximo intervalo observado de resposta, horário relativo de início das tentativas com perda, contagem de respostas recebidas além do timeout do observador. Não aumentamos a espera de 4 s, não alteramos deadline do gateway, nem regras de retry, dreno ou códigos de erro.
- A modalidade estatística original continua externamente interrompida pelo alerta/limite definido em `decision-replay-v1`. Tornar fixo o seu horizonte alteraria a pergunta experimental; isso exige pré-registro separado, não é uma correção tácita do gate. A coorte fixa é testável via API para diagnóstico isolado, não autoriza chamar uma instância externa ou real.

## 3. Prova local

Linux CPython 3.12.16, httpx 0.28.1, numpy 2.3.5, scipy 1.17.0. Doze arquivos de base obtidos pela PR congelada, verificados por Git blob SHA-1; alterações de benchmark também existentes na main como base idêntica antes da mudança. Testes com ambiente limpo e loopback local, sem iniciar app/atuadores/Docker ou chamar serviço externo. Não é prova de isolamento OS DG-004.01.

```bash
PYTHONPATH=. python -m unittest tests.test_bench_fix tests.test_benchmark_reset_contract tests.test_benchmark_transport_observer tests.test_experiment_evidence -v
```

Resultado final: **36/36 PASS** (29 testes anteriores e sete novos; 9,757 s da suíte, não medida do benchmark).

- Duas execuções de 12 ofertas com diferentes atrasos de resposta: mesma população/ordem/payload e hash, ambas reconciliadas.
- Interrupção antes de N ofertas e hash forjado impedem reconciliação. Limites inválidos rejeitados.
- Falha original 4025/77/2 reproduzida pela função de reconciliação. Em TCP loopback real, resultado 504 decidido antes da entrega atrasada em 4,15 s: observador de 4 s registra unknown (digest corresponde ao erro do servidor), retry distinto entrega 200; três divergências permanecem.
- Escritor artificialmente bloqueado enquanto HTTP 504 e retry 200 são entregues no loop de carga; thread separada e confirmação durável, sem mascarar erros. Cancelamento durante escrita aguarda conclusão e preserva a cadeia; cancelamento durante DRAINING impede RECONCILED e ainda coleta evidência.
- Regeneração offline dos hashes históricos da PR #47 das três ofertas (2330/4542/3948, seeds 40201/40202/40203) coincide exatamente com hashes gravados no artefato original. Isso demonstra compatibilidade do gerador de planos com os prefixos históricos, não replay do tráfego real.
- Preservados testes de falha de reset, perda persistente de transporte, fsync, evidência falsa, decisões e selo.

## 4. Gate seguinte e limite

A implementação mitiga uma fonte real de interferência e disponibiliza coortes fixas para diagnóstico, mas não prova a causa física do timeout anterior nem a capacidade do ambiente Docker real. Não repetir a execução antiga para procurar verde. Publicar um candidato de correção separado, validar o novo commit uma vez no CI original, investigar nova falha a partir da telemetria nova. A hipótese de atraso específico, overhead de instrumentação, determinismo físico e DG-004.01 permanecem pendentes. PR #47 não deve ser merged automaticamente. O gate de reconciliação permanece fail-closed.
