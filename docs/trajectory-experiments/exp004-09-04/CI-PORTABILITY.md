# EXP-004.09.04 — correção de portabilidade CI / PR #27

## Incidente
HEAD anterior: 4a1d40661ded3ed2aa2774e10afe57133ba5e02f.
Runs Independent SDK validation: push 49863068206 e pull_request 49863117418.
Windows Python 3.11 e 3.12 falharam ambos os runs (jobs 153652795339, 153652795287, 153652972426, 153652972342). Linux 3.10/3.11/3.12 e Windows 3.10 passaram. Os outros três workflows da PR passaram. Cada job com falha reportou 1 failed, 326 passed, 48 subtests passed.
Falha no cleanup de WatermarkTests.test_tamper_detected: PermissionError [WinError 32] ao remover journal.sqlite; demais 7 casos passaram. O bloco with sqlite3.connect(...) gerencia a transação, mas não garante fechar o handle. Linux pode remover arquivo aberto; Windows pode impedir a remoção.

## Correção isolada
- Original test_watermark.py e freeze.sha256 preservados byte a byte; nenhum arquivo de evidência, diagnóstico, SDK, política ou lógica de journal alterado.
- Novo test_watermark_portable.py herda os sete testes intactos e substitui somente a fixture de adulteração por conexão fechada explicitamente com contextlib.closing, commit mediante context manager interno, mesma mutação e mesmo assert de journal_digest. Remoção explícita do arquivo ao final reforça o gate de liberação do handle.
- Auditoria usa variante portátil em todos os ambientes, verifica seu hash separado ci-portability.sha256 e continua verificando os hashes originais, replay byte a byte e diagnóstico. Sem skip, ignore_cleanup_errors, retries de limpeza, redução de matriz ou mudança de expectativas.
- Teste local: 8/8 aprovados no Linux, freeze, evidência e diagnóstico intactos. Confirmação multiplataforma depende da nova matriz remota.

## Não confundir com bloqueio operacional
A correção de cleanup não altera os 71/112 vereditos afetados pela espera de 5s, nem os 6 rebaixamentos críticos observados. EXP-004.09.04.A continua P0 antes de .09.05.
Referência de comportamento: https://docs.python.org/3/library/sqlite3.html#how-to-use-the-connection-context-manager
