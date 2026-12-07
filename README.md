# KRSogaard/runehold-platform

Public repo on Kasper's personal GitHub account: GitHub lets workflows in product orgs call a reusable workflow from another account only if its repo is public. It holds no secrets.

The shared CI/CD every Runehold product uses, so a fix here reaches all products at once.

- **Reusable GitHub workflow:** build images on the in-cluster runners and BuildKit, push them to ghcr.io, run the database migration Job, and deploy.
- **Render script:** stamps the new image tags (and a config hash) into the product's plain YAML in `infrastructure/k8s/apps`, ready for `kubectl apply`. Extracted from AgentParley's `render-apps.sh`.
- **Cluster add-ons** shared by all products: ingress-nginx, cert-manager, the Infisical operator, ARC (GitHub runners) and BuildKit.

## Product contract
- Everything a product runs sits in its own namespace: apps, its Redis, its secrets and its runner set. Its data lives in its own database, with its own login, inside the shared PostgreSQL server (namespace `data`).
- Its runner's service account may only change its own namespace. No kubeconfig is stored in GitHub.
- Every workload carries the node pool setting `runehold.ai/pool`: `shared` for the shared workers, or the product's name for its own tainted Hetzner node. Moving a product to dedicated hardware means changing that one value.
