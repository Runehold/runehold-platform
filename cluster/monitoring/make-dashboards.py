#!/usr/bin/env python3
"""Writes 30-dashboards.yaml: Runehold's Grafana dashboards as one ConfigMap the Grafana sidecar loads.
Edit here and re-run (python3 make-dashboards.py), never the YAML by hand."""
import json, pathlib

PROM = {"type": "prometheus", "uid": "prometheus"}
LOKI = {"type": "loki", "uid": "${loki}"}
NODE = "* on(instance) group_left(nodename) node_uname_info"
ACCESS = ('{namespace="ingress-nginx", container="controller"} |= "] [" | pattern '
          '`<_> - <_> [<_>] "<method> <path> <_>" <status> <_> "<_>" "<_>" <_> <latency> [<upstream>] <_>` '
          '| upstream != "" | upstream != "-"')

_id = 0
def pid():
    global _id; _id += 1; return _id

def ts(title, targets, x, y, w=12, h=8, unit="short", ds=PROM, stack=False, desc=""):
    return {"id": pid(), "type": "timeseries", "title": title, "description": desc, "datasource": ds,
            "gridPos": {"x": x, "y": y, "w": w, "h": h},
            "fieldConfig": {"defaults": {"unit": unit, "custom": {"lineWidth": 2, "fillOpacity": 10,
                            "stacking": {"mode": "normal" if stack else "none"}}}, "overrides": []},
            "options": {"legend": {"displayMode": "table", "placement": "right", "calcs": ["lastNotNull", "max"]},
                        "tooltip": {"mode": "multi", "sort": "desc"}},
            "targets": [dict(t, refId=chr(65 + i), datasource=ds) for i, t in enumerate(targets)]}

def stat(title, expr, x, y, w=4, h=4, unit="short", steps=None, legend="", ds=PROM, desc="", instant=True):
    steps = steps or [{"color": "green", "value": None}]
    return {"id": pid(), "type": "stat", "title": title, "description": desc, "datasource": ds,
            "gridPos": {"x": x, "y": y, "w": w, "h": h},
            "fieldConfig": {"defaults": {"unit": unit, "thresholds": {"mode": "absolute", "steps": steps}}, "overrides": []},
            "options": {"colorMode": "background", "graphMode": "none", "textMode": "value_and_name",
                        "reduceOptions": {"calcs": ["lastNotNull"]}},
            "targets": [{"refId": "A", "expr": expr, "legendFormat": legend, "instant": instant, "datasource": ds}]}

def table(title, expr, x, y, w=12, h=8, cols=None, desc="", unit="short"):
    return {"id": pid(), "type": "table", "title": title, "description": desc, "datasource": PROM,
            "gridPos": {"x": x, "y": y, "w": w, "h": h},
            "fieldConfig": {"defaults": {"unit": unit}, "overrides": []},
            "transformations": [{"id": "labelsToFields"}, {"id": "organize", "options": {
                "excludeByName": {"Time": True, "__name__": True, **{c: True for c in (cols or {}).get("hide", [])}},
                "renameByName": (cols or {}).get("rename", {})}}],
            "options": {"showHeader": True, "sortBy": [{"displayName": "Value", "desc": True}]},
            "targets": [{"refId": "A", "expr": expr, "instant": True, "format": "table", "datasource": PROM}]}

