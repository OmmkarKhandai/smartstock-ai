# ADR-002: Warehouse Storage Hierarchy and Stock Movement

## Status
Accepted — 2026-07-20

## Context
ADR-001 gave all machine types one `machines` table, with storage
positions as rows in `storage_positions`. This works flat for
vending machines (40 slots) and shelves (6 positions), but a
warehouse is nested: Zone → Aisle → Rack → Shelf → Bin. Warehouses
also move stock internally between positions (receiving → storage
→ picking → outbound), which vending machines never do, and stock
arrives in batches sharing an expiry/manufacture date.

## Options Considered
1. **Separate warehouse tables** (zones, aisles, racks, bins as
   distinct tables). Rejected: four near-identical tables, joins
   multiply, and adding a hierarchy level requires schema change.
2. **Fixed-depth columns on storage_positions** (zone, aisle, rack
   fields). Rejected: hardcodes warehouse layout depth; a shallow
   or deeper warehouse breaks the model — same rows-not-columns
   error ADR-001 avoided.
3. **Self-referencing hierarchy** — add nullable
   `parent_position_id` to `storage_positions`; any position may
   contain child positions to any depth. **Accepted.**

## Decision
- `storage_positions.parent_position_id` (nullable, references
  `storage_positions.id`) models arbitrary-depth nesting. Flat
  machines simply leave it NULL.
- New `stock_movements` table records internal transfers:
  `from_position_id`, `to_position_id`, `product_id`, `quantity`,
  `moved_by`, `created_at`. Insert-only.
- New `batches` table (`product_id`, `batch_code`, `expiry_date`,
  `manufactured_at`, `received_at`); `stock` gains nullable
  `batch_id`. Expiry moves from stock rows to batches.
- Suppliers and purchase orders are deferred to M8 (procurement
  is a feature layer, not core inventory structure).

## Consequences
- One position model serves vending slots, shelf sections, and
  10,000-bin warehouses with zero schema variance
- Full audit trail of internal stock motion (required for
  shrinkage/loss analysis later)
- Batch-level expiry enables FEFO (First-Expired-First-Out)
  picking logic in later milestones
- Cost: hierarchy queries need recursive lookups (a query that
  follows parent links repeatedly); Postgres supports this
  natively (WITH RECURSIVE), acceptable trade
