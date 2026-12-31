"""Canonical typed entity property models & deterministic key normalizers.

All models allow extra fields (`extra="allow"`) so user-added or custom attributes
scale cleanly in `Entity.properties_json` without DB schema migrations.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict

_MAC_RE = re.compile(r"\b(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}\b")
_PRIVATE_IPV4_RE = re.compile(
    r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
    r"|192\.168\.\d{1,3}\.\d{1,3}"
    r"|172\.(?:1[6-9]|2\d|3[0-1])\.\d{1,3}\.\d{1,3})\b"
)


def normalize_mac(raw: str | None) -> str | None:
    if not raw:
        return None
    m = _MAC_RE.search(raw)
    return m.group(0).replace("-", ":").lower() if m else None


def extract_private_ipv4(raw: str | None) -> str | None:
    if not raw:
        return None
    m = _PRIVATE_IPV4_RE.search(raw)
    return m.group(0) if m else None


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", (text or "").strip().lower()).strip("_")
    return slug[:64] or "item"


class BaseEntityProps(BaseModel):
    model_config = ConfigDict(extra="allow")

    def to_clean_dict(self) -> dict[str, Any]:
        raw = self.model_dump(exclude_none=True)
        out: dict[str, Any] = {}
        for k, v in raw.items():
            if isinstance(v, str):
                sv = v.strip()
                if sv:
                    out[k] = sv
            elif isinstance(v, list):
                if v or k == "upcoming_events":
                    out[k] = v
            else:
                out[k] = v
        return out


class PersonProps(BaseEntityProps):
    email: str | None = None
    phone: str | None = None
    role: str | None = None
    job_title: str | None = None
    birthday: str | None = None
    email_integration_id: str | None = None
    email_agent_id: str | None = None
    drive_integration_id: str | None = None
    drive_agent_id: str | None = None
    calendar_integration_id: str | None = None
    calendar_agent_id: str | None = None


class OrganizationProps(BaseEntityProps):
    industry: str | None = None
    website: str | None = None
    domain: str | None = None
    address: str | None = None


class DeviceProps(BaseEntityProps):
    ip_address: str | None = None
    mac_address: str | None = None
    hostname: str | None = None
    device_type: str | None = None
    manufacturer: str | None = None
    model: str | None = None
    sw_version: str | None = None
    area: str | None = None
    vlan: str | None = None
    vendor: str | None = None
    status: str | None = None
    is_trusted: bool | None = None
    ha_device_id: str | None = None
    iploom_device_id: str | None = None
    configuration_url: str | None = None


class AreaProps(BaseEntityProps):
    floor: str | None = None
    area_id: str | None = None
    device_count: int | None = None


class PlaceProps(BaseEntityProps):
    address: str | None = None
    lat: float | None = None
    lon: float | None = None
    radius_m: float | None = None
    category: str | None = None
    is_default_origin: bool | None = None
    pin_source: str | None = None


class IntegrationProps(BaseEntityProps):
    provider_id: str | None = None
    agent_id: str | None = None
    integration_id: str | None = None
    owner_user_id: str | None = None
    status: str | None = None
    calendars: list[str] | None = None
    upcoming_events: list[str] | None = None
    upcoming_events_count: int | None = None
    synced_at: str | None = None


class DocumentProps(BaseEntityProps):
    mime_type: str | None = None
    url: str | None = None
    modified_time: str | None = None
    owner_email: str | None = None
    source_system: str | None = None


class ProjectProps(BaseEntityProps):
    status: str | None = None
    repository_url: str | None = None
    language: str | None = None
    category: str | None = None
    owner: str | None = None


class RepositoryProps(BaseEntityProps):
    full_name: str | None = None
    language: str | None = None
    visibility: str | None = None
    default_branch: str | None = None
    url: str | None = None


class StorageBoxProps(BaseEntityProps):
    location: str | None = None
    category: str | None = None
    item_count: int | None = None
    label: str | None = None


class VendorProps(BaseEntityProps):
    website: str | None = None
    category: str | None = None
    contact: str | None = None


class NetworkGroupProps(BaseEntityProps):
    device_count: int | None = None
    policy: str | None = None


class ServiceMonitorProps(BaseEntityProps):
    target: str | None = None
    protocol: str | None = None
    status: str | None = None


class FinancialItemProps(BaseEntityProps):
    amount: float | None = None
    target_amount: float | None = None
    current_amount: float | None = None
    currency: str | None = None
    due_day: int | None = None
    interest_rate: float | None = None
    maturity_date: str | None = None
    institution: str | None = None


class IntegrationDigestProps(BaseEntityProps):
    net_worth: float | None = None
    total_assets: float | None = None
    total_liabilities: float | None = None
    currency: str | None = None
    as_of: str | None = None


ENTITY_PROP_MODELS: dict[str, type[BaseEntityProps]] = {
    "Person": PersonProps,
    "Organization": OrganizationProps,
    "Device": DeviceProps,
    "Area": AreaProps,
    "Zone": PlaceProps,
    "Place": PlaceProps,
    "Integration": IntegrationProps,
    "Document": DocumentProps,
    "Project": ProjectProps,
    "Repository": RepositoryProps,
    "StorageBox": StorageBoxProps,
    "Vendor": VendorProps,
    "NetworkGroup": NetworkGroupProps,
    "ServiceMonitor": ServiceMonitorProps,
    "FinancialGoal": FinancialItemProps,
    "RecurringBill": FinancialItemProps,
    "FixedDeposit": FinancialItemProps,
    "Loan": FinancialItemProps,
    "IntegrationDigest": IntegrationDigestProps,
}


def normalize_entity_properties(entity_type: str, props: dict[str, Any]) -> dict[str, Any]:
    """Validate & normalize entity properties through the canonical Pydantic schema."""
    model_cls = ENTITY_PROP_MODELS.get(entity_type, BaseEntityProps)
    return model_cls.model_validate(props or {}).to_clean_dict()


def _field_kind(annotation: Any) -> str:
    txt = str(annotation or "")
    if "list[" in txt:
        return "list"
    if "int" in txt or "float" in txt:
        return "number"
    return "string"


def get_entity_property_schemas() -> dict[str, list[dict[str, str]]]:
    """Return canonical property field definitions per entity type for UI schema display."""
    out: dict[str, list[dict[str, str]]] = {}
    for etype, model_cls in ENTITY_PROP_MODELS.items():
        fields: list[dict[str, str]] = []
        for fname, finfo in model_cls.model_fields.items():
            fields.append(
                {
                    "key": fname,
                    "label": fname.replace("_", " ").title(),
                    "kind": _field_kind(finfo.annotation),
                }
            )
        out[etype] = fields
    return out
