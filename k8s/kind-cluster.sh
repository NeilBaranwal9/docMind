#!/usr/bin/env bash
set -euo pipefail

CLUSTER_NAME="${KIND_CLUSTER_NAME:-docmind}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "==> Checking prerequisites (kind, kubectl, docker)..."
command -v kind >/dev/null
command -v kubectl >/dev/null
command -v docker >/dev/null

echo "==> Creating kind cluster '${CLUSTER_NAME}' (if absent)..."
if ! kind get clusters | grep -qx "${CLUSTER_NAME}"; then
  kind create cluster --name "${CLUSTER_NAME}"
fi

echo "==> Building local Docker images..."
docker build -t docmind-rag-worker:latest "${REPO_ROOT}/rag-worker"
docker build -t docmind-gateway:latest "${REPO_ROOT}/gateway"
docker build -t docmind-web:latest "${REPO_ROOT}/web"

echo "==> Loading images into kind cluster '${CLUSTER_NAME}'..."
kind load docker-image docmind-rag-worker:latest --name "${CLUSTER_NAME}"
kind load docker-image docmind-gateway:latest --name "${CLUSTER_NAME}"
kind load docker-image docmind-web:latest --name "${CLUSTER_NAME}"

echo "==> Creating namespace and SQL migrations ConfigMap..."
kubectl apply -f "${REPO_ROOT}/k8s/namespace.yaml"
kubectl -n docmind create configmap docmind-pg-migrations \
  --from-file=001_schema.sql="${REPO_ROOT}/db/migrations/001_schema.sql" \
  --from-file=002_rls_policies.sql="${REPO_ROOT}/db/migrations/002_rls_policies.sql" \
  --from-file=003_hybrid_search_fn.sql="${REPO_ROOT}/db/migrations/003_hybrid_search_fn.sql" \
  --dry-run=client -o yaml | kubectl apply -f -

if [[ -f "${REPO_ROOT}/k8s/secrets.yaml" ]]; then
  echo "==> Applying k8s/secrets.yaml..."
  kubectl apply -f "${REPO_ROOT}/k8s/secrets.yaml"
else
  echo "WARN: k8s/secrets.yaml not found; copy k8s/secrets.example.yaml and fill real secrets first."
  exit 1
fi

echo "==> Applying DocMind manifests..."
kubectl apply -f "${REPO_ROOT}/k8s/configmap.yaml"
kubectl apply -f "${REPO_ROOT}/k8s/postgres-statefulset.yaml"
kubectl apply -f "${REPO_ROOT}/k8s/redis-deployment.yaml"
kubectl apply -f "${REPO_ROOT}/k8s/rag-worker-deployment.yaml"
kubectl apply -f "${REPO_ROOT}/k8s/rag-worker-hpa.yaml"
kubectl apply -f "${REPO_ROOT}/k8s/gateway-deployment.yaml"
kubectl apply -f "${REPO_ROOT}/k8s/gateway-hpa.yaml"
kubectl apply -f "${REPO_ROOT}/k8s/web-deployment.yaml"
kubectl apply -f "${REPO_ROOT}/k8s/ingress.yaml"

echo "==> Waiting for rollouts..."
kubectl -n docmind rollout status statefulset/postgres --timeout=180s
kubectl -n docmind rollout status deployment/redis --timeout=120s
kubectl -n docmind rollout status deployment/rag-worker --timeout=240s
kubectl -n docmind rollout status deployment/gateway --timeout=120s
kubectl -n docmind rollout status deployment/web --timeout=120s

echo "==> Smoke check..."
kubectl -n docmind get pods,svc,hpa,ingress
kubectl -n docmind exec deploy/gateway -- wget -qO- http://127.0.0.1:8080/health
echo ""
echo "DocMind deployed cleanly to kind cluster '${CLUSTER_NAME}'."
