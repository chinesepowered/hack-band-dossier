# Stage 2 requirements checklist (Stage 1 contracts remain binding)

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
