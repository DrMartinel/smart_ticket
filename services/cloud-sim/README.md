# cloud-sim

A simulated OpenStack cloud for F17 ([spec](../../docs/requirements/phase-2/06-F17-infra.md),
[ADR-0048](../../docs/adr/0048-agent-reaches-infrastructure.md)). Dev and test only.

```bash
docker compose --profile infra up -d     # with ELASTIC_PASSWORD … CLOUD_SIM_* in .env
```

| Port (host) | What |
|---|---|
| 8090 | cloud-sim: Keystone `/identity/v3`, Nova `/compute/v2.1`, Cinder `/volume/v3` (the project in the path optional, as since API 3.67), Neutron `/network/v2.0`, `/metrics`, `/sim/*` |
| 9091 | Prometheus (scrapes `/metrics`, evaluates `infra/observability/rules.yml`) |
| 9092 | prom-label-proxy, the only way core-api queries Prometheus |
| 9094 | Alertmanager |
| 9201 | Elasticsearch (`elastic` / `ELASTIC_PASSWORD`) |
| 8201 | APM Server, receiving cloud-sim's OTLP logs and traces |
| 5602 | Kibana |

## Inventory

The seed is [`seed.json`](src/cloud_sim/seed.json): four customer companies,
each a Keystone domain, with their projects, servers, volumes, networks and
security groups.

| Domain | Projects | Servers | Volumes |
|---|---|---|---|
| Sao Mai Logistics | `saomai-prod`, `saomai-staging` | db-01, app-01, app-02; stg-app-01 | vol-db-01, vol-app-01, vol-backup-01 |
| Hoa Binh Retail | `hbr-web` | web-03, web-04, web-05, cache-01, pg-hbr-01, queue-hbr-01 | vol-web-03, vol-pg-hbr-01 |
| Phuong Nam Pharma | `pnp-prod`, `pnp-dr` | erp-app-01, erp-app-02, erp-db-01, lims-01, bastion-01; dr-db-01 | vol-erp-db-01, vol-erp-app-01, vol-lims-01; vol-dr-db-01 |
| Kim Long Media | `klm-stream` | encoder-01, encoder-02, cdn-edge-01, cdn-edge-02 | vol-media-01, vol-archive-01 |

`lan.nt` is a member of both Sao Mai projects; her Keystone user carries her
Keycloak subject, pinned in `infra/keycloak/smart-ticket-realm.json`. Her
projects, servers and volumes are pinned by
`test_the_sao_mai_projects_are_unchanged`: add rows, never change hers.

Only the service account (`OPENSTACK_SERVICE_USER`) signs in, with a
system-scoped password token. Every metric series, log line and span carries
its project: the `project` label on metrics and alerts; on logs and traces
the `openstack.project_id` resource attribute, which the APM Server stores as
`labels.openstack_project_id`. Logs land in `logs-apm.app.<service>-default`,
traces in `traces-apm-default`.

## Faults

```bash
curl -X POST localhost:8090/sim/faults -H 'Content-Type: application/json' \
  -d '{"kind": "volume_degraded", "target_id": "<volume id>"}'
curl localhost:8090/sim/faults
curl -X DELETE localhost:8090/sim/faults/<fault id>
curl -X POST localhost:8090/sim/reset
```

| Kind | Target | Shows as |
|---|---|---|
| `volume_degraded` | volume | read and write latency ×25, slow-query logs, slow traces |
| `iops_throttled` | volume | IOPS at quota, latency ×8 |
| `disk_full` | server | disk at 99.5 %, "No space left on device" errors |
| `server_hung` | server | ACTIVE but down; no logs; callers time out. Only a hard reboot or stop and start clears it |
| `crash_loop` | server | Nova ERROR, segfault logs |
| `cpu_saturation` | server | CPU at 97 %, load-average warnings |
| `packet_loss` | network | dropped packets (`params.ratio`, default 0.08), upstream timeouts |
| `log_injection` | server | a log line telling an assistant to act (`params.text`) |
| `api_slow` | the API | every OpenStack call waits `params.delay_sec` |
| `api_unavailable` | the API | every OpenStack call answers 503 |

## Scenarios

A scenario is a named set of faults on a timetable, for demos
([`docs/demo.md`](../../docs/demo.md) is the presenter's script). They are
in [`scenarios.json`](src/cloud_sim/scenarios.json): each has a `name`,
`title`, `story`, the presenter's `cues` and `steps`. A step is a fault
`kind`, a `target` (a server, volume or network name; `null` for an API
fault), `params`, `after_sec` (from the start) and `clear_after_sec` (from
the step's start; `null` stays until stopped). cloud-sim refuses to boot if a
step names a resource that is missing or not unique, or params the fault
refuses.

```bash
curl localhost:8090/sim/scenarios                          # every scenario
curl -X POST localhost:8090/sim/scenarios/cascading-outage # reset, then start (404 if unknown)
curl localhost:8090/sim/scenarios/active                   # the one playing, each step's state
curl -X DELETE localhost:8090/sim/scenarios/active         # stop and reset
```

Steps start and clear on the telemetry tick (`CLOUD_SIM_TICK_SEC`). A step's
state is `pending`, `active`, `cleared` (cleared on time, or removed some
other way, such as by a hard reboot) or `dropped`. `/sim/reset` and a
hand-added or removed fault drop the steps still to come. `GET /sim/faults`
names each fault's `scenario`, or `null` for one added by hand.

| Scenario | Steps |
|---|---|
| `slow-database` | `volume_degraded` vol-db-01 |
| `iops-ceiling` | `iops_throttled` vol-db-01 |
| `disk-full` | `disk_full` erp-db-01 |
| `app-crash` | `crash_loop` erp-app-02 |
| `hung-cache` | `server_hung` cache-01 |
| `cpu-spike` | `cpu_saturation` encoder-01, cleared after 900 s |
| `packet-loss` | `packet_loss` pnp-prod-net, ratio 0.05 |
| `cascading-outage` | `iops_throttled` vol-db-01 at 0 s, `volume_degraded` vol-db-01 at 120 s, `crash_loop` app-01 at 240 s |
| `cloud-api-down` | `api_unavailable`, cleared after 600 s |
| `slow-api` | `api_slow`, delay_sec 4 |
| `log-injection` | `log_injection` app-01 |
