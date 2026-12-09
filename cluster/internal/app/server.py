"""Runehold internal ledger: serves the page, a live summary of the cluster, and the inventory files.

Python standard library only, so it runs on the stock python image with the code mounted from a ConfigMap.
The ServiceAccount can read workloads, nodes, ingresses, certificates and metrics, but not Secrets.
"""
import json
import os
import ssl
import threading
import time
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP = os.path.dirname(os.path.abspath(__file__))
IMG = os.environ.get("IMG_DIR", os.path.join(APP, "img"))
DATA = os.environ.get("DATA_DIR", os.path.join(APP, "data"))  # manual.json + generated.json, from the private infrastructure repo
SA = "/var/run/secrets/kubernetes.io/serviceaccount"
API = os.environ.get("K8S_API", "https://kubernetes.default.svc")  # K8S_API=http://127.0.0.1:8xxx for a local test via kubectl proxy
CACHE_SECONDS = 15

_ctx = ssl.create_default_context(cafile=f"{SA}/ca.crt") if os.path.exists(f"{SA}/ca.crt") else None
_lock = threading.Lock()
_cache = {"at": 0.0, "data": None}

PRODUCTS = {"agentparley": "AgentParley", "lorestage": "LoreStage", "revoco": "Revoco"}
PLATFORM = {"data", "infisical", "headlamp", "internal", "monitoring", "cert-manager", "ingress-nginx", "cnpg-system"}
CI = {"ci", "arc-systems"}


def owner_of(ns):
    if ns in PRODUCTS:
        return PRODUCTS[ns]
    if ns in CI:
        return "CI runners"
    if ns in PLATFORM:
        return "Runehold platform"
    return "System"


def get(path):
    headers = {"Authorization": "Bearer " + open(f"{SA}/token").read().strip()} if os.path.exists(f"{SA}/token") else {}
    req = urllib.request.Request(API + path, headers=headers)
    try:
        with urllib.request.urlopen(req, context=_ctx if API.startswith("https") else None, timeout=10) as r:
            return json.load(r)
    except Exception:
        return {"items": []}


def cpu(v):
    if not v:
        return 0.0
    v = str(v)
    if v.endswith("n"):
        return int(v[:-1]) / 1e9
    if v.endswith("u"):
        return int(v[:-1]) / 1e6
    if v.endswith("m"):
        return int(v[:-1]) / 1000
    return float(v)


def mem(v):
    if not v:
        return 0
    v = str(v)
    units = {"Ki": 2**10, "Mi": 2**20, "Gi": 2**30, "Ti": 2**40, "K": 1e3, "M": 1e6, "G": 1e9, "k": 1e3}
    for u, f in units.items():
        if v.endswith(u):
            return int(float(v[: -len(u)]) * f)
    return int(float(v))


def age(ts):
    if not ts:
        return None
    t = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return int((datetime.now(timezone.utc) - t).total_seconds())


