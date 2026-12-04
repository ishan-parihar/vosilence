# Transients — the lifecycle register for dated plans and audits

One row per dated file under `docs/plans/` and `docs/audit/`. A row is added by
`genome tadopt <path>`, never by hand — the gate reads this table, so a row that
drifts from it is a row that lies.

| path | status | consolidation_target | evidence | adopted |
|---|---|---|---|---|

| `docs/plans/remaining-gaps-2026-11-25.md` | open | — | — | 2026-11-25T03:53 |
| `docs/plans/2026-11-24-agentic-resolve-upgrade.md` | open | — | — | 2026-11-25T03:54 |
| `docs/audit/2026-11-25-feature-gaps.md` | open | — | — | 2026-12-04T23:34 |
| `docs/audit/2026-11-25-redundancy-cleanup.md` | open | — | — | 2026-12-04T23:34 |
| `docs/plans/architecture-gaps-2026-11-25.md` | open | — | — | 2026-12-04T23:34 |
| `docs/plans/audit-evidence-2026-11-25.md` | open | — | — | 2026-12-04T23:34 |
