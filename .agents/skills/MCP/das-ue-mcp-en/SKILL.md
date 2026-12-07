---
name: das-ue-mcp-en
description: Use when the user requests Unreal Engine operations, OBJ or photogrammetry model import, OBJ metadata coordinate conversion, Unreal asset path lookup, or scene weather and time changes.
allowed-tools: [ue-connector-mcp:import_obj_to_unreal, ue-connector-mcp:convert_obj_metadata_coordinates, ue-connector-mcp:find_unreal_asset_path, ue-connector-mcp:set_unreal_weather]
---

# UE MCP

Choose the reference for the requested operation. Read only the reference needed for the current operation; for multiple operations, read each reference when that operation begins.

| Requested operation | Reference |
| --- | --- |
| Import an OBJ file, directory, or photogrammetry model into Unreal, including imports with a reference origin | [OBJ import](references/import-obj.md) |
| Convert coordinates using OBJ metadata | [Coordinate conversion](references/coordinates.md) |
| Find an Unreal asset path | [Asset path lookup](references/asset-path.md) |
| Set level time, sunrise, or weather, such as 9 PM or rain | [Weather and time](references/weather.md) |

Use the UE connector tools published by the agent. For requests outside these operations, explain the connector's supported operations.
