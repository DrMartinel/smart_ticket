"""Nova's v2.1 API, the parts core-api uses: servers, server actions, the console, volume
attachments and the compute services."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, Response

from cloud_sim.api.audit import audited
from cloud_sim.api.errors import nova_error
from cloud_sim.api.identity import Admin, cloud_of
from cloud_sim.cloud import (
    Cloud,
    Conflict,
    Invalid,
    NotFound,
    Server,
    ServerStatus,
    Suspended,
    Volume,
)
from cloud_sim.console import console_lines, server_fault

router = APIRouter(prefix="/compute/v2.1")

_POWER = {ServerStatus.ACTIVE: 1, ServerStatus.ERROR: 1, ServerStatus.SHUTOFF: 4}
# The controller that runs the compute API's own services, in Nova's internal zone.
CONTROLLER = "controller-01"


@router.get("/servers/detail")
def list_servers(
    request: Request,
    _: Admin,
    all_tenants: bool = False,
    project_id: str | None = None,
    name: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    cloud = cloud_of(request)
    with cloud.reading():
        servers = [
            s
            for s in cloud.servers.values()
            if (project_id is None or s.project_id == project_id)
            and (name is None or s.name == name)
            and (status is None or cloud.status_of(s).value == status.upper())
        ]
        return {"servers": [server_view(cloud, s) for s in servers]}


@router.get("/servers/{server_id}")
def get_server(request: Request, server_id: str, _: Admin) -> dict[str, Any]:
    cloud = cloud_of(request)
    with cloud.reading():
        return {"server": server_view(cloud, _server(cloud, server_id))}


@router.post("/servers/{server_id}/action", response_model=None)
def server_action(
    request: Request, server_id: str, body: dict[str, Any], token: Admin
) -> Response | dict[str, Any]:
    cloud = cloud_of(request)
    if "os-getConsoleOutput" in body:
        length = (body["os-getConsoleOutput"] or {}).get("length")
        with cloud.reading():
            lines = console_lines(cloud, _server(cloud, server_id))
        if isinstance(length, int) and not isinstance(length, bool) and length > 0:
            lines = lines[-length:]
        return {"output": "\n".join(lines) + "\n"}
    with cloud.reading():
        server = _server(cloud, server_id)
    action = _ACTIONS.get(next(iter(body), ""), "")
    if action == "reboot":
        kind = str((body["reboot"] or {}).get("type", "")).upper()
        action = "hard_reboot" if kind == "HARD" else "reboot" if kind == "SOFT" else ""
    if not action:
        raise nova_error(400, "Unsupported server action")
    with audited(
        request,
        token,
        project_id=server.project_id,
        target_type="compute/server",
        target_id=server.id,
        target_name=server.name,
        action=action,
    ):
        try:
            if action in {"reboot", "hard_reboot"}:
                cloud.reboot(server_id, hard=action == "hard_reboot")
            elif action == "start":
                cloud.start(server_id)
            else:
                cloud.stop(server_id)
        except Suspended as e:
            raise nova_error(403, str(e)) from None
        except Conflict as e:
            raise nova_error(409, str(e)) from None
    return Response(status_code=202)


_ACTIONS = {"reboot": "reboot", "os-start": "start", "os-stop": "stop"}


@router.get("/servers/{server_id}/os-volume_attachments")
def list_attachments(request: Request, server_id: str, _: Admin) -> dict[str, Any]:
    cloud = cloud_of(request)
    with cloud.reading():
        server = _server(cloud, server_id)
        return {"volumeAttachments": [attachment_view(v) for v in cloud.volumes_of(server)]}


@router.post("/servers/{server_id}/os-volume_attachments")
def attach_volume(
    request: Request, server_id: str, body: dict[str, Any], token: Admin
) -> dict[str, Any]:
    cloud = cloud_of(request)
    volume_id = str((body.get("volumeAttachment") or {}).get("volumeId", ""))
    with cloud.reading():
        server = _server(cloud, server_id)
    with audited(
        request,
        token,
        project_id=server.project_id,
        target_type="compute/server",
        target_id=server.id,
        target_name=server.name,
        action="attach_volume",
        detail=f"volume {volume_id}",
        related_ids=(volume_id,),
    ):
        try:
            volume = cloud.attach(volume_id, server_id)
        except NotFound as e:
            raise nova_error(404, str(e)) from None
        except Invalid as e:
            raise nova_error(400, str(e)) from None
        except Suspended as e:
            raise nova_error(403, str(e)) from None
        except Conflict as e:
            raise nova_error(409, str(e)) from None
    return {"volumeAttachment": attachment_view(volume)}


@router.delete("/servers/{server_id}/os-volume_attachments/{volume_id}", status_code=202)
def detach_volume(request: Request, server_id: str, volume_id: str, token: Admin) -> Response:
    cloud = cloud_of(request)
    with cloud.reading():
        server = _server(cloud, server_id)
    with audited(
        request,
        token,
        project_id=server.project_id,
        target_type="compute/server",
        target_id=server.id,
        target_name=server.name,
        action="detach_volume",
        detail=f"volume {volume_id}",
        related_ids=(volume_id,),
    ):
        try:
            cloud.detach(volume_id, server_id)
        except NotFound as e:
            raise nova_error(404, str(e)) from None
        except Suspended as e:
            raise nova_error(403, str(e)) from None
        except Conflict as e:
            raise nova_error(409, str(e)) from None
    return Response(status_code=202)


@router.get("/os-services")
def list_services(request: Request, _: Admin) -> dict[str, Any]:
    """The compute services: one nova-compute per host, and the controller's own."""
    cloud = cloud_of(request)
    with cloud.reading():
        rows = [
            (binary, CONTROLLER, "internal", True)
            for binary in ("nova-scheduler", "nova-conductor")
        ] + [
            ("nova-compute", h.name, h.zone, cloud.host_is_up(h.name)) for h in cloud.hosts.values()
        ]
        return {
            "services": [
                {
                    "id": f"{binary}@{host}",
                    "binary": binary,
                    "host": host,
                    "zone": zone,
                    "status": "enabled",
                    "state": "up" if up else "down",
                    "updated_at": cloud.now().isoformat(),
                    "disabled_reason": None,
                    "forced_down": False,
                }
                for binary, host, zone, up in rows
            ]
        }


