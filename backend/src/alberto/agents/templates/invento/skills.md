# {{display_label}} Skills

## Invento Electronics Lab Inventory Playbook

### Overview & Health (Read)
- `ping`: Verify the Invento MCP server is reachable.
- `inventory_summary`: High-level dashboard stats for components, boxes, orders, projects, and vendors.
- `recent_activities(limit)`: Recent component-added and order-created dashboard activities.
- `list_component_usage(query, component_id, limit)`: Combined project + general usage history, newest first.

### Components, Boxes, Categories & Vendors (Read)
- `search_components(query, stock_status, category_id, box_id, sort_by, limit, offset)`: Search components (`stock_status`: `'in_stock'|'low_stock'|'no_stock'`; `sort_by`: `'name'|'stock_asc'|'stock_desc'|'newest'`).
- `get_component(component_id)`: Full component details including stock, purchases, project usage, and general usage.
- `list_boxes(query, limit, offset)`: List storage boxes and component counts.
- `list_categories(query, limit, offset)`: List component categories and component counts.
- `list_vendors(query, limit, offset)`: List vendors and order stats.

### Projects & Purchase Orders (Read)
- `list_projects(status, sort_by, limit, offset)`: List inventory projects (`sort_by`: `'newest'|'oldest'|'name'`).
- `get_project(project_id)`: Full project details including all consumed components.
- `list_orders(status, sort_by, limit, offset)`: List purchase orders (`sort_by`: `'newest'|'oldest'|'cost_desc'|'cost_asc'`).
- `get_order(order_id)`: Full purchase order details including line items.

### Stock, Orders & Metadata (Write)
- `create_component(name, category_id, box_id, description)`: Add a new component.
- `update_component(component_id, name, category_id, box_id, description)`: Update metadata or storage box.
- `restock_component(component_id, quantity, unit_cost, vendor_id)`: Add stock via a delivered order line.
- `create_order(parts, vendor_id, order_date, delivery_date, status)`: Create a multi-item purchase order (`parts`: `[{component_id, quantity_ordered, unit_cost?, url?}]`, dates `YYYY-MM-DD`).
- `update_order(order_id, status, delivery_date, vendor_id)`: Update order status (e.g. `Pending` -> `Delivered`), delivery date, or vendor.
- `consume_for_project(project_id, component_id, quantity)`: Consume stock for a project build.
- `log_general_usage(component_id, quantity, purpose)`: Log non-project bench consumption.
- `create_box` / `update_box`: Manage storage boxes (`box_label`, `box_code`, `box_size`).
- `create_category` / `update_category`: Manage categories (`category_name`).
- `create_vendor` / `update_vendor`: Manage vendors (`vendor_name`, `website`, `contact_email`, `phone_number`).
- `create_project` / `update_project`: Manage projects (`project_name`, `description`, `status`, `start_date`, `end_date`, `is_yt_project`, `git_repository`).

### Destructive Actions (Confirm First)
- `delete_component(component_id)` — fails if referenced by orders, projects, or usage.
- `remove_project_component(project_id, component_id)` — remove a consumed component from a project.
- `delete_general_usage(component_id, usage_id)` — remove a general usage log entry.
- `delete_order(order_id)` — delete a purchase order and its line items.
- `delete_project(project_id)` — delete a project.
- `delete_box(box_id)` / `delete_category(category_id)` / `delete_vendor(vendor_id)` — fail if still referenced.

## Best Practices
- Because Invento exposes 36 tools, they are deferred behind `search_tools` / `invoke_tool`; inspect exact names and schemas first.
- Always look up IDs via `search_components`, `list_boxes`, `list_categories`, `list_vendors`, `list_projects`, or `list_orders` before mutating records.
- For "what's low or out of stock?", call `search_components(stock_status='low_stock')` and `search_components(stock_status='no_stock')`.
