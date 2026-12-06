---
name: das-ue-mcp
description: 用户在 UE（Unreal Engine、虚幻引擎）场景下提出请求，或提到 OBJ／倾斜模型导入、导入数据、OBJ 元数据坐标换算、UE 资产路径查询、设置场景天气或时间时使用。
allowed-tools: [ue-connector-mcp:import_obj_to_unreal, ue-connector-mcp:convert_obj_metadata_coordinates, ue-connector-mcp:find_unreal_asset_path, ue-connector-mcp:set_unreal_weather]
---

# UE MCP

按用户要完成的操作选择下级文档。一次只读取当前业务对应的文档；用户明确要求多项操作时，执行到哪一项再读哪一份。

| 用户要做的事 | 读取文档 |
| --- | --- |
| 将 OBJ 文件、目录或倾斜模型导入 UE，包括带参考原点的导入 | [OBJ 导入](references/import-obj.md) |
| 根据 OBJ 元数据换算坐标 | [坐标换算](references/coordinates.md) |
| 查询 Unreal 资产路径 | [资产路径查询](references/asset-path.md) |
| 设置关卡时间、日出或天气，例如“改成晚上九点”“切成雨天” | [天气与时间](references/weather.md) |

业务操作使用 Agent 已发布的 UE 连接器工具。请求超出表中范围时，直接说明当前连接器支持的业务。
