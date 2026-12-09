# Shared cluster pieces

Applied by hand with `kubectl apply -f <folder>` until the platform workflow deploys them. Secrets are
never in this repo; each file says which Secret it expects and where it comes from.

| Folder | What | Namespace |
| --- | --- | --- |
| `data/` | Shared PostgreSQL 18 server `runehold-db` (CloudNativePG), one database and login per product | `data` |
| `infisical/` | Infisical (secrets for every product), VPN-only at https://infisical.runehold.ai, uses the `infisical` database on `runehold-db` | `infisical` |
| `headlamp/` | Headlamp, read-only web overview of the cluster, VPN-only at https://headlamp.runehold.ai | `headlamp` |
| `internal/` | Runehold Ledger: live cluster view plus the inventory of accounts and keys (data from the private infrastructure repo), VPN-only at https://internal.runehold.ai; deploy with `internal/deploy.sh` | `internal` |
| `private-access/` | How VPN-only `*.runehold.ai` pages work (DNS-01 certificates, VPN allowlist), plus Grafana's address | various |

## Shared PostgreSQL (`data/`)

- One instance on worker-1 (`runehold.ai/pool: shared`), 20 GiB Hetzner volume, PostgreSQL 18 with the standard
  extensions (pgvector included).
- **Backups:** continuous WAL archiving plus a nightly base backup (03:30 UTC) of the whole server to
  `s3://runehold-db-backups-970652200122/cnpg` (Runehold's management AWS account, us-east-1), kept 30 days.
  Restore to any minute in that window. Each product additionally exports its own database to its own bucket
  (see below).
- **Who can connect:** namespaces labelled `runehold.ai/db-client: "true"`, and the admin VPN
  (runehold-infrastructure/vpn). Nothing is exposed outside the cluster.
- **Database access is not open to every login:** `CONNECT` is revoked from PUBLIC on every database (8 Dec 2026), so
  a product's login can open only its own database. A new database needs the same by hand:
  `REVOKE CONNECT ON DATABASE <db> FROM PUBLIC; GRANT CONNECT ON DATABASE <db> TO cnpg_metrics_exporter;` (the second
  keeps the Grafana database charts working).
- Address inside the cluster: `runehold-db-rw.data.svc:5432`, TLS required. The CA is in Secret `runehold-db-ca`
  (`ca.crt`) for clients that verify (`sslmode=verify-full`).

### Giving a product its database

1. Password Secret in `data` (generated on the cluster, never written down elsewhere):

       kubectl -n data create secret generic <product>-db --type=kubernetes.io/basic-auth \
         --from-literal=username=<product> --from-literal=password="$(openssl rand -hex 24)"
       kubectl -n data label secret <product>-db cnpg.io/reload=true

2. Add the login to `managed.roles` in `data/20-cluster.yaml` and a `Database` in `data/30-databases.yaml`
   (copy the `infisical` entries), then apply both.
3. Label the product's namespace `runehold.ai/db-client=true`.
4. Hand the product its connection string (through Infisical once it is in use; until then a Secret in the
   product's namespace).
5. The product adds a nightly `pg_dump` CronJob of its own database to its own AWS account's bucket, so its data can
   leave with it.

### Moving an existing product database in

Done from the product's own repo, because its deploy workflow writes the database address and password:
`pg_dump` from the old server, `pg_restore` into the new database, switch the app's connection string in the
same change, then remove the old CloudNativePG cluster after a week. Expect a few minutes of downtime.

## Infisical (`infisical/`)

- Version pinned in `20-infisical.yaml`. Its own Redis (no persistence).
- **Private:** https://infisical.runehold.ai opens only on the admin VPN (`../private-access/README.md`), which matters
  because the first account to sign up becomes the instance admin. Fallback without DNS: a tunnel,
  `ssh -i ~/.ssh/runehold_hetzner -N -L 9876:<Service IP>:8080 root@10.20.0.2` (`kubectl -n infisical get svc
  infisical`), but sign-in then needs SITE_URL set back to `http://localhost:9876`.
- Root keys `ENCRYPTION_KEY` and `AUTH_SECRET` are in Secret `infisical-secrets`. **Losing `ENCRYPTION_KEY` loses
  every secret stored in Infisical**, and the database backups are useless without it, so a copy lives in
  Kasper's Proton Pass.
- Email (invites, password reset) is not configured yet; signup is invite-only after the first admin.

## Headlamp (`headlamp/`)

https://headlamp.runehold.ai on the admin VPN. Sign in with the read-only token from Secret `headlamp/viewer-token`
(a copy is in Kasper's Proton Pass). It shows every node, namespace, pod, log and event, but cannot change anything or
read Secrets. A token with more rights can be added later as a second ServiceAccount.
