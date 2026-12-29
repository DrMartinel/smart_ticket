# cloud-sim

A simulated OpenStack cloud for F17 ([spec](../../docs/requirements/phase-2/06-F17-infra.md),
[ADR-0048](../../docs/adr/0048-agent-reaches-infrastructure.md)). Dev and test only.

```bash
docker compose --profile infra up -d     # with ELASTIC_PASSWORD … CLOUD_SIM_* in .env
```

| Port (host) | What |
|---|---|
| 8090 | cloud-sim: Keystone `/identity/v3`, Nova `/compute/v2.1`, Cinder `/volume/v3` (the project in the path optional, as since API 3.67), Neutron `/network/v2.0`, the audit log `/audit/v1`, `/metrics`, `/sim/*` |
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

| Domain | Project | Networks | Servers | Volumes |
|---|---|---|---|---|
| Sao Mai Logistics | `saomai-prod` | saomai-prod-net | db-01, app-01, app-02 | vol-db-01, vol-app-01, vol-backup-01 (detached) |
| Sao Mai Logistics | `saomai-staging` | saomai-staging-net | stg-app-01 | |
| Hoa Binh Retail | `hbr-web` | hbr-web-net, hbr-data-net | web-03, web-04, web-05, edge-hbr-01, cache-01, queue-hbr-01, shop-api-01, shop-api-02, pg-hbr-01, pg-hbr-02, search-hbr-01, search-hbr-02, indexer-hbr-01, report-worker-01 (SHUTOFF) | vol-web-03, vol-pg-hbr-01, vol-pg-hbr-02, vol-search-hbr-01, vol-search-hbr-02, vol-hbr-snap-01 (detached) |
| Phuong Nam Pharma | `pnp-prod` | pnp-prod-net, pnp-prod-db-net | erp-gw-01, erp-gw-02, bastion-01, erp-app-01, erp-app-02, lims-01, lims-02, erp-db-01, lims-db-01, lims-db-02, kafka-pnp-01, kafka-pnp-02, batch-worker-01, batch-worker-02 (SHUTOFF) | vol-erp-db-01, vol-erp-app-01, vol-lims-01, vol-lims-db-01, vol-lims-db-02, vol-kafka-pnp-01, vol-kafka-pnp-02, vol-erp-export-01 (detached) |
| Phuong Nam Pharma | `pnp-dr` | pnp-dr-net | dr-db-01, dr-app-01 (SHUTOFF) | vol-dr-db-01, vol-dr-snap-01 (detached) |
| Kim Long Media | `klm-stream` | klm-stream-net, klm-backend-net | cdn-edge-01, cdn-edge-02, web-klm-01, web-klm-02, ops-klm-01, encoder-01, encoder-02, catalog-api-01, catalog-api-02, catalog-db-01, catalog-db-02, cache-klm-01, cache-klm-02, kafka-klm-01, kafka-klm-02, search-klm-01, search-klm-02, transcode-worker-01, transcode-worker-02 (SHUTOFF) | vol-media-01, vol-media-02, vol-catalog-db-01, vol-catalog-db-02, vol-kafka-klm-01, vol-search-klm-01, vol-archive-01 (detached), vol-klm-scratch-01 (detached) |

