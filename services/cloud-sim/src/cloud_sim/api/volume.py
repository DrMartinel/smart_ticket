"""Cinder's v3 API, the parts core-api uses: volumes and their attachments."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from cloud_sim.api.errors import nova_error
from cloud_sim.api.identity import Admin, cloud_of
from cloud_sim.cloud import Cloud, NotFound, Volume

router = APIRouter(prefix="/volume/v3")


@router.get("/os-services")
def list_services(request: Request, _: Admin) -> dict[str, Any]:
    """The block storage services: the scheduler, and one volume backend per zone."""
    cloud = cloud_of(request)
    with cloud.reading():
        zones = sorted({h.zone for h in cloud.hosts.values()})
        rows = [("cinder-scheduler", "controller-01", "internal")] + [
            ("cinder-volume", f"storage-{zone}@ceph", zone) for zone in zones
        ]
        return {
            "services": [
                {
                    "binary": binary,
                    "host": host,
                    "zone": zone,
                    "status": "enabled",
                    "state": "up",
                    "updated_at": cloud.now().isoformat(),
                    "disabled_reason": None,
                }
                for binary, host, zone in rows
            ]
        }


@router.get("/volumes/detail")
@router.get("/{tenant}/volumes/detail")
def list_volumes(
    request: Request,
    _: Admin,
    tenant: str | None = None,
    all_tenants: bool = False,
    project_id: str | None = None,
    name: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    cloud = cloud_of(request)
    with cloud.reading():
        scope = project_id if all_tenants else (project_id or tenant)
        volumes = [
            v
            for v in cloud.volumes.values()
            if (scope is None or v.project_id == scope)
            and (name is None or v.name == name)
            and (status is None or v.status.value == status)
        ]
        return {"volumes": [volume_view(cloud, v) for v in volumes]}


@router.get("/volumes/{volume_id}")
@router.get("/{tenant}/volumes/{volume_id}")
def get_volume(
    request: Request, volume_id: str, _: Admin, tenant: str | None = None
) -> dict[str, Any]:
    cloud = cloud_of(request)
    with cloud.reading():
        try:
            return {"volume": volume_view(cloud, cloud.volume(volume_id))}
        except NotFound as e:
            raise nova_error(404, str(e)) from None


def volume_view(cloud: Cloud, volume: Volume) -> dict[str, Any]:
    attachments = (
        [
            {
                "server_id": volume.server_id,
                "attachment_id": volume.id,
                "volume_id": volume.id,
                "device": volume.device,
                "host_name": cloud.servers[volume.server_id].host,
            }
        ]
        if volume.server_id
        else []
    )
    return {
        "id": volume.id,
        "name": volume.name,
        "status": volume.status.value,
        "size": volume.size_gb,
        "os-vol-tenant-attr:tenant_id": volume.project_id,
        "attachments": attachments,
        "volume_type": "ssd",
        "bootable": "false",
        "created_at": volume.created.isoformat(),
        "metadata": {"iops_quota": str(volume.iops_quota)},
        "availability_zone": cloud.volume_zone(volume),
    }


@router.get("/os-quota-sets/{project_id}")
def get_quotas(request: Request, project_id: str, _: Admin, usage: bool = False) -> dict[str, Any]:
    """The project's storage limits, and with `usage` what it uses of each."""
    cloud = cloud_of(request)
    with cloud.reading():
        if project_id not in cloud.projects:
            raise nova_error(404, f"Project {project_id} could not be found.")
        limits, used = cloud.projects[project_id].quotas, cloud.quota_usage(project_id)
    quota_set: dict[str, Any] = {"id": project_id}
    for name in ("volumes", "gigabytes"):
        quota_set[name] = (
            {"limit": limits[name], "in_use": used[name], "reserved": 0} if usage else limits[name]
        )
    return {"quota_set": quota_set}
