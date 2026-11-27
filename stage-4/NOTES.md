# Stage 4 requirements checklist (Stages 1–3 remain binding)

| Requirement | Location | Verification |
|---|---|---|
| Container build, allowed Python image, WebRouter installed, bind `0.0.0.0:$PORT` | Dockerfile, requirements.txt, app.py, RUN.md | Docker build, health request, onsen-check |
| Health, reset fixture, frozen monotonic clock, clock endpoint | app.py | HTTP checks and onsen-check |
| Password-hashed signup/login, fixture users, bearer auth and error conventions | app.py | HTTP checks and onsen-check |
| Domain normalization and validation; six exact dossier fields | app.py | HTTP checks and onsen-check |
| Idempotency parsing, key scope/replay ordering, concurrent requests | app.py | HTTP checks and onsen-check |
| Dossier create/read/refresh/list/search and background build state | app.py | HTTP checks and onsen-check |
| WebRouter-only Nimble calls, exact-domain search, cost cap/accounting, provider-fault behavior | research.py | Mock call log and onsen-check |
| Evidence excerpts are verbatim prose sentences and only support values under Appendix A | research.py | Offline corpus checks and onsen-check |
| Atomic export/import preserving state and completed idempotency responses; build isolation | app.py | HTTP export/import tests and onsen-check |
| Unknown JSON/query fields ignored; response JSON content type/timestamps; no 5xx | app.py | HTTP checks and onsen-check |
| Live Nimble patience and ≤300s completion | research.py | Code inspection, live behavior where available |
| Candidate per supported excerpt/page; research citation URLs gathered even for invalid claims | research.py | Parser cases, mock logs, checker |
| Kind fallback and published-time RFC3339 metadata; browser-visible text | research.py | Metadata parser cases and checker |
| Exact candidate ranking, status, selected citations and stage-1 import reconstruction | app.py, research.py | Deterministic unit scenarios and checker |
| `/`, dossier, evidence, contested, signup and login screens with required testids | app.py | Route requests, browser shots and checker |
| Login cookie/current-user/logout and auth-aware actions | app.py | Signup/login/navigation exercise |
| Building poll, latest-read-wins, reload, refresh/research lost-response retry | app.py | Browser behavior tests and checker |
| 375px and desktop usability, focus, contrast, no horizontal overflow | app.py embedded styles | onsen-shot/screenshots |
| Stage-1 economics carry-forward: minimize redundant research while preserving supported accuracy | research.py | Provider call log and spent units |
| Stage-2 handoff: all endpoints, route behavior, data-testid inventory, import contract and visual states from stage-2.md | app.py, research.py | onsen-check 2, direct route/accessibility/viewport tests |
| Stage 3 candidate value dates, page Effective/Published parsing and candidate learned-at continuity | research.py, app.py | API snapshots, temporal parse cases |
| Seven fields including executive title candidates and selection | app.py, research.py | Sample corpus executive views and API checks |
| Initial/change/correction histories and exactly-once feed sequencing | app.py | Builds with repeated values, corrections and concurrency |
| as_of build snapshot lookup and true_at URL version replacement | app.py | Boundary/API temporal tests |
| Stage 1/2 upgrade synthesis and Stage 3 history/feed round-trip | app.py | Export/import compatibility scenarios |
| Durable state after abrupt service restart | app.py | Stop/restart session/token/dossier/feed replay checks |
| Lineage registrant/canonical/first-published parsing, lookalike classification and bounded origin resolution | research.py | Lineage corpus cases, call log and checker |
| Candidate origins, standing-origin corroboration and corroborated_since | research.py, app.py | Repeated-build source-origin checks |
| Investor parser, membership, temporal selection, history/feed and corroboration | research.py, app.py | Investor corpus and API checks |
| Owner-scoped idempotent batch validation, response and shared spend budget | app.py | Batch API/call-log/concurrency tests |
| Provider fault/429 retries and shared budget safety across builds | research.py, app.py | Fault injection, spent units and checker |
| Restart recovery for running builds/batches with persisted reservations and idempotency | app.py | Abrupt restart + batch replay checks |
| Stage 1–3 import/export compatibility and preserved origins/history/feed | app.py | Upgrade fixtures/checker |
| Carry-forward: Stage 2 research cost/evidence gaps and Stage 3 first-ready history, feed/origins gaps | stage 4 implementation | Re-check against Stage 4 checker; report unresolved evidence |
| Stage 4 lineage origins, investors, batch validation/shared budget, provider retries and restart batch recovery | app.py, research.py | Stage 4 mock call logs, API checks and checker |
| Candidate/selected `true_from`, `learned_at`; effective/publication fallback | research.py, app.py | timestamp unit cases and checker |
| Executives CFO/COO/CTO per-title candidates, selection, values and history | research.py, app.py | sample/title conflict tests and checker |
| Build transition history, initial/change/correction classification, same-value no-op | app.py | repeated refresh/no-change/correction cases |
| Feed entries exactly once with monotonic seq and field/title ordering | app.py state | API sequencing and concurrent refresh tests |
| `as_of`, `/values?true_at=&as_of=`, URL page-version replacement semantics | app.py | offset/timestamp/version cases and checker |
| Stage 1/2 import migration and Stage 3 state round-trip including history/feed/builds | app.py | export/import upgrade checker and manual snapshots |
| Persistent atomic state, tokens, clock, idempotency, feed seq across abrupt restart | app.py, Dockerfile | restart integration check |
| Carry-forward Stage 2 findings: reduce redundant research cost, broaden missing evidence searches, resolve contested sources/history contract | research.py, app.py | mock logs, candidate sets, checker |