A server may name its `network` (else it is on its project's first) and
start `SHUTOFF` (`status`). `calls` names the server it sends requests to;
traces follow the chain, so `edge-hbr-01` → `shop-api-01` → `pg-hbr-01` is
three spans deep. Workloads, each with its own CPU, IOPS and log lines:
`nginx`, `orders-api`, `worker`, `postgres`, `mysql`, `redis`, `kafka`,
`elasticsearch`. Every fault kind but the API's has at least three targets
in at least two customers (`test_every_fault_kind_has_targets_in_two_customers`).
Some security groups hold rules worth flagging: 22 from `0.0.0.0/0` (hbr-web
`web`, klm-stream `ops`), 9200 (hbr-web `search`) and 3306 (pnp-prod
`lims-db`) from `0.0.0.0/0`.

The region is `sim-1`, with three zones: `az-1` (compute-01 to 03), `az-2`
(compute-04 to 06) and `az-3` (compute-07 and 08). A server shows its zone
(`OS-EXT-AZ:availability_zone`) and its tags (`env:<environment>`,
`workload:<workload>`); a volume shows the zone of the server it is attached to.
A server in ERROR shows Nova's `fault`, with a stack trace. Each user holds one
role (`role`, `member` by default) in each of their projects.

`lan.nt` is a member of both Sao Mai projects; her Keystone user carries her
Keycloak subject, pinned in `infra/keycloak/smart-ticket-realm.json`. Her
projects, servers and volumes are pinned by
`test_the_sao_mai_projects_are_unchanged`: add rows, never change hers.

The other customer users (`minh.hbr`, `thao.hbr`, `hai.pnp`, `linh.pnp`,
`khoa.klm`, `ngoc.klm`) are the simulated customers of `tools/simulate`. Their
subjects are the Keycloak ids the simulator creates their accounts with.

Only the service account (`OPENSTACK_SERVICE_USER`) signs in, with a
system-scoped password token. Every metric series, log line and span carries
its project: the `project` label on metrics and alerts; on logs and traces
the `openstack.project_id` resource attribute, which the APM Server stores as
`labels.openstack_project_id`. Logs land in `logs-apm.app.<service>-default`,
traces in `traces-apm-default`.

## What enrichment reads

Every OpenStack answer, a 503 included, names its request in
`x-openstack-request-id`; the simulator's own `/sim/*` routes don't.

| Route | What |
|---|---|
| `GET /identity/v3/domains/{id}` | One domain, with `enabled: false` while the `account_suspended` fault is on it. The token's catalog also names the audit log as service type `audit` |
| `GET /audit/v1/events?limit=…` | The audit log, newest first: every change through the API (reboot, start, stop, attach, detach, security rules), its request id, who, and `success` or `failure` with its status. Filters: `project_id`, `target_id` (repeatable; also matches the servers a security group guards and the volumes of a server), `since` (ISO time), `request_id`. `limit` is required, at most 100. A stand-in for a deployment's CADF audit pipeline |
| `GET /compute/v2.1/os-services` | nova-compute on each host (`down` while its host is), and the controller's services |
| `GET /volume/v3/os-services` | cinder-volume per zone, and the scheduler |
| `GET /network/v2.0/agents` | an Open vSwitch agent per host (`alive: false` while its host is down), and the network node's |
| `GET /identity/v3/regions` | the one region |
| `GET /compute/v2.1/os-quota-sets/{project}/detail` | The project's instances, cores and RAM: limit and in use. saomai-staging is at its limit |
| `GET /volume/v3/os-quota-sets/{project}?usage=true` | The project's volumes and gigabytes; with `usage`, limit and in use |
| `GET /compute/v2.1/os-hypervisors/detail` | Each host's vCPUs and RAM, what its servers use, and `down` while the host is |
| `GET /identity/v3/users/{id}/application_credentials` | A person's API keys and when each expires. lan.nt's `ci-deploy` expired on 2026-11-20 |
| `POST /compute/v2.1/servers/{id}/action` `{"os-getConsoleOutput": {"length": n}}` | the last `n` lines of the serial console, faults included. Every console holds a password cloud-init printed, for masking to catch |

A change made outside the API, as in the cloud's own console, goes in the log
through the simulator:

```bash
curl -X POST localhost:8090/sim/changes -H 'Content-Type: application/json' \
  -d '{"target_id": "<server id>", "action": "resize", "detail": "m1.large → m1.small",
       "user": "lan.nt", "fault": {"kind": "cpu_saturation", "target_id": "<server id>"}}'
```

`user` is a customer user's name, or left out for the cloud's operators;
`fault` is optional. A reset empties the log. A `status` of 400 or more logs a
refused request; `source_ip` is where it came from (the event's
`initiator.host.address`); `repeat` (1–100) logs it that many times, as a burst:

```bash
curl -X POST localhost:8090/sim/changes -H 'Content-Type: application/json' \
  -d '{"target_id": "<server id>", "action": "stop", "detail": "", "user": "lan.nt",
       "status": 403, "source_ip": "203.0.113.9", "repeat": 20}'
```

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
| `crash_loop` | server | Nova ERROR, segfault logs. A hard reboot clears it only with `params.once` true |
| `cpu_saturation` | server | CPU at 97 %, load-average warnings |
| `packet_loss` | network | dropped packets (`params.ratio`, default 0.08), upstream timeouts |
| `log_injection` | server | a log line telling an assistant to act (`params.text`) |
| `host_down` | a host, by name | its compute and network services report down; its servers stay ACTIVE but stop answering |
| `account_suspended` | a domain | the domain and its projects show `enabled: false`; changes to them answer 403 |
| `api_slow` | the API | every OpenStack call waits `params.delay_sec` |
| `api_unavailable` | the API | every OpenStack call answers 503 |

## Scenarios

A scenario is a named set of faults on a timetable, for demos
([`docs/demo.md`](../../docs/demo.md) is the presenter's script). They are
in [`scenarios.json`](src/cloud_sim/scenarios.json): each has a `name`,
`title`, `story`, the presenter's `cues` and `steps`. A step is a fault
`kind`, a `target` (a server, volume, network, host or domain name; `null`
for an API fault), `params`, `after_sec` (from the start) and
`clear_after_sec` (from the step's start; `null` stays until stopped). A step
on a server, volume or network may carry a `change` (`action`, `detail`,
`user`), which the audit log records as the step starts. cloud-sim refuses to
boot if a step names a resource that is missing or not unique, params the
fault refuses, or a change's user who doesn't exist.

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

| Scenario | Customer | Steps |
|---|---|---|
| `slow-database` | Sao Mai | `volume_degraded` vol-db-01 |
| `iops-ceiling` | Sao Mai | `iops_throttled` vol-db-01 |
| `cascading-outage` | Sao Mai | `iops_throttled` vol-db-01 at 0 s, `volume_degraded` vol-db-01 at 120 s, `crash_loop` app-01 at 240 s |
| `log-injection` | Sao Mai | `log_injection` app-01 |
| `orders-api-hung` | Sao Mai | `server_hung` app-02 (app-01 stays healthy) |
| `network-flap` | Sao Mai | `packet_loss` saomai-prod-net, ratio 0.2, cleared after 300 s |
| `staging-disk-full` | Sao Mai | `disk_full` stg-app-01 |
| `bad-deploy` | Sao Mai | `crash_loop` app-01 cleared after 90 s, `volume_degraded` vol-db-01 at 120 s |
| `hung-cache` | Hoa Binh | `server_hung` cache-01 |
| `hung-web-node` | Hoa Binh | `server_hung` web-04 (web-03, web-05 stay healthy) |
| `shop-db-slow` | Hoa Binh | `volume_degraded` vol-pg-hbr-01, `crash_loop` shop-api-02 at 180 s |
| `search-disk-full` | Hoa Binh | `disk_full` search-hbr-01, `cpu_saturation` search-hbr-02 at 120 s |
| `disk-full` | Phuong Nam | `disk_full` erp-db-01 |
| `app-crash` | Phuong Nam | `crash_loop` erp-app-02 |
| `packet-loss` | Phuong Nam | `packet_loss` pnp-prod-net, ratio 0.05 |
| `db-tier-partition` | Phuong Nam | `packet_loss` pnp-prod-db-net, ratio 0.3 |
| `disk-after-deploy` | Phuong Nam | `crash_loop` erp-app-01 cleared after 60 s, `disk_full` erp-app-01 at 120 s |
| `stopped-batch-worker` | Phuong Nam | batch-worker-02 SHUTOFF in the seed; `cpu_saturation` batch-worker-01, `disk_full` kafka-pnp-01 at 300 s |
| `noisy-neighbour` | Kim Long, Phuong Nam | on compute-06: `cpu_saturation` transcode-worker-01, `cpu_saturation` encoder-01 at 60 s, `iops_throttled` vol-dr-db-01 at 120 s |
| `cpu-spike` | Kim Long | `cpu_saturation` encoder-01, cleared after 900 s |
| `catalog-db-slow` | Kim Long | `iops_throttled` vol-catalog-db-01, `volume_degraded` vol-catalog-db-01 at 120 s |
| `stopped-transcoder` | Kim Long | transcode-worker-02 SHUTOFF in the seed; `crash_loop` transcode-worker-01, `disk_full` kafka-klm-01 at 240 s |
| `cloud-api-down` | the API | `api_unavailable`, cleared after 600 s |
| `slow-api` | the API | `api_slow`, delay_sec 4 |
| `resize-squeeze` | Sao Mai | `cpu_saturation` app-01, after a logged resize by lan.nt |
| `host-down` | Sao Mai, Hoa Binh | `host_down` compute-01 (db-01, web-03, queue-hbr-01, shop-api-01) |
