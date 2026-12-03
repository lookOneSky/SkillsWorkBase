---
name: das-cursor
description: 用户要求配置 Cursor 的文件访问权限、发送代码到聊天的 Alt+K 快捷键，或调用 das-cursor 时使用。
user-invocable: false
---

# Cursor 文件权限与 Alt+K

在 Windows 上使用同级 Python 3 脚本。先正常退出 Cursor，再配置并检查：

```powershell
python "<本 Skill 目录>\configure_cursor.py"
python "<本 Skill 目录>\configure_cursor.py" --check
```

默认使用 `%APPDATA%\Cursor\User`。便携版用 `--cursor-user-dir` 指向实际 `User` 目录，命名 Profile 可另用 `--profile-dir` 指定快捷键目录。单独配置快捷键时加 `--shortcuts-only`。`--check` 只读，返回 0 表示已配置，2 表示仍有待配置项，1 表示读取或验证失败。

- 选中代码后按 `Alt+K`，将代码块添加到当前聊天。未选中时，普通编辑器添加当前文件，Agents Window 将文件全文作为代码块添加。用户按发送键提交消息。
- 本地 Agent 的 Read Access 使用 `System`，关闭 External-File Protection 和 File-Deletion Protection。Cursor 的运行模式照现有设置执行。项目 `sandbox.json`、团队策略、Windows 权限和受保护文件规则仍可能限制访问。

快捷键增量写入 `keybindings.json`。文件权限对应 Cursor 3.32 的应用级状态数据库，只更新相关字段。脚本备份已改动的旧值，重复执行无需重新写入。Cursor 运行时若有权限更新待应用，脚本返回 `cursor-running`。若版本不识别状态，进入 Cursor 设置的 Agents > Approvals & Execution 核对上述三项。