def row(title, y):
    return {"id": pid(), "type": "row", "title": title, "collapsed": False, "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}, "panels": []}

def dash(uid, title, panels, templating=None, desc=""):
    return {"uid": uid, "title": title, "description": desc, "tags": ["runehold"], "timezone": "browser",
            "schemaVersion": 39, "refresh": "1m", "time": {"from": "now-6h", "to": "now"},
            "templating": {"list": templating or []}, "panels": panels, "editable": True}

LOKI_VAR = {"name": "loki", "label": "Logs source", "type": "datasource", "query": "loki", "hide": 2}

# ---------------------------------------------------------------- Overview
y = 0
ov = [row("Machines", y)]; y += 1
ov.append(stat("Machines up", f'up{{job="node-exporter"}} {NODE}', 0, y, w=8, legend="{{nodename}}",
               steps=[{"color": "red", "value": None}, {"color": "green", "value": 1}],
               desc="1 = the machine reports in. The home machine is runehold-home-1 on the NAS."))
ov.append(stat("Pods not running", 'sum(kube_pod_status_phase{phase=~"Pending|Failed|Unknown"}) or vector(0)', 8, y, w=4,
               steps=[{"color": "green", "value": None}, {"color": "orange", "value": 1}],
               desc="Pods stuck waiting, failed or lost. Finished jobs are not counted."))
ov.append(stat("Restarts (24 h)", 'sum(increase(kube_pod_container_status_restarts_total[24h])) or vector(0)', 12, y, w=4,
               steps=[{"color": "green", "value": None}, {"color": "orange", "value": 1}, {"color": "red", "value": 10}],
               desc="Program restarts across the cluster in the last day (crashes, out of memory, failed health checks)."))
ov.append(stat("Days until a certificate expires", 'min((certmanager_certificate_expiration_timestamp_seconds - time()) / 86400)', 16, y, w=8,
               unit="d", steps=[{"color": "red", "value": None}, {"color": "orange", "value": 14}, {"color": "green", "value": 25}],
               desc="The soonest HTTPS certificate expiry. They renew themselves 30 days before; under 14 means renewal is failing."))
y += 4
ov.append(ts("CPU used per machine", [{"expr": f'(1 - avg by (instance) (rate(node_cpu_seconds_total{{mode="idle"}}[5m]))) {NODE}',
              "legendFormat": "{{nodename}}"}], 0, y, w=8, unit="percentunit"))
ov.append(ts("Memory used per machine", [{"expr": f'(1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes) {NODE}',
              "legendFormat": "{{nodename}}"}], 8, y, w=8, unit="percentunit"))
ov.append(ts("Disk used per machine", [{"expr": f'(1 - node_filesystem_avail_bytes{{mountpoint="/",fstype!="rootfs"}} / node_filesystem_size_bytes{{mountpoint="/",fstype!="rootfs"}}) {NODE}',
              "legendFormat": "{{nodename}}"}], 16, y, w=8, unit="percentunit"))
y += 8
ov.append(row("Products (one line per namespace)", y)); y += 1
ov.append(ts("CPU per product", [{"expr": 'sum by (namespace) (rate(container_cpu_usage_seconds_total{container!=""}[5m]))',
              "legendFormat": "{{namespace}}"}], 0, y, unit="cores", stack=True,
             desc="CPU cores in use. lorestage, agentparley = the products; data = shared database; infisical; monitoring = these charts."))
ov.append(ts("Memory per product", [{"expr": 'sum by (namespace) (container_memory_working_set_bytes{container!=""})',
              "legendFormat": "{{namespace}}"}], 12, y, unit="bytes", stack=True))
y += 8
ov.append(table("Pods that restarted in the last 24 h", 'sum by (namespace, pod) (increase(kube_pod_container_status_restarts_total[24h])) > 0',
                 0, y, cols={"rename": {"Value": "Restarts"}}, desc="Empty is good."))
ov.append(table("Pods not ready", 'sum by (namespace, pod) (kube_pod_status_ready{condition="false"}) * on (namespace, pod) group_left() (sum by (namespace, pod) (kube_pod_status_phase{phase="Running"})) > 0',
                 12, y, cols={"hide": ["Value"]}, desc="Running pods failing their health check. Empty is good."))
y += 8
ov.append(row("Websites (from the front door's access log)", y)); y += 1
ov.append(ts("Requests per minute, per site", [{"expr": f'sum by (upstream) (count_over_time({ACCESS} [1m]))', "legendFormat": "{{upstream}}"}],
             0, y, w=8, ds=LOKI, desc="Named <namespace>-<service>-<port>, e.g. lorestage-lorestage-web-8080."))
ov.append(ts("Server errors (5xx) per minute", [{"expr": f'sum by (upstream) (count_over_time({ACCESS} | status =~ "5.." [1m]))', "legendFormat": "{{upstream}}"}],
             8, y, w=8, ds=LOKI, desc="Requests the app failed. Any steady line here is worth a look."))
ov.append(ts("Slow requests: 95th percentile response time", [{"expr": f'quantile_over_time(0.95, {ACCESS} | unwrap latency [5m]) by (upstream)', "legendFormat": "{{upstream}}"}],
             16, y, w=8, unit="s", ds=LOKI, desc="95 of 100 requests are faster than this. Long-lived connections (live updates) show as high values."))
overview = dash("runehold-overview", "Runehold — Overview", ov, [LOKI_VAR],
                "Health of every machine, product and website on the Runehold cluster.")

# ---------------------------------------------------------------- Shared database
_id = 0; y = 0
C = 'namespace="data", pod=~"runehold-db-.*"'
P = 'namespace="data", pod=~"runehold-db-.*"'
db = [stat("Database up", f'max(cnpg_collector_up{{{C}}})', 0, y, w=4, legend="runehold-db",
           steps=[{"color": "red", "value": None}, {"color": "green", "value": 1}]),
      stat("Minutes since last WAL backup", f'max(cnpg_pg_stat_archiver_seconds_since_last_archival{{{C}}}) / 60', 4, y, w=5, unit="m",
           steps=[{"color": "green", "value": None}, {"color": "orange", "value": 10}, {"color": "red", "value": 30}],
           desc="Changes are copied to Runehold's AWS backup bucket at least every 5 minutes. Over 30 means backups have stopped."),
      stat("Failed WAL backups (24 h)", f'sum(increase(cnpg_pg_stat_archiver_failed_count{{{C}}}[24h])) or vector(0)', 9, y, w=5,
           steps=[{"color": "green", "value": None}, {"color": "red", "value": 1}]),
      stat("Connections in use", f'sum(cnpg_backends_total{{{C}}})', 14, y, w=5,
           steps=[{"color": "green", "value": None}, {"color": "orange", "value": 200}, {"color": "red", "value": 270}],
           desc="Out of 300 allowed on the server."),
      stat("Disk used", f'max(kubelet_volume_stats_used_bytes{{namespace="data", persistentvolumeclaim="runehold-db-1"}} / kubelet_volume_stats_capacity_bytes{{namespace="data", persistentvolumeclaim="runehold-db-1"}})',
           19, y, w=5, unit="percentunit",
           steps=[{"color": "green", "value": None}, {"color": "orange", "value": 0.7}, {"color": "red", "value": 0.85}],
           desc="The 20 GiB volume grows itself only when someone raises its size; act before 85%.")]
y += 4
db.append(ts("Connections per product database", [{"expr": f'sum by (datname) (cnpg_backends_total{{{C}, datname!=""}})', "legendFormat": "{{datname}}"}], 0, y, stack=True))
db.append(ts("Size per product database", [{"expr": f'max by (datname) (cnpg_pg_database_size_bytes{{{C}, datname!~"template.*|postgres"}})', "legendFormat": "{{datname}}"}], 12, y, unit="bytes"))
y += 8
db.append(ts("Transactions per second", [{"expr": f'sum by (datname) (rate(cnpg_pg_stat_database_xact_commit{{{C}, datname!~"template.*"}}[5m]))', "legendFormat": "{{datname}} commits"},
                                          {"expr": f'sum by (datname) (rate(cnpg_pg_stat_database_xact_rollback{{{C}, datname!~"template.*"}}[5m]))', "legendFormat": "{{datname}} rollbacks"}], 0, y))
db.append(ts("Cache hit ratio", [{"expr": f'sum by (datname) (rate(cnpg_pg_stat_database_blks_hit{{{C}, datname!~"template.*|postgres"}}[5m])) / (sum by (datname) (rate(cnpg_pg_stat_database_blks_hit{{{C}, datname!~"template.*|postgres"}}[5m])) + sum by (datname) (rate(cnpg_pg_stat_database_blks_read{{{C}, datname!~"template.*|postgres"}}[5m])))', "legendFormat": "{{datname}}"}],
             12, y, unit="percentunit", desc="Share of reads served from memory. Under about 95% for long means the server needs more memory."))
y += 8
db.append(ts("Database CPU", [{"expr": f'sum(rate(container_cpu_usage_seconds_total{{{P}, container="postgres"}}[5m]))', "legendFormat": "used"},
                              {"expr": f'max(kube_pod_container_resource_limits{{{P}, container="postgres", resource="cpu"}})', "legendFormat": "limit"}], 0, y, unit="cores"))
db.append(ts("Database memory", [{"expr": f'sum(container_memory_working_set_bytes{{{P}, container="postgres"}})', "legendFormat": "used"},
                                 {"expr": f'max(kube_pod_container_resource_limits{{{P}, container="postgres", resource="memory"}})', "legendFormat": "limit"}], 12, y, unit="bytes"))
database = dash("runehold-database", "Runehold — Shared database", db, [],
                "runehold-db: the PostgreSQL server every product shares (namespace data).")

# ---------------------------------------------------------------- Logs
_id = 0
NS = '{namespace=~"$namespace", app=~"$app"}'
lg_vars = [LOKI_VAR,
    {"name": "namespace", "label": "Product", "type": "query", "datasource": LOKI, "refresh": 2, "includeAll": False, "multi": True,
     "query": {"label": "namespace", "type": 1, "stream": ""}, "current": {"text": ["lorestage"], "value": ["lorestage"]}},
    {"name": "app", "label": "App", "type": "query", "datasource": LOKI, "refresh": 2, "includeAll": True, "multi": True,
     "allValue": ".*", "query": {"label": "app", "type": 1, "stream": '{namespace=~"$namespace"}'}, "current": {"text": "All", "value": "$__all"}},
    {"name": "search", "label": "Contains", "type": "textbox", "query": "", "current": {"text": "", "value": ""}}]
lg = [ts("Log lines per minute", [{"expr": f'sum by (app) (count_over_time({NS} |= "$search" [1m]))', "legendFormat": "{{app}}"}], 0, 0, w=12, h=7, ds=LOKI, stack=True),
      ts("Errors per minute", [{"expr": f'sum by (app) (count_over_time({NS} |~ "(?i)(error|exception|fail|fatal|panic)" |= "$search" [1m]))', "legendFormat": "{{app}}"}], 12, 0, w=12, h=7, ds=LOKI,
         desc="Lines that mention error, exception, fail, fatal or panic."),
      {"id": pid(), "type": "logs", "title": "Log lines (newest first)", "datasource": LOKI, "gridPos": {"x": 0, "y": 7, "w": 24, "h": 20},
       "options": {"showTime": True, "wrapLogMessage": True, "sortOrder": "Descending", "enableLogDetails": True, "dedupStrategy": "none"},
       "targets": [{"refId": "A", "expr": f'{NS} |= "$search"', "datasource": LOKI}]}]
logs = dash("runehold-logs", "Runehold — Logs", lg, lg_vars,
            "Every program's output, by product and app. Pick a product at the top, type in Contains to search.")

# ---------------------------------------------------------------- ConfigMap
data = {f"{d['uid']}.json": json.dumps(d, indent=1, ensure_ascii=False) for d in (overview, database, logs)}
out = ["# Generated by make-dashboards.py. Do not edit by hand.",
       "apiVersion: v1", "kind: ConfigMap", "metadata:", "  name: runehold-dashboards", "  namespace: monitoring",
       "  labels:", '    grafana_dashboard: "1"', "data:"]
for k, v in data.items():
    out.append(f"  {k}: |")
    out += ["    " + line for line in v.splitlines()]
pathlib.Path(__file__).with_name("30-dashboards.yaml").write_text("\n".join(out) + "\n")
print("wrote", ", ".join(data))
