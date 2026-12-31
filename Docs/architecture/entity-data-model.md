# Canonical Entity Data Model (Attribute & Relationship Reference)

**Authoritative Code:** `backend/src/alberto/harvest/schemas.py` · `backend/src/alberto/harvest/writer.py` · `backend/src/alberto/agents/bots/memory/graph_harvest.py`  
**Related Specs:** [harvest-design.md](harvest-design.md) · [memory-agent/data-model.md](memory-agent/data-model.md) · [memory-agent/graph-schema.md](memory-agent/graph-schema.md) · [adding-an-integration.md](adding-an-integration.md)

---

## 1. Core Modeling Rules

1. **Scalar Attributes vs. Relationships (Zero Duplication):**
   - **Attributes** belonging strictly to one entity live **only** in `Entity.properties_json`, validated through `harvest/schemas.py` (all models use `extra="allow"` so user-added custom fields persist without DB migrations). Never emit duplicate `PROP_*` facts for harvested scalar properties.
   - **Relationships** connecting two entities live in `Fact` (and summarized in `RELATED`).
2. **Envelope Columns on `Entity` & `Fact`:**
   - `Entity`: `id`, `entity_type`, `canonical_name`, `normalized_key`, `summary`, `properties_json`, `locked_fields_json`, `sources_json`, `scope`, `owner_id`, `status`, `created_at`, `updated_at`.
   - `Fact`: `id`, `predicate`, `subject_id`, `object_id`, `statement`, `status`, `confidence`, `source_tier`, `source_type` (`user | chat | harvest`), `source_ref` (`integration:<agent_id>`), `user_locked`, `last_confirmed_at`, `sources_json`, `valid_from`, `valid_to`.
   - `EntityAlias`: `(kind, value, scope, owner_id) -> entity_id` for deterministic cross-integration fusion and midnight reverse-vetting (`item:<agent_id>`).
3. **User-Override Locks:**
   - Any manual edit (`origin="user"`, e.g. via `PATCH /api/v1/memory/entities/{id}/properties`) adds `properties.<key>` (or `canonical_name`, `entity_type`, `summary`) to `Entity.locked_fields_json` and sets `Fact.user_locked = 1`.
   - Harvest (`origin="harvest"`) never overwrites, supersedes, or closes locked fields/facts; conflicts are logged in run telemetry and unlockable via `POST /api/v1/memory/locks/release`.
   - Harvest never changes an existing entity's `scope` or `owner_id` when fusing across scopes.
4. **Volatile Fields Excluded from Delta SHA:**
   - `synced_at` and `as_of` are stripped before computing `HarvestEntity.content_sha()` so unchanged integrations produce `no_delta`.

---

## 2. Canonical Entity Types & Attributes (`Entity.properties_json`)

Served to Web/Mobile via `GET /api/v1/memory/schemas`. Empty strings and `None` are stripped on normalization (except `upcoming_events`, which preserves `[]`).

### `Person` (`PersonProps`)
| Attribute | Type | Populated By | Notes |
|---|---|---|---|
| `email` | `string` | User / Chat | Primary email |
| `phone` | `string` | User / Chat | Phone number |
| `role` | `string` | Auth sync / User | `owner`, `adult`, `child`, etc. |
| `job_title` | `string` | User / Chat | Role title |
| `birthday` | `string` | User / Chat | ISO date |
| `email_integration_id` | `string` | `register.py` (`gmail`, `caldav_imap`) | Linked email integration ID |
| `email_agent_id` | `string` | `register.py` (`gmail`, `caldav_imap`) | Linked email bot ID |
| `drive_integration_id` | `string` | `register.py` (`google_drive`) | Linked Drive integration ID |
| `drive_agent_id` | `string` | `register.py` (`google_drive`) | Linked Drive bot ID |
| `calendar_integration_id` | `string` | `register.py` (`google_calendar`) | Linked Calendar integration ID |
| `calendar_agent_id` | `string` | `register.py` (`google_calendar`) | Linked Calendar bot ID |

*(Location and employer are modeled as `Person --[LIVES_AT]--> Place` and `Person --[WORKS_AT]--> Organization / Place` relationships rather than flat strings.)*

### `Organization` (`OrganizationProps`)
| Attribute | Type | Populated By |
|---|---|---|
| `industry` | `string` | User / Chat |
| `website` | `string` | User / Chat |
| `domain` | `string` | User / Chat |
| `address` | `string` | User / Chat |