@router.get("/os-quota-sets/{project_id}/detail")
def get_quotas(request: Request, project_id: str, _: Admin) -> dict[str, Any]:
    """The project's compute limits and what it uses of each."""
    cloud = cloud_of(request)
    with cloud.reading():
        if project_id not in cloud.projects:
            raise nova_error(404, f"Project {project_id} could not be found.")
        limits, used = cloud.projects[project_id].quotas, cloud.quota_usage(project_id)
    quota_set: dict[str, Any] = {"id": project_id}
    for name in ("instances", "cores", "ram"):
        quota_set[name] = {"limit": limits[name], "in_use": used[name], "reserved": 0}
    return {"quota_set": quota_set}


@router.get("/os-hypervisors/detail")
def list_hypervisors(request: Request, _: Admin) -> dict[str, Any]:
    """Each compute host's capacity and what its servers use."""
    cloud = cloud_of(request)
    with cloud.reading():
        rows = []
        for i, host in enumerate(cloud.hosts.values(), start=1):
            vcpus_used, ram_used, running = cloud.host_usage(host.name)
            rows.append(
                {
                    "id": i,
                    "hypervisor_hostname": host.name,
                    "state": "up" if cloud.host_is_up(host.name) else "down",
                    "status": "enabled",
                    "vcpus": host.vcpus,
                    "vcpus_used": vcpus_used,
                    "memory_mb": host.ram_mb,
                    "memory_mb_used": ram_used,
                    "running_vms": running,
                    "service": {"host": host.name},
                }
            )
        return {"hypervisors": rows}


def server_view(cloud: Cloud, server: Server) -> dict[str, Any]:
    status = cloud.status_of(server)
    network = cloud.network_of(server)
    return {
        "id": server.id,
        "name": server.name,
        "status": status.value,
        "tenant_id": server.project_id,
        "user_id": None,
        "created": server.created.isoformat(),
        "updated": (server.updated or server.created).isoformat(),
        "OS-EXT-SRV-ATTR:host": server.host,
        "OS-EXT-STS:vm_state": {"SHUTOFF": "stopped", "ERROR": "error"}.get(status.value, "active"),
        "OS-EXT-STS:task_state": server.task_state,
        "OS-EXT-STS:power_state": _POWER.get(status, 1),
        "flavor": {
            "original_name": server.flavor.name,
            "vcpus": server.flavor.vcpus,
            "ram": server.flavor.ram_mb,
            "disk": server.flavor.disk_gb,
        },
        "addresses": {
            network.name: [
                {
                    "addr": server.ip,
                    "version": 4,
                    "OS-EXT-IPS:type": "fixed",
                    "OS-EXT-IPS-MAC:mac_addr": server.mac,
                }
            ]
        },
        "os-extended-volumes:volumes_attached": [{"id": v.id} for v in cloud.volumes_of(server)],
        "security_groups": [{"name": name} for name in server.security_groups],
        "metadata": {"workload": server.workload},
        "OS-EXT-AZ:availability_zone": cloud.zone_of(server),
        "tags": cloud.tags_of(server),
        **({"fault": fault} if (fault := server_fault(cloud, server)) else {}),
    }


def attachment_view(volume: Volume) -> dict[str, Any]:
    return {
        "id": volume.id,
        "volumeId": volume.id,
        "serverId": volume.server_id,
        "device": volume.device,
    }


def _server(cloud: Cloud, server_id: str) -> Server:
    try:
        return cloud.server(server_id)
    except NotFound as e:
        raise nova_error(404, str(e)) from None
