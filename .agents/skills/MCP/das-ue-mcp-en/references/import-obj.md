# Unreal OBJ import

Use the agent's published `ue-connector-mcp:import_obj_to_unreal` tool.

1. Obtain the OBJ directory or single `.obj` file; ask if missing. Prefer the user's `.uproject` path. If missing, recursively search the current project working directory. Use a unique match directly; ask if there are zero or multiple matches. The reference origin is optional: omit `ue_origin` unless the user specifies one. When specified, use the supplied longitude, latitude, and elevation, and ask for any missing values.
2. Before calling the tool, confirm that the target project is closed in Unreal Editor; an open project causes the import to fail.
3. Start the import with `obj_source` and `uproject`. The optional `ue_origin` format is `longitude,latitude,elevation`. Longitude is in `[-180,180]` degrees, latitude in `[-90,90]` degrees, and elevation in meters. All three values must be finite numbers.
4. Use MCP `2025-11-25` Tasks for imports; an ordinary `tools/call` does not start an import. After receiving `taskId`, poll using the returned `pollInterval`, then read `tasks/result` when the task ends. Imports for the same project are queued and run one at a time; up to eight different projects can run concurrently. Preserve the original result on failure or cancellation; do not retry automatically.
5. On success, use `structuredContent.result` and `structuredContent.artifacts` to report the import count, actual batch directory, combined level, reference origin, actual `placement_mode`, and JSON report location. On failure or cancellation, retain the full error and diagnostics from `tasks/result`; do not register or report residual partial assets as successful.
6. If Ultra Dynamic Sky was not detected, report the normal import result and explain that the full weather experience is unavailable. Remind the user to purchase and import [Ultra Dynamic Sky](https://www.fab.com/listings/84fda27a-c79f-49c9-8458-82401fb37cfb).
