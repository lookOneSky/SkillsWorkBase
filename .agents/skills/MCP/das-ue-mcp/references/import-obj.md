# Unreal OBJ 导入

使用 Agent 已发布的 `ue-connector-mcp:import_obj_to_unreal`。

1. 获取 OBJ 目录或单个 `.obj` 文件，缺少时询问。优先使用用户给出的 `.uproject` 路径。缺少路径时，从当前项目工作目录递归查找，唯一匹配可直接使用，零个或多个匹配时再询问。参考原点可选。用户未提及时直接省略 `ue_origin`。用户指定了原点时，使用已给出的经度、纬度和高程，询问其中缺失的值。
2. 调用前确认目标项目没有被 Unreal 编辑器打开，否则导入必定失败。
3. 使用 `obj_source` 和 `uproject` 发起导入。可选的 `ue_origin` 格式为 `经度,纬度,高程`。经度范围 `[-180,180]` 度，纬度范围 `[-90,90]` 度，高程单位为米。三项都必须是有限数值。
4. 导入必须使用 MCP `2025-11-25` Tasks 调用；普通 `tools/call` 不会启动导入。取得 `taskId` 后按服务返回的 `pollInterval` 查询任务，结束后读取 `tasks/result`。服务全局只允许一个导入任务；服务忙、失败或取消时保留原始结果，不要自动重试。
5. 成功时以 `structuredContent.result` 和 `structuredContent.artifacts` 为准，报告导入数量、实际批次目录、汇总关卡、参考原点、实际 `placement_mode` 和 JSON 报告位置。失败或取消时完整保留 `tasks/result` 的错误与诊断；不要登记或声称可能残留的部分资产已成功。
6. 未检测到 Ultra Dynamic Sky 时，在正常导入结果之外明确提示当前无法完整体验天气功能，并提醒用户购买并导入 [Ultra Dynamic Sky](https://www.fab.com/listings/84fda27a-c79f-49c9-8458-82401fb37cfb)。