### `Device` (`DeviceProps`) — Cross-Integration Fused (`home_assistant` + `iploom`)
| Attribute | Type | Populated By | Notes |
|---|---|---|---|
| `ip_address` | `string` | `iploom`, `home_assistant` | Private IPv4 (`10.*`, `192.168.*`, `172.16–31.*`) |
| `mac_address` | `string` | `home_assistant`, `iploom` | Normalized lowercase `aa:bb:cc:dd:ee:ff` |
| `hostname` | `string` | `iploom` | LAN hostname |
| `manufacturer` | `string` | `home_assistant` | Hardware manufacturer |
| `model` | `string` | `home_assistant` | Device model |
| `sw_version` | `string` | `home_assistant` | Firmware/software version |
| `area` | `string` | `home_assistant` | Room/area name |
| `vlan` | `string` | `iploom` | VLAN identifier |
| `vendor` | `string` | `iploom` | NIC/OUI vendor |
| `status` | `string` | `iploom` | Online/offline status |
| `ha_device_id` | `string` | `home_assistant` | Home Assistant device ID |
| `iploom_device_id` | `string` | `iploom` | IPLoom device ID |
| `configuration_url` | `string` | `home_assistant` | Local admin URL |

### `Area` (`AreaProps`)
| Attribute | Type | Populated By |
|---|---|---|
| `floor` | `string` | `home_assistant` |
| `area_id` | `string` | `home_assistant` |
| `device_count` | `number` (`int`) | Optional / User |

### `Place` & `Zone` (`PlaceProps`)
| Attribute | Type | Populated By |
|---|---|---|
| `address` | `string` | Places API / User |
| `lat` | `number` (`float`) | `home_assistant`, Places API |
| `lon` | `number` (`float`) | `home_assistant`, Places API |
| `radius_m` | `number` (`float`) | `home_assistant` |
| `category` | `string` | `home_assistant` (`"zone"`), Places API |
| `is_default_origin` | `boolean` | Places API / User |
| `pin_source` | `string` | `home_assistant`, Places API (`"map_pin"`) |

### `Integration` (`IntegrationProps`)
| Attribute | Type | Populated By | Notes |
|---|---|---|---|
| `provider_id` | `string` | `register.py`, `google_calendar`, `caldav_imap` | Catalog provider ID |
| `agent_id` | `string` | `register.py`, harvesters | Specialist bot ID |
| `integration_id` | `string` | `register.py`, harvesters | `integration_instances.id` |
| `owner_user_id` | `string` | `register.py` | Owning user ID |
| `status` | `string` | Optional | Connection state |
| `calendars` | `list[string]` | `google_calendar` | Connected calendar names (max 5) |
| `upcoming_events` | `list[string]` | `google_calendar`, `caldav_imap` | Sorted 14-day schedule strings (max 25, avoids `Event` node flood) |
| `upcoming_events_count` | `number` (`int`) | `google_calendar`, `caldav_imap` | Count of `upcoming_events` |
| `synced_at` | `string` | `google_calendar`, `caldav_imap` | ISO timestamp (excluded from delta SHA) |

### `Document` (`DocumentProps`)
| Attribute | Type | Populated By |
|---|---|---|
| `mime_type` | `string` | Optional / User |
| `url` | `string` | `notion` |
| `modified_time` | `string` | `notion` |
| `owner_email` | `string` | Optional / User |
| `source_system` | `string` | `notion` (`"notion"`) |

### `Project` (`ProjectProps`)
| Attribute | Type | Populated By |
|---|---|---|
| `status` | `string` | `invento` |
| `repository_url` | `string` | Optional / User |
| `language` | `string` | Optional / User |
| `category` | `string` | `invento` (`"electronics"`) |
| `owner` | `string` | Optional / User |

### `Repository` (`RepositoryProps`)
| Attribute | Type | Populated By |
|---|---|---|
| `full_name` | `string` | `github` |
| `language` | `string` | `github` |
| `visibility` | `string` | `github` (`"private"` / `"public"`) |
| `default_branch` | `string` | `github` |
| `url` | `string` | `github` |

### `StorageBox` (`StorageBoxProps`)
| Attribute | Type | Populated By |
|---|---|---|
| `location` | `string` | `invento` |
| `category` | `string` | `invento` |
| `item_count` | `number` (`int`) | `invento` |
| `label` | `string` | `invento` |

### `Vendor` (`VendorProps`)
| Attribute | Type | Populated By |
|---|---|---|
| `website` | `string` | `invento` |
| `category` | `string` | Optional / User |
| `contact` | `string` | Optional / User |

### `NetworkGroup` (`NetworkGroupProps`)
| Attribute | Type | Populated By |
|---|---|---|
| `device_count` | `number` (`int`) | `iploom` |
| `policy` | `string` | Optional / User |

