# ADR-001: Machine Type Modelling Strategy

## Status
Accepted — 2026-07-19

## Context
The platform manages three machine types (vending machines, smart
shelves, warehouses) in one system. We needed to decide how to
represent them in the database.

## Options Considered
1. **Concrete tables** — one full table per machine type.
   Rejected: duplicates common fields across tables.
2. **Class Table Inheritance** — base `machines` table + one detail
   table per type. Rejected: after moving slots, stock, and sales
   into their own tables, each type has only 1-2 config values
   left — too little to justify a join on every read.
3. **Single Table Inheritance** — one `machines` table with a
   `type` enum and a `config` JSONB column for type-specific
   settings. **Accepted.**

## Decision
One `machines` table. Variable-count data (storage positions,
stock, transactions, sensor readings) lives in separate tables
keyed by `machine_id`, because a variable number of things must
be rows, not columns.

## Consequences
- No joins needed to read a machine's core data
- New machine types require no schema change
- If a type later develops rich queryable attributes, `config`
  can be promoted to a proper side table — a cheap, local change
