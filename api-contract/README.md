# API Contracts

HTTP contracts for the read-only local viewer. Studio endpoints are documented in [studio/README.md](studio/README.md).

| Module | Endpoints | Status |
| --- | ---: | --- |
| [Studio](studio/README.md) | 7 GET endpoints | Active |

Base URL is the same origin as the viewer (`http://127.0.0.1:8765` by default). Responses are JSON in UTF-8. Errors use `{"error":"message"}`. This local viewer has no authentication; it binds to localhost by default.