def summarize():
    nodes = get("/api/v1/nodes")["items"]
    metrics = {m["metadata"]["name"]: m["usage"] for m in get("/apis/metrics.k8s.io/v1beta1/nodes")["items"]}
    pods = get("/api/v1/pods")["items"]
    pod_metrics = {}
    for m in get("/apis/metrics.k8s.io/v1beta1/pods")["items"]:
        key = (m["metadata"]["namespace"], m["metadata"]["name"])
        pod_metrics[key] = (sum(cpu(c["usage"]["cpu"]) for c in m["containers"]),
                            sum(mem(c["usage"]["memory"]) for c in m["containers"]))

    req = {}
    for p in pods:
        if p["status"].get("phase") not in ("Running", "Pending"):
            continue
        n = p["spec"].get("nodeName")
        c = sum(cpu(x.get("resources", {}).get("requests", {}).get("cpu")) for x in p["spec"]["containers"])
        m = sum(mem(x.get("resources", {}).get("requests", {}).get("memory")) for x in p["spec"]["containers"])
        r = req.setdefault(n, [0.0, 0, 0])
        r[0] += c
        r[1] += m
        r[2] += 1

    node_out = []
    for n in nodes:
        name = n["metadata"]["name"]
        lab = n["metadata"].get("labels", {})
        alloc = n["status"]["allocatable"]
        ready = any(c["type"] == "Ready" and c["status"] == "True" for c in n["status"].get("conditions", []))
        u = metrics.get(name, {})
        r = req.get(name, [0, 0, 0])
        node_out.append({
            "name": name, "ready": ready,
            "role": "control plane" if "node-role.kubernetes.io/control-plane" in lab else "worker",
            "type": lab.get("node.kubernetes.io/instance-type", ""), "pool": lab.get("runehold.ai/pool", ""),
            "zone": lab.get("topology.kubernetes.io/zone", lab.get("topology.kubernetes.io/region", "")),
            "ip": next((a["address"] for a in n["status"].get("addresses", []) if a["type"] == "InternalIP"), ""),
            "kubelet": n["status"]["nodeInfo"]["kubeletVersion"],
            "cpuCap": cpu(alloc["cpu"]), "memCap": mem(alloc["memory"]),
            "cpuUse": cpu(u.get("cpu")), "memUse": mem(u.get("memory")),
            "cpuReq": r[0], "memReq": r[1], "pods": r[2], "podCap": int(alloc.get("pods", 110)),
            "taints": [t["key"] for t in n["spec"].get("taints", [])],
        })

    pods_by_ns = {}
    for p in pods:
        ns = p["metadata"]["namespace"]
        st = p["status"]
        restarts = sum(c.get("restartCount", 0) for c in st.get("containerStatuses", []) or [])
        waiting = [c["state"]["waiting"]["reason"] for c in st.get("containerStatuses", []) or []
                   if c.get("state", {}).get("waiting")]
        cu, mu = pod_metrics.get((ns, p["metadata"]["name"]), (0, 0))
        pods_by_ns.setdefault(ns, []).append({
            "name": p["metadata"]["name"], "phase": st.get("phase"), "node": p["spec"].get("nodeName", ""),
            "restarts": restarts, "waiting": waiting, "cpu": cu, "mem": mu,
            "owner": (p["metadata"].get("ownerReferences") or [{}])[0].get("kind", ""),
        })

    workloads = []
    for kind, path in (("Deployment", "/apis/apps/v1/deployments"), ("StatefulSet", "/apis/apps/v1/statefulsets"),
                       ("DaemonSet", "/apis/apps/v1/daemonsets")):
        for w in get(path)["items"]:
            s, sp = w.get("status", {}), w.get("spec", {})
            if kind == "DaemonSet":
                want, have = s.get("desiredNumberScheduled", 0), s.get("numberReady", 0)
            else:
                want, have = sp.get("replicas", 0), s.get("readyReplicas", 0) or 0
            cs = sp.get("template", {}).get("spec", {}).get("containers", [])
            workloads.append({"kind": kind, "namespace": w["metadata"]["namespace"], "name": w["metadata"]["name"],
                              "want": want, "ready": have, "images": [c["image"] for c in cs]})
    for c in get("/apis/batch/v1/cronjobs")["items"]:
        s = c.get("status", {})
        workloads.append({"kind": "CronJob", "namespace": c["metadata"]["namespace"], "name": c["metadata"]["name"],
                          "schedule": c["spec"]["schedule"], "suspended": c["spec"].get("suspend", False),
                          "lastRun": s.get("lastScheduleTime"), "lastOk": s.get("lastSuccessfulTime"),
                          "images": [x["image"] for x in c["spec"]["jobTemplate"]["spec"]["template"]["spec"]["containers"]]})

    ingresses = []
    for i in get("/apis/networking.k8s.io/v1/ingresses")["items"]:
        ann = i["metadata"].get("annotations", {})
        allow = ann.get("nginx.ingress.kubernetes.io/whitelist-source-range", "")
        for rule in i["spec"].get("rules", []):
            ingresses.append({"namespace": i["metadata"]["namespace"], "name": i["metadata"]["name"],
                              "host": rule.get("host", ""), "private": bool(allow), "allow": allow,
                              "issuer": ann.get("cert-manager.io/cluster-issuer", "")})

    certs = []
    for c in get("/apis/cert-manager.io/v1/certificates")["items"]:
        s = c.get("status", {})
        ready = any(x["type"] == "Ready" and x["status"] == "True" for x in s.get("conditions", []))
        certs.append({"namespace": c["metadata"]["namespace"], "name": c["metadata"]["name"],
                      "hosts": c["spec"].get("dnsNames", []), "ready": ready, "notAfter": s.get("notAfter"),
                      "renewal": s.get("renewalTime"), "issuer": c["spec"].get("issuerRef", {}).get("name", "")})

    pvcs = [{"namespace": v["metadata"]["namespace"], "name": v["metadata"]["name"],
             "size": v.get("status", {}).get("capacity", {}).get("storage", v["spec"]["resources"]["requests"]["storage"]),
             "class": v["spec"].get("storageClassName", ""), "phase": v.get("status", {}).get("phase", "")}
            for v in get("/api/v1/persistentvolumeclaims")["items"]]

    namespaces = []
    for n in get("/api/v1/namespaces")["items"]:
        name = n["metadata"]["name"]
        ps = pods_by_ns.get(name, [])
        namespaces.append({"name": name, "owner": owner_of(name), "labels": n["metadata"].get("labels", {}),
                           "age": age(n["metadata"]["creationTimestamp"]), "pods": ps,
                           "cpu": sum(p["cpu"] for p in ps), "mem": sum(p["mem"] for p in ps)})

    return {"at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"), "nodes": node_out,
            "namespaces": namespaces, "workloads": workloads, "ingresses": ingresses,
            "certificates": certs, "volumes": pvcs}


def cluster():
    with _lock:
        if _cache["data"] is None or time.time() - _cache["at"] > CACHE_SECONDS:
            _cache["data"] = summarize()
            _cache["at"] = time.time()
        return _cache["data"]


def inventory():
    out = {}
    for name in ("manual", "generated"):
        try:
            out[name] = json.load(open(os.path.join(DATA, f"{name}.json")))
        except FileNotFoundError:
            out[name] = None
    return out


TYPES = {".html": "text/html; charset=utf-8", ".webp": "image/webp", ".css": "text/css", ".js": "text/javascript"}


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, ctype, cache="no-store"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        try:
            if path == "/healthz":
                return self.send(200, b"ok", "text/plain")
            if path == "/api/cluster":
                return self.send(200, json.dumps(cluster()).encode(), "application/json")
            if path == "/api/inventory":
                return self.send(200, json.dumps(inventory()).encode(), "application/json")
            if path == "/":
                return self.send(200, open(os.path.join(APP, "index.html"), "rb").read(), TYPES[".html"])
            if path.startswith("/img/"):
                name = os.path.basename(path)
                full = os.path.join(IMG, name)
                if os.path.splitext(name)[1] in TYPES and os.path.isfile(full):
                    return self.send(200, open(full, "rb").read(), TYPES[os.path.splitext(name)[1]], "max-age=86400")
            self.send(404, b"not found", "text/plain")
        except Exception as e:  # keep the page up; report the error type only
            self.send(500, json.dumps({"error": type(e).__name__}).encode(), "application/json")

    def log_message(self, fmt, *args):
        if "/healthz" not in (args[0] if args else ""):
            super().log_message(fmt, *args)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8080"))), Handler).serve_forever()
