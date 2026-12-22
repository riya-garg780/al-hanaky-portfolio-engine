#!/usr/bin/env bash
# Builds and starts the whole platform with Docker Compose, then reports status.
# Output is also written to start.log so failures can be shared.
cd "$(dirname "$0")/.." || exit 1
exec > >(tee start.log) 2>&1

echo "== Waiting for Docker"
for i in $(seq 1 60); do docker info >/dev/null 2>&1 && break; sleep 2; done
if ! docker info >/dev/null 2>&1; then echo "ERROR: Docker is not running in this environment."; exit 1; fi

[ -f .env ] || cp .env.demo .env

echo "== Building images (first time: 5-10 minutes)"
if ! docker compose build; then echo; echo "ERROR: image build failed — see the lines above."; exit 1; fi

echo "== Starting services"
docker compose up -d
echo "== Waiting for the web app on port 3000"
for i in $(seq 1 90); do
  code=$(curl -s -o /dev/null -w '%{http_code}' http://localhost:3000/login || true)
  [ "$code" = "200" ] && break; sleep 2
done
docker compose ps -a
if [ "$code" = "200" ]; then
  api=$(curl -s http://localhost:3000/api/auth/me -o /dev/null -w '%{http_code}')
  echo; echo "OK: web app is up on port 3000 (API answered $api; 401 means it is reachable and needs sign-in)."
  echo "In Codespaces: open the Ports tab and click the globe next to port 3000."
else
  echo; echo "ERROR: web app did not start. Recent logs:"; docker compose logs --tail=40 migrate api web
fi
