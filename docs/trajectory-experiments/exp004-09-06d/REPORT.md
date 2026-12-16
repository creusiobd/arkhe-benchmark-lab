# EXP-004.09.06.D — continuity foundation result

Base: corrected C commit 2b51d1f3f9792fea89494a9f3d9bfdecc5797880. D is a laboratory-only command bridge over the unchanged bounded v3 journal. Separate logical segment ledger with durable intent, exact receipt, chained digest and checkpoint; no new motor. Single trusted owner, finite synthetic fixture, no external API. Checkpoints bind state, not serialize SDK internals.

## Evidence

Full deterministic replay of C progressive archived input (not a fresh physical 60s experiment). 16 windows, 617 commands, 26 logical segments of 24 commands (25 complete checkpoints, last segment partial). Every original offer and seal receipt matches C. All 25 checkpoints match independent uninterrupted replay including pending packets and historical loss. Final exact catalog and journal anchors, frame/envelope digests match anchored reopen. 408 offers = 204 accepted + 204 rejected; 204 accepted = 192 forwarded + 12 expired. Six upstream loss markers retained; 12 degraded windows, four critical verdicts, no healthy/recovery verdict under degraded visibility. Last loss end remains 100 virtual seconds at final window 160.

| Stop point | Command | Stage | Outcome |
|---|---|---|---|
| 24 | offer | after durable intent | resumed exactly once in journal |
| 49 | offer | after journal commit | existing receipt recovered |
| 106 | outer_loss | after durable intent | loss marker persisted and resumed |
| 107 | outer_loss | after journal commit | existing loss receipt recovered |

Controlled exceptions/close and reopen, not OS kill or power-loss testing. Two SQLite stores are not a distributed atomic transaction: the one durable pending intent and idempotent journal request ID allow reconciliation. No catalog receipt released before commit. No external retry/ACK contract; a caller retrying a command after losing its response may submit a new command. External loss prior to durable intent is not covered. External expected anchor must be retained independently; it pins a known prefix, not a time-based expiry or the newest unknown suffix (clarification of protocol wording). Coordinated rollback before an unpinned latest checkpoint cannot be detected.

Observed file sizes: catalog 6,893,568 bytes + original journal 6,795,264 bytes; 13,688,832 bytes combined. Catalog duplicates command/receipt evidence intentionally. It is not a space optimization, nor is segment size a byte/RSS bound. No historical segments were deleted and no SDK state was reset. Physical rotation and 5/15/60-minute sustained load are NOT VERIFIED.

## Verification
234 trajectory tests PASS, three targeted lifecycle audits PASS (1.058s). Audits verify original freeze, archive summary, two-window fresh fault replay, wrong anchor, missing peer, tampering, truncation, unexpected advancement and malformed pending command fail closed. Full 16-window experiment independently replayed before archive generation. Windows CI pending.

From repository root with dependencies:
```sh
python docs/trajectory-experiments/exp004-09-06d/run_continuity.py --output /tmp/arkhe-06d
python -m unittest discover -s tests/audit -p test_lifecycle_continuity.py -q
```

Next gate: versioned SDK state export/import and semantic parity across physical segment boundaries, retention/compaction with independently pinned checkpoint, crash/retry protocol for actual ingress and lifecycle ownership. Only after that run longer constant-rate benchmarks and validate recovery beyond the configured historical horizon. No production readiness or physical deadline claim.
