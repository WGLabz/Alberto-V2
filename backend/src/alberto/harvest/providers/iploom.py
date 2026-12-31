"""Deterministic IPLoom Network provider harvester (0 LLM)."""

from __future__ import annotations

from alberto.harvest.providers.base import (
    HarvestContext,
    HarvestEdge,
    HarvestEntity,
    ProviderHarvester,
    ProviderHarvestResult,
)
from alberto.harvest.schemas import extract_private_ipv4, normalize_mac, slugify


class IPLoomHarvester(ProviderHarvester):
    provider_id = "iploom"
    mode = "deterministic"
    default_interval_sec = 1800
    tools = ("list_devices", "list_groups", "list_service_monitors")

    async def harvest(self, ctx: HarvestContext) -> ProviderHarvestResult:
        res = ProviderHarvestResult()
        group_key_by_id: dict[str, tuple[str, str]] = {}

        # 1. Network Groups
        groups = await ctx.call_paginated_list("list_groups", list_key="groups")
        for grp in groups:
            gid = str(grp.get("id") or grp.get("group_id") or "").strip()
            name = str(grp.get("name") or gid).strip()
            if not name:
                continue
            gkey = f"iploom_group:{gid or slugify(name)}"
            ent = HarvestEntity(
                key=gkey,
                entity_type="NetworkGroup",
                canonical_name=name,
                summary=str(grp.get("description") or "IPLoom network group")[:200],
                properties={"device_count": grp.get("device_count")},
                aliases={"iploom_group": gid or slugify(name)},
                item_key=f"group:{gid or slugify(name)}",
            )
            res.entities.append(ent)
            res.item_shas[ent.item_key or gkey] = ent.content_sha()
            if gid:
                group_key_by_id[gid] = (gkey, name)

        # 2. Network Devices (fuses with Home Assistant Devices via MAC / LAN IP!)
        devices = await ctx.call_paginated_list("list_devices", list_key="devices")
        for dev in devices:
            did = str(dev.get("id") or dev.get("device_id") or "").strip()
            mac = normalize_mac(str(dev.get("mac") or dev.get("mac_address") or ""))
            ip = extract_private_ipv4(
                str(dev.get("ip") or dev.get("ip_address") or dev.get("ipv4") or "")
            )
            hostname = str(dev.get("hostname") or "").strip() or None
            name = str(
                dev.get("display_name") or dev.get("name") or hostname or ip or mac or did
            ).strip()
            if not name:
                continue

            item_id = did or mac or ip or slugify(name)
            aliases: dict[str, str] = {"iploom_device": item_id}
            if mac:
                aliases["mac"] = mac
            if ip:
                aliases["ip"] = ip

            dkey = f"iploom_device:{item_id}"
            ent = HarvestEntity(
                key=dkey,
                entity_type="Device",
                canonical_name=name,
                summary=f"Network device ({dev.get('vendor') or dev.get('device_type') or 'LAN'})",
                properties={
                    "iploom_device_id": item_id,
                    "ip_address": ip,
                    "mac_address": mac,
                    "hostname": hostname,
                    "device_type": dev.get("device_type"),
                    "vendor": dev.get("vendor") or dev.get("manufacturer"),
                    "vlan": str(dev.get("vlan")) if dev.get("vlan") is not None else None,
                    "status": dev.get("status"),
                    "is_trusted": dev.get("is_trusted"),
                },
                aliases=aliases,
                item_key=f"device:{item_id}",
            )
            res.entities.append(ent)
            res.item_shas[ent.item_key or dkey] = ent.content_sha()

            gid = str(dev.get("group_id") or "").strip()
            if gid and gid in group_key_by_id:
                gkey, gname = group_key_by_id[gid]
                res.edges.append(
                    HarvestEdge(
                        source_key=dkey,
                        predicate="IN_GROUP",
                        target_key=gkey,
                        statement=f"{name} belongs to network group {gname}",
                    )
                )
            res.edges.append(
                HarvestEdge(
                    source_key=dkey,
                    predicate="TRACKED_BY",
                    target_key="__integration__",
                    statement=f"{name} is tracked by IPLoom Network",
                )
            )

        # 3. Service Monitors
        monitors = await ctx.call_paginated_list("list_service_monitors", list_key="monitors")
        for mon in monitors:
            mid = str(mon.get("id") or "").strip()
            name = str(mon.get("name") or mon.get("target") or mid).strip()
            if not name:
                continue
            mkey = f"iploom_monitor:{mid or slugify(name)}"
            ent = HarvestEntity(
                key=mkey,
                entity_type="ServiceMonitor",
                canonical_name=name,
                summary=f"Monitored service ({mon.get('target') or ''})".strip(),
                properties={
                    "target": mon.get("target") or mon.get("url"),
                    "protocol": mon.get("protocol") or mon.get("type"),
                    "status": mon.get("status"),
                },
                aliases={"iploom_monitor": mid or slugify(name)},
                item_key=f"monitor:{mid or slugify(name)}",
            )
            res.entities.append(ent)
            res.item_shas[ent.item_key or mkey] = ent.content_sha()

        res.errors = list(ctx.errors)
        res.auth_error = ctx.auth_error
        return res
