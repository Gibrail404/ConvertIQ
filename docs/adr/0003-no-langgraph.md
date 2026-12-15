# ADR 0003: LangGraph is not used for fix generation and verification

Status: accepted (Phase 5). Revisit only if one of the triggers below becomes true.

## Question
MASTER_PLAN §4.3 allows LangGraph in Phase 5 only with a written reason. Does the verification workflow need it?

## What the workflow actually is
1. Draft: deterministic functions for titles, meta, canonical, structured data. One checked model call (with at most one correction) for descriptions.
2. A person edits, approves and applies the change in their store. This can take days.
3. Verify: fetch one page, parse it, compare with the proposed value, store a row.

## Decision
Not used. The long wait in step 2 is a status column on the `fixes` table (`draft, approved, applied, verified, failed`), and each step is a short, independent request. State that must survive a restart is already in Postgres, and re-running a step is safe (drafting is idempotent per page and kind; verifying only appends a row). The Postgres job queue already gives leases, retries and dead jobs.

LangGraph would add a dependency and a second persistence layer to model a graph with one human pause that a status field already models. Fewer moving parts is better for a project run by one person.

## Triggers to revisit
- A workflow with real branching that must resume mid-way after a restart (for example an agent that plans several fixes, waits for approval on each, and re-plans from the outcomes).
- Several model calls whose intermediate state is too large or too slow to recompute.

Neither exists today. If one does, write the new ADR first and show the state that would be lost without it.