### `ServiceMonitor` (`ServiceMonitorProps`)
| Attribute | Type | Populated By |
|---|---|---|
| `target` | `string` | `iploom` |
| `protocol` | `string` | `iploom` |
| `status` | `string` | `iploom` |

### `FinancialGoal`, `RecurringBill`, `FixedDeposit`, `Loan` (`FinancialItemProps`)
| Attribute | Type | Populated By |
|---|---|---|
| `amount` | `number` (`float`) | `wealthfam` (bills, FDs, loans) |
| `target_amount` | `number` (`float`) | `wealthfam` (goals) |
| `current_amount` | `number` (`float`) | `wealthfam` (goals) |
| `currency` | `string` | `wealthfam` |
| `due_day` | `number` (`int`) | `wealthfam` (bills) |
| `interest_rate` | `number` (`float`) | `wealthfam` (FDs, loans) |
| `maturity_date` | `string` | `wealthfam` (FDs) |
| `institution` | `string` | `wealthfam` (FDs, loans) |

### `IntegrationDigest` (`IntegrationDigestProps`)
| Attribute | Type | Populated By | Notes |
|---|---|---|---|
| `net_worth` | `number` (`float`) | `wealthfam` | Household net worth |
| `total_assets` | `number` (`float`) | `wealthfam` | Total assets |
| `total_liabilities` | `number` (`float`) | `wealthfam` | Total liabilities |
| `currency` | `string` | `wealthfam` | Currency code |
| `as_of` | `string` | `wealthfam` | ISO timestamp (excluded from delta SHA) |

---

## 3. Strong Fusion Aliases (`EntityAlias`)

`HarvestWriter` resolves existing entities in priority order before falling back to `normalized_key` (`<type>:<slug>`):

| Priority | Alias `kind` | Value Format | Purpose |
|---|---|---|---|
| 1 | `mac` | `aa:bb:cc:dd:ee:ff` | Cross-integration device fusion (`home_assistant` <-> `iploom`) |
| 2 | `ip` | Private IPv4 (`192.168.x.x`) | Secondary LAN device fusion |
| 3 | `email` | Lowercase email | Cross-integration `Person` fusion |
| 4 | `ha_device`, `iploom_device`, `gh_repo`, `notion_page`, `invento_box`, `invento_project`, `wealthfam_id`, `integration_id`, etc. | Provider stable ID | Same-provider idempotent updates |
| Provenance | `item:<agent_id>` | Harvester `item_key` | Daily midnight reverse-vetting (`vetting.py`) |

---

## 4. Canonical Harvested Relationships (`Fact`)

```mermaid
erDiagram
    Person ||--o{ Place : LIVES_AT
    Person ||--o{ Organization : WORKS_AT
    Organization ||--o{ Place : LOCATED_AT
    Person ||--o{ Integration : USES_INTEGRATION
    Person ||--o{ Project : WORKS_ON
    Person ||--o{ Repository : CONTRIBUTES_TO
    Person ||--o{ Document : NOTES_IN
    Person ||--o{ FinancialGoal : HAS_GOAL
    Person ||--o{ RecurringBill : PAYS
    Device }o--o| Area : IN_AREA
    Device }o--o| NetworkGroup : IN_GROUP
    Device }o--|| Integration : MONITORED_BY
    Device }o--|| Integration : TRACKED_BY
```

| Subject | Predicate | Object | Producer |
|---|---|---|---|
| `Person` | `LIVES_AT` | `Place` | `home_assistant` (`Home` zone), User / Chat |
| `Person` | `WORKS_AT` | `Organization` / `Place` | `home_assistant` (`Office`/`Work` zone), User / Chat |
| `Organization` | `LOCATED_AT` | `Place` | User / Chat |
| `Person` | `USES_INTEGRATION` | `Integration` | `register.py`, `google_calendar`, `caldav_imap` |
| `Device` | `IN_AREA` | `Area` | `home_assistant` |
| `Device` | `MONITORED_BY` | `Integration` | `home_assistant` |
| `Device` | `IN_GROUP` | `NetworkGroup` | `iploom` |
| `Device` | `TRACKED_BY` | `Integration` | `iploom` |
| `Person` | `CONTRIBUTES_TO` | `Repository` | `github` |
| `Person` | `NOTES_IN` | `Document` | `notion` |
| `Person` | `WORKS_ON` | `Project` | `invento` |
| `Person` | `HAS_GOAL` | `FinancialGoal` | `wealthfam` |
| `Person` | `PAYS` | `RecurringBill` | `wealthfam` |
