# Stage 1 requirements checklist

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
