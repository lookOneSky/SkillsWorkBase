#!/usr/bin/env python3
"""Configure Codex Plan mode and take over the VS Code Alt+K shortcut."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import uuid
from datetime import datetime
from pathlib import Path


COMMAND = "composer.togglePlanMode"
KEY = "Shift+Tab"
MODE_RE = re.compile(
    rb"\b[A-Za-z_$][\w$]*=[A-Za-z_$][\w$]*\?\.mode\?\?"
    rb"[A-Za-z_$][\w$]*\?\?(?P<quote>[`\"'])(?P<mode>default|plan)(?P=quote)"
)
IDENTIFIER = rb"[A-Za-z_$][\w$]*"
BUNDLE_MODULE_RE = re.compile(
    rb"(?:\{|,)(?P<id>" + IDENTIFIER + rb")\((?P<module>" + IDENTIFIER
    + rb"),(?P<exports>" + IDENTIFIER + rb"),(?P<loader>" + IDENTIFIER + rb")\)\{"
)
LITERAL_MODULE_RE = re.compile(
    rb"(?:\{|,)(?P<id>" + IDENTIFIER + rb")\((?P<module>" + IDENTIFIER
    + rb"),(?P<exports>" + IDENTIFIER + rb"),(?P<loader>" + IDENTIFIER + rb")\)\{"
    rb"(?P=loader)\.d\((?P=exports),\{\},\{(?P<fields>[^{}]*)\}\);?\}"
)
LITERAL_FIELD_RE = re.compile(
    rb"(?P<name>" + IDENTIFIER + rb"):(?P<quote>[`\"'])(?P<value>[^`\"'\\\r\n]*)(?P=quote)"
)
BUNDLE_MODE_RE = re.compile(
    rb"(?<![\w$])" + IDENTIFIER + rb"=" + IDENTIFIER + rb"\?\.mode\?\?"
    + IDENTIFIER + rb"\?\?(?P<fallback>(?P<alias>" + IDENTIFIER
    + rb")\.(?P<property>" + IDENTIFIER + rb")|(?P<quote>[`\"'])(?P<mode>default|plan)(?P=quote))"
)
MODE_MARKERS = (
    b"modelSettings", b"collaborationMode", b"updateThreadSettingsForNextTurn",
    b"Failed to set collaboration mode",
)
VSCODE_BINDINGS = [
    {"key": "alt+k", "command": "-claude-vscode.insertAtMention", "when": "editorTextFocus"},
    {
        "key": "alt+k", "command": "chatgpt.addToThread",
        "when": "editorTextFocus && editorHasSelection && resourceScheme == file",
    },
    {
        "key": "alt+k", "command": "chatgpt.addFileToThread",
        "when": "editorTextFocus && !editorHasSelection && resourceScheme == file",
    },
]
VSCODE_MANAGED_COMMANDS = {
    "chatgpt.addToThread", "chatgpt.addFileToThread", "claude-vscode.insertAtMention",
    "antigravity.insertSnippet", "antigravity.addFileToChat",
}
VSCODE_MANAGED_COMMANDS |= {f"-{command}" for command in VSCODE_MANAGED_COMMANDS}
JSON_STRING = r'"(?:\\.|[^"\\])*"'
COMMENTS_OR_STRINGS = re.compile(JSON_STRING + r"|//[^\r\n]*|/\*.*?\*/", re.DOTALL)
TRAILING_COMMAS_OR_STRINGS = re.compile(JSON_STRING + r"|,(?=\s*[\]}])")
ALT_K_PREFIX = re.compile(r"^\s*alt[+-](?:k|\[keyk\])(?:\s|$)", re.IGNORECASE)
WHITESPACE = re.compile(r"\s*")


class ConfigError(RuntimeError):
    pass


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def load_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ConfigError(f"无效的 JSON：{path}：{exc}") from exc


def read_optional(path):
    return path.read_bytes() if path.exists() else None


def digest(data):
    return hashlib.sha256(data).hexdigest() if data is not None else None


def atomic_write(path, data):
    if data is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def package_version(path):
    package = load_json(path / "package.json")
    if package.get("publisher") != "openai" or package.get("name") != "chatgpt":
        raise ConfigError(f"不是 OpenAI Codex 插件目录：{path}")
    return str(package.get("version", ""))


def find_extension(root, explicit=None):
    if explicit is not None:
        path = explicit.expanduser().resolve()
        package_version(path)
        return path
    root = root.expanduser().resolve()
    registry = root / "extensions.json"
    if registry.exists():
        entries = load_json(registry)
        if not isinstance(entries, list):
            raise ConfigError(f"扩展注册文件必须是数组：{registry}")
        paths = []
        for entry in entries:
            if entry.get("identifier", {}).get("id", "").lower() != "openai.chatgpt":
                continue
            relative = entry.get("relativeLocation")
            if not isinstance(relative, str):
                raise ConfigError("扩展注册信息缺少 relativeLocation；请指定 --extension-dir")
            path = (root / relative).resolve()
            if not path.is_relative_to(root) or not path.is_dir():
                raise ConfigError(f"无效的 Codex 插件注册路径：{path}")
            paths.append(path)
        paths = list(dict.fromkeys(paths))
        if len(paths) == 1:
            package_version(paths[0])
            return paths[0]
        if len(paths) > 1:
            raise ConfigError("存在多个已注册的 Codex 插件；请指定 --extension-dir")
        raise ConfigError(f"VS Code 未注册 Codex 插件：{registry}")
    paths = [path for path in root.glob("openai.chatgpt-*") if path.is_dir()]
    if len(paths) != 1:
        raise ConfigError("无法唯一确定 Codex 插件；请安装插件或指定 --extension-dir")
    package_version(paths[0])
    return paths[0]


def prepare_keymap(path):
    before = read_optional(path)
    entries = load_json(path) if before is not None else []
    if not isinstance(entries, list) or any(
        not isinstance(entry, dict)
        or not isinstance(entry.get("command"), str)
        or (entry.get("key") is not None and not isinstance(entry["key"], str))
        or "key" not in entry
        for entry in entries
    ):
        raise ConfigError(f"快捷键配置必须是 command/key 对象数组：{path}")
    has_binding = False
    has_disabled = False
    for entry in entries:
        matches = sorted(str(entry["key"]).lower().replace(" ", "").split("+")) == ["shift", "tab"]
        if matches and entry["command"] != COMMAND:
            raise ConfigError(f"Shift+Tab 已被 {entry['command']} 使用，未修改任何文件")
        has_binding |= matches and entry["command"] == COMMAND
        has_disabled |= entry["command"] == COMMAND and entry["key"] is None
    if has_binding and not has_disabled:
        return before, before
    entries = [entry for entry in entries if not (entry["command"] == COMMAND and entry["key"] is None)]
    if not has_binding:
        entries.append({"command": COMMAND, "key": KEY})
    return before, json_bytes(entries)


def parse_jsonc(text):
    """Mask comments and trailing commas while retaining character offsets."""
    clean = COMMENTS_OR_STRINGS.sub(
        lambda match: re.sub(r"[^\r\n]", " ", match[0]) if match[0].startswith("/") else match[0],
        text,
    )

    def trailing_comma(match):
        if match[0] == "," and clean[:match.start()].rstrip()[-1:] not in ("", "[", "{", ","):
            return " "
        return match[0]

    strict = TRAILING_COMMAS_OR_STRINGS.sub(trailing_comma, clean)
    entries = json.loads(strict) if strict.strip() else []
    if not isinstance(entries, list) or any(
        not isinstance(entry, dict)
        or not isinstance(entry.get("key"), str)
        or not isinstance(entry.get("command"), str)
        for entry in entries
    ):
        raise ValueError("快捷键配置必须是 key/command 对象数组")
    return entries, clean, strict


def remove_vscode_bindings(text, clean, strict, count, removed):
    if not removed:
        return text
    decoder = json.JSONDecoder()
    position = clean.index("[") + 1
    edits = []
    for index in range(count):
        start = WHITESPACE.match(clean, position).end()
        _, end = decoder.raw_decode(strict, start)
        separator = WHITESPACE.match(clean, end).end()
        position = separator + 1
        if index not in removed:
            continue
        if clean[separator] == ",":
            if text[end:separator].strip():
                edits.append((separator, separator + 1))
            else:
                end = separator + 1
        line_start = text.rfind("\n", 0, start) + 1
        line_end = text.find("\n", end)
        if line_end != -1 and not text[line_start:start].strip() and not text[end:line_end].strip():
            start, end = line_start, line_end + 1
        edits.append((start, end))
    for start, end in sorted(edits, reverse=True):
        text = text[:start] + text[end:]
    return text


def append_vscode_bindings(text):
    _, clean, _ = parse_jsonc(text)
    newline = "\r\n" if "\r\n" in text else "\n"
    body = ("," + newline).join(
        "    " + json.dumps(binding, indent=4).replace("\n", newline + "    ")
        for binding in VSCODE_BINDINGS
    )
    if not clean.strip():
        separator = newline if text and not text.endswith("\n") else ""
        return text + separator + "[" + newline + body + newline + "]" + newline
    closing = clean.rfind("]")
    last = len(clean[:closing].rstrip()) - 1
    prefix = text[:closing]
    if clean[last] not in "[,":
        prefix = prefix[:last + 1] + "," + prefix[last + 1:]
    if not prefix.endswith("\n"):
        prefix += newline
    return prefix + body + newline + text[closing:]


def prepare_vscode_keymap(path):
    before = read_optional(path)
    try:
        text = before.decode("utf-8-sig") if before is not None else ""
        entries, clean, strict = parse_jsonc(text)
        removed = {
            index for index, entry in enumerate(entries)
            if ALT_K_PREFIX.fullmatch(entry["key"].strip()) and entry["command"] in VSCODE_MANAGED_COMMANDS
        }
        managed = [entry for index, entry in enumerate(entries) if index in removed]
        active = [
            entry for entry in entries
            if not entry["command"].startswith("-") and ALT_K_PREFIX.match(entry["key"])
        ]
        if managed == VSCODE_BINDINGS and active[-2:] == VSCODE_BINDINGS[1:]:
            return before, before
        updated = append_vscode_bindings(remove_vscode_bindings(text, clean, strict, len(entries), removed))
        expected = [entry for index, entry in enumerate(entries) if index not in removed] + VSCODE_BINDINGS
        if parse_jsonc(updated)[0] != expected:
            raise ValueError("生成的快捷键配置校验失败")
    except ValueError as exc:
        raise ConfigError(f"无效的 VS Code 快捷键配置：{path}：{exc}") from exc
    bom = b"\xef\xbb\xbf" if before and before.startswith(b"\xef\xbb\xbf") else b""
    return before, bom + updated.encode("utf-8")


def vscode_user_dir(explicit):
    if explicit is not None:
        return explicit.expanduser().resolve()
    appdata = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    return (appdata / "Code" / "User").resolve()


def verify_vscode_commands(extension):
    package = load_json(extension / "package.json")
    commands = {entry.get("command") for entry in package.get("contributes", {}).get("commands", [])}
    missing = {binding["command"] for binding in VSCODE_BINDINGS[1:]} - commands
    if missing:
        raise ConfigError(f"Codex 扩展缺少 VS Code 命令：{', '.join(sorted(missing))}")


def verify_configuration(extension, codex_keymap, vscode_keymap):
    codex_before, codex_after = prepare_keymap(codex_keymap)
    vscode_before, vscode_after = prepare_vscode_keymap(vscode_keymap)
    modes = prepare_modes(extension)
    return {
        "plan_shortcut": codex_before == codex_after,
        "new_window_plan": all(before == after for _, before, after in modes),
        "vscode_alt_k": vscode_before == vscode_after,
    }


def prepare_modes(extension):
    assets = extension / "webview" / "assets"
    host = extension / "out" / "extension.js"
    if not host.is_file() or b"commandKeybindings" not in host.read_bytes():
        raise ConfigError("此插件版本不支持内置快捷键配置，未修改任何文件")
    modules = list(assets.glob("use-collaboration-mode-*.js"))
    if len(modules) > 1:
        raise ConfigError("无法唯一确定模式资源文件，未修改任何文件")
    prepared = []
    if modules:
        path = modules[0]
        before = path.read_bytes()
        matches = list(MODE_RE.finditer(before))
        if len(matches) != 1 or b"collaborationMode" not in before:
            raise ConfigError("插件模式代码结构不兼容，未修改任何文件；需适配新版本脚本")
        match = matches[0]
        after = before[:match.start("mode")] + b"plan" + before[match.end("mode"):]
        prepared.append((path, before, after))

    command_found = False
    constants = {}
    bundled = []
    for path in sorted(assets.rglob("*.js")):
        before = path.read_bytes()
        command_found |= COMMAND.encode() in before
        if b"__webpack_modules__" not in before:
            continue
        for definition in LITERAL_MODULE_RE.finditer(before):
            fields = list(LITERAL_FIELD_RE.finditer(definition["fields"]))
            if b",".join(field.group() for field in fields) != definition["fields"]:
                continue
            values = {field["name"]: field["value"] for field in fields}
            if any(value in (b"default", b"plan") for value in values.values()):
                constants.setdefault(definition["id"], []).append(values)
        headers = list(BUNDLE_MODULE_RE.finditer(before))
        candidates = []
        for index, header in enumerate(headers):
            start = header.end()
            end = headers[index + 1].start() if index + 1 < len(headers) else len(before)
            body = before[start:end]
            if all(marker in body for marker in MODE_MARKERS):
                candidates.append((start, header, body))
        if candidates:
            bundled.append((path, before, candidates))
    if not command_found:
        raise ConfigError("此插件版本缺少 Plan 切换命令，未修改任何文件")

    hook_ids = {header["id"] for _, _, candidates in bundled for _, header, _ in candidates}
    if len(hook_ids) > 1:
        raise ConfigError("存在多个不同的协作模式模块，未修改任何文件；需适配新版本脚本")
    for path, before, candidates in bundled:
        replacements = []
        for start, header, body in candidates:
            matches = list(BUNDLE_MODE_RE.finditer(body))
            if len(matches) != 1:
                raise ConfigError(f"协作模式默认值缺失或存在歧义，未修改任何文件：{path}")
            match = matches[0]
            imports = re.compile(
                rb"(?<![\w$])(?P<alias>" + IDENTIFIER + rb")=" + re.escape(header["loader"])
                + rb"\((?P<quote>[\"'])(?P<id>[^\"'\\]+)(?P=quote)\)"
            )
            aliases = {}
            for imported in imports.finditer(body[:match.start()]):
                aliases.setdefault(imported["alias"], set()).add(imported["id"])
            if match["alias"] is not None:
                identities = aliases.get(match["alias"], set())
                if len(identities) != 1:
                    raise ConfigError(f"无法确定协作模式常量来源，未修改任何文件：{path}")
                definitions = constants.get(next(iter(identities)), [])
                values = {definition.get(match["property"]) for definition in definitions}
                valid_constant = bool(definitions) and len(values) == 1 and values <= {b"default", b"plan"}
            else:
                # A previous initialization replaced only this expression; the
                # original default constant must still be a unique import.
                defaults = []
                for identities in aliases.values():
                    if len(identities) != 1:
                        continue
                    definitions = constants.get(next(iter(identities)), [])
                    if definitions and all(definition == definitions[0] for definition in definitions):
                        defaults.extend((identity, name) for identity in identities
                                        for name, value in definitions[0].items()
                                        if value in (b"default", b"plan"))
                valid_constant = len(defaults) == 1
            if not valid_constant:
                raise ConfigError(f"协作模式常量缺失、未知或存在歧义，未修改任何文件：{path}")
            replacements.append((start + match.start("fallback"), start + match.end("fallback")))
        after = before
        for start, end in reversed(replacements):
            after = after[:start] + b'"plan"' + after[end:]
        prepared.append((path, before, after))
    if not prepared:
        raise ConfigError("无法确定协作模式资源，未修改任何文件；需适配新版本脚本")
    return prepared


def prepare_mode(extension):
    """Compatibility for callers of the original single-resource helper."""
    modes = prepare_modes(extension)
    if len(modes) != 1:
        raise ConfigError("存在多个模式资源，请使用 prepare_modes")
    return modes[0]


def transact(changes):
    """Preflight all files, then undo completed writes if a later write fails."""
    for path, before, _ in changes:
        if read_optional(path) != before:
            raise ConfigError(f"文件已被其他程序修改，请重试：{path}")
    completed = []
    try:
        for path, before, after in changes:
            atomic_write(path, after)
            completed.append((path, before, after))
            if read_optional(path) != after:
                raise ConfigError(f"写入后校验失败：{path}")
    except BaseException as exc:
        failed = []
        for path, before, after in reversed(completed):
            try:
                if read_optional(path) != after:
                    raise ConfigError("文件在写入后再次发生变化")
                atomic_write(path, before)
            except OSError as rollback_error:
                failed.append(f"{path}: {rollback_error}")
            except ConfigError as rollback_error:
                failed.append(f"{path}: {rollback_error}")
        if failed:
            raise ConfigError(f"操作失败：{exc}；回滚失败，请使用备份恢复：{'; '.join(failed)}") from exc
        raise


def create_backup(home, changes):
    backup = home / "backups" / ("das-codex-init-" + datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6])
    backup.mkdir(parents=True, exist_ok=False)
    records = []
    for index, (path, before, after) in enumerate(changes):
        filename = f"{index}-{path.name}.bak"
        if before is not None:
            (backup / filename).write_bytes(before)
        records.append({"path": str(path), "file": filename, "before_sha256": digest(before), "after_sha256": digest(after)})
    (backup / "manifest.json").write_bytes(json_bytes({"version": 1, "files": records}))
    return backup


def restore(backup):
    backup = backup.expanduser().resolve()
    manifest = load_json(backup / "manifest.json")
    if manifest.get("version") != 1 or not isinstance(manifest.get("files"), list):
        raise ConfigError("不支持的备份格式")
    changes = []
    for record in manifest["files"]:
        path = Path(record["path"])
        filename = record["file"]
        if not path.is_absolute() or Path(filename).name != filename:
            raise ConfigError("备份包含无效路径")
        bundled_asset = (
            path.suffix == ".js" and re.fullmatch(r"\d+\.[0-9a-f]+\.js", path.name) is not None
            and any(parent.name == "assets" and parent.parent.name == "webview" for parent in path.parents)
        )
        if path.name != "keybindings.json" and not path.match("use-collaboration-mode-*.js") and not bundled_asset:
            raise ConfigError("备份包含未知的配置文件")
        original = (backup / filename).read_bytes() if record["before_sha256"] is not None else None
        current = read_optional(path)
        if digest(original) != record["before_sha256"]:
            raise ConfigError(f"备份校验失败：{filename}")
        if current == original:
            continue
        if digest(current) != record["after_sha256"]:
            raise ConfigError(f"文件在初始化后有其他修改，停止恢复：{path}")
        changes.append((path, current, original))
    transact(changes)
    return {"status": "restored", "backup": str(backup), "reload_required": bool(changes)}


def initialize(args):
    extension = find_extension(args.extensions_dir, args.extension_dir)
    verify_vscode_commands(extension)
    home = args.codex_home.expanduser().resolve()
    keymap_path = home / "keybindings.json"
    vscode_keymap = vscode_user_dir(args.vscode_user_dir) / "keybindings.json"
    if keymap_path.resolve() == vscode_keymap.resolve():
        raise ConfigError("Codex 与 VS Code 快捷键配置必须是不同文件")
    modes = prepare_modes(extension)
    keymap_before, keymap_after = prepare_keymap(keymap_path)
    vscode_before, vscode_after = prepare_vscode_keymap(vscode_keymap)
    changes = [(path, before, after) for path, before, after in
               [(keymap_path, keymap_before, keymap_after), (vscode_keymap, vscode_before, vscode_after), *modes]
               if before != after]
    result = {
        "status": "needs-initialization" if changes else "configured",
        "extension": str(extension), "version": package_version(extension),
        "shortcut": KEY, "command": COMMAND, "initial_mode": "plan",
        "keymap": str(keymap_path), "vscode_keymap": str(vscode_keymap), "alt_k": VSCODE_BINDINGS[1:],
        "pending_files": [str(item[0]) for item in changes],
        "checks": verify_configuration(extension, keymap_path, vscode_keymap),
        "reload_required": False,
    }
    if args.check:
        return result, 2 if changes else 0
    if changes:
        backup = create_backup(home, changes)
        try:
            transact(changes)
            checks = verify_configuration(extension, keymap_path, vscode_keymap)
            if not all(checks.values()):
                raise ConfigError(f"写入后仍有未完成项：{checks}")
        except (OSError, ValueError, ConfigError) as exc:
            raise ConfigError(f"{exc}；备份：{backup}") from exc
        result.update(status="configured", backup=str(backup), pending_files=[], checks=checks, reload_required=True)
    return result, 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex-home", type=Path, default=Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex"))
    parser.add_argument("--extensions-dir", type=Path, default=Path.home() / ".vscode" / "extensions")
    parser.add_argument("--extension-dir", type=Path, help="指定某个 Codex 插件安装目录")
    parser.add_argument("--vscode-user-dir", type=Path, help="包含 keybindings.json 的 VS Code 用户或 Profile 目录")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="只检查；需要初始化时退出码为 2")
    mode.add_argument("--restore", type=Path, metavar="BACKUP", help="恢复指定备份")
    args = parser.parse_args(argv)
    try:
        if args.restore is not None:
            result, code = restore(args.restore), 0
        else:
            result, code = initialize(args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return code
    except (OSError, ValueError, ConfigError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
