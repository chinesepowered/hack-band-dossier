# Run

Build and start the service in one command:

```sh
docker build -t dossier-service stage-1 && docker run --rm -p 8080:8080 -e PORT=8080 dossier-service
```

For research, supply `NIMBLE_API_KEY` and optionally `NIMBLE_BASE_URL` to `docker run`.
The service defaults to port 8080 and exposes its health endpoint at `/health`.
