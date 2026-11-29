# RAHBAR Kubernetes Deployment Guide (Part F)

All manifests in `k8s/` deploy RAHBAR + its RAGOps Jobs onto a fresh Minikube cluster.

## 1. Prerequisites
- Docker, Minikube, `kubectl`
- Ollama running on the host with `OLLAMA_HOST=0.0.0.0` and `nomic-embed-text` + `qwen2.5:3b` pulled.

## 2. Start Minikube & Build/Load Images
```bash
minikube start --driver=docker --cni=calico --memory=4096 --cpus=2
minikube addons enable ingress
minikube addons enable metrics-server

docker build -t rahbar-api:dev ./api
docker build -t rahbar-indexer:dev ./indexer
docker build -t rahbar-eval:dev -f eval/Dockerfile .
docker build -t rahbar-ui:dev ./ui

minikube image load rahbar-api:dev
minikube image load rahbar-indexer:dev
minikube image load rahbar-eval:dev
minikube image load rahbar-ui:dev
```

## 3. Apply Base Manifests
```bash
kubectl apply -k k8s/overlays/dev
kubectl rollout status statefulset/chroma -n rahbar --timeout=180s
kubectl rollout status deployment/redis -n rahbar --timeout=120s
kubectl rollout status deployment/api -n rahbar --timeout=180s
kubectl rollout status deployment/ui -n rahbar --timeout=120s
```

## 4. Populate Corpus PVC & Run Ingestion Job (Part F2)
```bash
# Copy corpus documents into the shared PVC (/data/corpus)
# Then run the ingestion Job (sole writer to Chroma):
kubectl delete job indexer -n rahbar --ignore-not-found
kubectl apply -f k8s/base/indexer-job.yaml
kubectl wait --for=condition=complete job/indexer -n rahbar --timeout=300s
kubectl logs job/indexer -n rahbar
```

## 5. Run Evaluation + Release Gate Job (Part F2)
```bash
kubectl delete job rahbar-eval -n rahbar --ignore-not-found
kubectl apply -f k8s/eval-job.yaml
kubectl wait --for=condition=complete job/rahbar-eval -n rahbar --timeout=600s
kubectl logs job/rahbar-eval -n rahbar
```

## 6. Controlled Release & Rollback (Part F3)
```bash
# Update live Deployment with maxUnavailable: 0
kubectl set env deployment/api CHROMA_COLLECTION=rahbar_c250 -n rahbar
kubectl rollout status deployment/api -n rahbar

# Roll back a bad release
kubectl rollout undo deployment/api -n rahbar
kubectl rollout status deployment/api -n rahbar
```

## 7. Observability (Part F4)
```bash
# Trace records on stdout
kubectl logs deployment/api -n rahbar --tail=20

# Prometheus metrics via port-forward
kubectl port-forward svc/api 8000:8000 -n rahbar
curl http://localhost:8000/metrics
```
