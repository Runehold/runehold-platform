# VPN-only web pages (`*.runehold.ai` on a private address)

Admin pages get a normal `https://<name>.runehold.ai` address that only opens on the admin VPN:

- **DNS:** the name points at `10.20.0.4`, the private-network address of the Hetzner load balancer in front of
  ingress-nginx (records in `runehold-infrastructure/cloudflare/runehold-ai.tf`, DNS only, not proxied). Off the VPN
  that address is unreachable.
- **Allowlist:** each Ingress carries `nginx.ingress.kubernetes.io/whitelist-source-range: 10.20.0.2/32`. VPN traffic is
  masqueraded by the VPN server (cp-1, 10.20.0.2) before it reaches the load balancer, and the load balancer passes the
  client address on by proxy protocol, so VPN visitors arrive as `10.20.0.2`. Anyone reaching the public load balancer
  address with a forged Host header is refused (403).
- **Certificates:** Let's Encrypt cannot reach a private address, so these use the DNS-01 issuer `letsencrypt-dns`
  (`10-cluster-issuer.yaml`), which proves ownership with a temporary TXT record. It needs Secret
  `cert-manager/cloudflare-dns-runehold` (key `api-token`): a Cloudflare API token limited to Zone DNS Edit and Zone
  Read on runehold.ai, created by Kasper and piped straight into the cluster.

| Page | Address | Folder |
| --- | --- | --- |
| Headlamp (cluster overview, read-only) | https://headlamp.runehold.ai | `../headlamp/` |
| Grafana (charts; AgentParley's monitoring stack) | https://grafana.runehold.ai | `20-grafana-ingress.yaml` |
| Infisical | https://infisical.runehold.ai | `../infisical/30-ingress.yaml` |
| Runehold Ledger (cluster, accounts, keys) | https://internal.runehold.ai | `../internal/` |

Adding a page: a DNS record to `10.20.0.4` in Terraform, then an Ingress copying the annotations above.
