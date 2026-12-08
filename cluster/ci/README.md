# Shared CI pieces (namespace `ci`)

- `buildkitd.yaml`: the one image builder every product's deploy workflow sends builds to
  (`buildctl --addr tcp://buildkitd.ci.svc.cluster.local:1234`). Runs on the home worker `runehold-home-1`.
  Apply by hand, only when no job is running (`kubectl -n ci get ephemeralrunners` is empty), because restarting it
  kills the build in flight.
- The GitHub Actions runner sets (ARC, Helm) are still installed from AgentParley's `infrastructure/k8s/ci/apply.sh`;
  they move here when the shared platform workflow is built.

## Fallback: builds back on Hetzner

If the home machine is down for long and a deploy cannot wait: remove `nodeSelector` and `tolerations` from the
Deployment, point the volume at the old Hetzner volume `buildkitd-cache` (kept until about 15 Dec 2026), set limits back
to 3 CPU / 8Gi, and apply.
