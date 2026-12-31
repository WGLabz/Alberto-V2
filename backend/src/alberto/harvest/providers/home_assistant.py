"""Deterministic Home Assistant provider harvester (0 LLM)."""

from __future__ import annotations

from alberto.harvest.providers.base import (
    HarvestContext,
    HarvestEdge,
    HarvestEntity,
    ProviderHarvester,
    ProviderHarvestResult,
)
from alberto.harvest.schemas import extract_private_ipv4, normalize_mac, slugify


class HomeAssistantHarvester(ProviderHarvester):
    provider_id = "home_assistant"
    mode = "deterministic"
    default_interval_sec = 1800
    tools = ("ha_list_floors_areas", "ha_get_zone", "ha_get_device")

    async def harvest(self, ctx: HarvestContext) -> ProviderHarvestResult:
        res = ProviderHarvestResult()
        area_key_by_id: dict[str, tuple[str, str]] = {}
        area_ent_by_id: dict[str, HarvestEntity] = {}
        area_dev_counts: dict[str, int] = {}

        # 1. Floors & Areas (supports top-level areas, unassigned_areas, and floor-nested areas)
        fa = await ctx.call_tool("ha_list_floors_areas", {})
        if isinstance(fa, dict):
            floor_names: dict[str, str] = {}
            all_areas: list[dict[str, object]] = []
            for fl in fa.get("floors") or []:
                if isinstance(fl, dict) and fl.get("floor_id"):
                    fid = str(fl["floor_id"])
                    floor_names[fid] = str(fl.get("name") or fid)
                    for nested in fl.get("areas") or []:
                        if isinstance(nested, dict):
                            all_areas.append({**nested, "floor_id": nested.get("floor_id") or fid})
            for key in ("areas", "unassigned_areas"):
                for area in fa.get(key) or []:
                    if isinstance(area, dict):
                        all_areas.append(area)
            seen_areas: set[str] = set()
            for area in all_areas:
                aid = str(area.get("area_id") or area.get("id") or "").strip()
                name = str(area.get("name") or aid).strip()
                dedup = aid or slugify(name)
                if not name or dedup in seen_areas:
                    continue
                seen_areas.add(dedup)
                akey = f"ha_area:{dedup}"
                floor_id = str(area.get("floor_id") or "")
                ent = HarvestEntity(
                    key=akey,
                    entity_type="Area",
                    canonical_name=name,
                    summary=f"Home Assistant area ({floor_names.get(floor_id, 'Home')})",
                    properties={
                        "area_id": dedup,
                        "floor": floor_names.get(floor_id) or None,
                    },
                    aliases={"ha_area": dedup},
                    item_key=f"area:{dedup}",
                )
                res.entities.append(ent)
                res.item_shas[ent.item_key or akey] = ent.content_sha()
                if aid:
                    area_key_by_id[aid] = (akey, name)
                    area_ent_by_id[aid] = ent

        # 2. Zones
        zones_raw = await ctx.call_tool("ha_get_zone", {})
        zones_list = (
            zones_raw.get("zones")
            if isinstance(zones_raw, dict)
            else (zones_raw if isinstance(zones_raw, list) else [])
        )
        for z in zones_list or []:
            if not isinstance(z, dict):
                continue
            zid = str(z.get("id") or z.get("entity_id") or "").strip()
            name = str(z.get("name") or zid).strip()
            if not name:
                continue
            zkey = f"ha_zone:{zid or slugify(name)}"
            ent = HarvestEntity(
                key=zkey,
                entity_type="Place",
                canonical_name=name,
                summary="Home Assistant geolocation zone",
                properties={
                    "lat": z.get("latitude"),
                    "lon": z.get("longitude"),
                    "radius_m": z.get("radius"),
                    "category": "zone",
                    "pin_source": "home_assistant",
                },
                aliases={"ha_zone": zid or slugify(name)},
                item_key=f"zone:{zid or slugify(name)}",
            )
            res.entities.append(ent)
            res.item_shas[ent.item_key or zkey] = ent.content_sha()
            lname = name.lower()
            if lname == "home" or zid.lower() in ("home", "zone.home"):
                res.edges.append(
                    HarvestEdge(
                        source_key="__owner__",
                        predicate="LIVES_AT",
                        target_key=zkey,
                        statement=f"{ctx.owner_name} lives at {name}",
                    )
                )
            elif "office" in lname or "work" in lname:
                res.edges.append(
                    HarvestEdge(
                        source_key="__owner__",
                        predicate="WORKS_AT",
                        target_key=zkey,
                        statement=f"{ctx.owner_name} works at {name}",
                    )
                )

        # 3. Devices: fetch full details per area (for MAC connections & configuration_url),
        #    plus summary list for any remaining unassigned physical devices.
        full_by_id: dict[str, dict[str, object]] = {}
        for aid in list(area_key_by_id.keys())[:15]:
            area_devs = await ctx.call_paginated_list(
                "ha_get_device",
                list_key="devices",
                base_args={"area_id": aid, "detail_level": "full", "limit": 5},
            )
            for fd in area_devs:
                fdid = str(fd.get("id") or fd.get("device_id") or "").strip()
                if fdid:
                    full_by_id[fdid] = fd

        summary_devices = await ctx.call_paginated_list(
            "ha_get_device", list_key="devices", base_args={"limit": 50}
        )
        merged_devices: list[dict[str, object]] = []
        seen_dids: set[str] = set()
        for dev in summary_devices:
            did = str(dev.get("id") or dev.get("device_id") or "").strip()
            if not did or did in seen_dids:
                continue
            seen_dids.add(did)
            merged_devices.append(full_by_id.get(did) or dev)
        for did, fd in full_by_id.items():
            if did not in seen_dids:
                seen_dids.add(did)
                merged_devices.append(fd)

        _virtual_integrations = {"sun", "backup", "hacs"}
        _virtual_models = {"plugin", "integration"}

        for dev in merged_devices:
            did = str(dev.get("id") or dev.get("device_id") or "").strip()
            name = str(dev.get("name_by_user") or dev.get("name") or did).strip()
            if not name or not did:
                continue
            if dev.get("entry_type") == "service":
                continue
            if str(dev.get("integration_type") or "").lower() in _virtual_integrations:
                continue
            if str(dev.get("model") or "").lower() in _virtual_models:
                continue

            # Extract MAC from connections: [["mac", "aa:bb:cc:dd:ee:ff"]]
            mac: str | None = None
            conns = dev.get("connections")
            if isinstance(conns, list):
                for pair in conns:
                    if isinstance(pair, (list, tuple)) and len(pair) >= 2:
                        mac = normalize_mac(str(pair[1]))
                        if mac:
                            break
            if not mac:
                mac = normalize_mac(str(dev.get("mac") or dev.get("mac_address") or ""))

            cfg_url = str(dev.get("configuration_url") or "").strip() or None
            ip = extract_private_ipv4(cfg_url) or extract_private_ipv4(
                str(dev.get("ip_address") or dev.get("ip") or "")
            )
            area_id = str(dev.get("area_id") or dev.get("effective_area_id") or "").strip()
            area_info = area_key_by_id.get(area_id)

            aliases: dict[str, str] = {"ha_device": did}
            if mac:
                aliases["mac"] = mac
            if ip:
                aliases["ip"] = ip

            dkey = f"ha_device:{did}"
            ent = HarvestEntity(
                key=dkey,
                entity_type="Device",
                canonical_name=name,
                summary=(
                    f"{dev.get('manufacturer') or 'Smart'} {dev.get('model') or 'device'}"
                ).strip(),
                properties={
                    "ha_device_id": did,
                    "manufacturer": dev.get("manufacturer"),
                    "model": dev.get("model"),
                    "sw_version": dev.get("sw_version"),
                    "area": area_info[1] if area_info else (area_id or None),
                    "mac_address": mac,
                    "ip_address": ip,
                    "configuration_url": cfg_url,
                },
                aliases=aliases,
                item_key=f"device:{did}",
            )
            res.entities.append(ent)
            res.item_shas[ent.item_key or dkey] = ent.content_sha()

            if area_info is not None:
                area_dev_counts[area_id] = area_dev_counts.get(area_id, 0) + 1
                res.edges.append(
                    HarvestEdge(
                        source_key=dkey,
                        predicate="IN_AREA",
                        target_key=area_info[0],
                        statement=f"{name} is located in {area_info[1]}",
                    )
                )
            res.edges.append(
                HarvestEdge(
                    source_key=dkey,
                    predicate="MONITORED_BY",
                    target_key="__integration__",
                    statement=f"{name} is monitored by Home Assistant",
                )
            )

        for aid, aent in area_ent_by_id.items():
            aent.properties["device_count"] = area_dev_counts.get(aid, 0)
            res.item_shas[aent.item_key or aent.key] = aent.content_sha()

        res.errors = list(ctx.errors)
        res.auth_error = ctx.auth_error
        return res
