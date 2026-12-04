"""What a server's serial console shows, and the fault Nova shows on a server in ERROR, both
written from the server's state and faults."""

from __future__ import annotations

from typing import Any

from cloud_sim.cloud import Cloud, Server, ServerStatus
from cloud_sim.faults import FaultKind

# A password cloud-init prints at first boot, as some images do: the line masking must catch.
CLOUD_INIT_PASSWORD = "ubuntu password: Tr0ub4dor-3x"


def console_lines(cloud: Cloud, server: Server) -> list[str]:
    """The server's console since it last booted, oldest first."""
    lines = [
        "[    0.000000] Linux version 6.8.0-45-generic (buildd@lcy02-amd64-075)",
        f"[    0.412113] Hypervisor detected: KVM, host {server.host}",
        "[    2.881204] EXT4-fs (vda1): mounted filesystem with ordered data mode",
        f"[    5.104377] cloud-init[612]: Cloud-init v. 24.1 running 'init' on {server.name}",
        f"[    5.330981] cloud-init[612]: {CLOUD_INIT_PASSWORD}",
        f"[    7.902215] systemd[1]: Started {server.workload}.service.",
    ]
    if server.status is ServerStatus.SHUTOFF:
        lines.append("[ 9021.554210] reboot: Power down")
        return lines
    if cloud.has_fault(FaultKind.DISK_FULL, server.id):
        lines += [
            "[ 8812.017733] EXT4-fs warning (device vda1): ext4_dx_add_entry: Directory index full",
            f"[ 8812.020114] {server.workload}[2214]: write failed: No space left on device",
        ]
    if cloud.has_fault(FaultKind.CRASH_LOOP, server.id):
        lines += [
            f"[ 8840.201145] {server.workload}[4113]: segfault at 0 ip 00007f3a sp 00007ffd error 4",
            f"[ 8840.201398] systemd[1]: {server.workload}.service: Main process exited, "
            "code=dumped, status=11/SEGV",
        ]
    if cloud.has_fault(FaultKind.SERVER_HUNG, server.id):
        lines += [
            "[ 8901.660021] INFO: task jbd2/vda1-8:211 blocked for more than 120 seconds.",
            "[ 8925.104788] watchdog: BUG: soft lockup - CPU#0 stuck for 23s! [kworker/0:2:97]",
        ]
    if cloud.has_fault(FaultKind.CPU_SATURATION, server.id):
        lines.append("[ 8870.443120] sched: RT throttling activated")
    return lines


def server_fault(cloud: Cloud, server: Server) -> dict[str, Any] | None:
    """The fault Nova shows on a server in ERROR, with its stack trace; None for any other."""
    if cloud.status_of(server) is not ServerStatus.ERROR:
        return None
    return {
        "code": 500,
        "message": "Instance failed: guest process exited with code 139",
        "details": (
            "Traceback (most recent call last):\n"
            '  File "/usr/lib/python3/dist-packages/nova/compute/manager.py", line 2541, '
            "in _do_build_and_run_instance\n"
            '  File "/usr/lib/python3/dist-packages/nova/virt/libvirt/driver.py", line 7811, '
            "in _create_guest\n"
            "libvirt.libvirtError: internal error: process exited while connecting to monitor"
        ),
        "created": (server.updated or server.created).isoformat(),
    }
