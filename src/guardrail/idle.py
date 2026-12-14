"""Finds resources that cost money while doing nothing."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class IdleResource:
    kind: str  # "ebs-volume" | "elastic-ip" | "stopped-instance"
    region: str
    resource_id: str
    detail: str


def _name_tag(tags: list[dict[str, str]] | None) -> str:
    for tag in tags or []:
        if tag.get("Key") == "Name":
            return f' "{tag.get("Value", "")}"'
    return ""


def unattached_volumes(ec2: Any, region: str) -> list[IdleResource]:
    found = []
    paginator = ec2.get_paginator("describe_volumes")
    for page in paginator.paginate(Filters=[{"Name": "status", "Values": ["available"]}]):
        for vol in page["Volumes"]:
            found.append(
                IdleResource(
                    kind="ebs-volume",
                    region=region,
                    resource_id=vol["VolumeId"],
                    detail=f"{vol['Size']} GiB {vol.get('VolumeType', '')}"
                    f"{_name_tag(vol.get('Tags'))}, not attached to any instance",
                )
            )
    return found


def idle_elastic_ips(ec2: Any, region: str) -> list[IdleResource]:
    found = []
    for addr in ec2.describe_addresses().get("Addresses", []):
        if addr.get("AssociationId") or addr.get("InstanceId") or addr.get("NetworkInterfaceId"):
            continue
        found.append(
            IdleResource(
                kind="elastic-ip",
                region=region,
                resource_id=addr.get("AllocationId", addr.get("PublicIp", "unknown")),
                detail=f"{addr.get('PublicIp', '')}{_name_tag(addr.get('Tags'))}, "
                "not associated with anything",
            )
        )
    return found


def stopped_instances_with_volumes(ec2: Any, region: str) -> list[IdleResource]:
    found = []
    paginator = ec2.get_paginator("describe_instances")
    pages = paginator.paginate(Filters=[{"Name": "instance-state-name", "Values": ["stopped"]}])
    for page in pages:
        for reservation in page["Reservations"]:
            for inst in reservation["Instances"]:
                vol_ids = [
                    m["Ebs"]["VolumeId"]
                    for m in inst.get("BlockDeviceMappings", [])
                    if "Ebs" in m and "VolumeId" in m["Ebs"]
                ]
                if not vol_ids:
                    continue
                found.append(
                    IdleResource(
                        kind="stopped-instance",
                        region=region,
                        resource_id=inst["InstanceId"],
                        detail=f"{inst.get('InstanceType', '')}{_name_tag(inst.get('Tags'))}, "
                        f"stopped but still holding {len(vol_ids)} volume(s): "
                        + ", ".join(vol_ids),
                    )
                )
    return found


def scan_region(ec2: Any, region: str) -> list[IdleResource]:
    return (
        unattached_volumes(ec2, region)
        + idle_elastic_ips(ec2, region)
        + stopped_instances_with_volumes(ec2, region)
    )
