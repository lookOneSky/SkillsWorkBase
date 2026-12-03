#!/usr/bin/env python3
"""Configure Cursor's Alt+K shortcut and local file access on Windows."""

import argparse
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path


GLASS_COMMAND = "glass.insertSelectionIntoGlassComposer"
GLASS_EDITOR = "isGlass && glassActiveTabKind == file && editorTextFocus"
GLASS_FILE_COMMANDS = {"commands": ["editor.action.selectAll", GLASS_COMMAND]}
BINDINGS = [
    {
        "key": "alt+k",
        "command": "aichat.newchataction",
        "when": "!isGlass && editorTextFocus && editorHasSelection",
    },
    {
        "key": "alt+k",
        "command": "composer.addfilestocomposer",
        "when": "!isGlass && editorTextFocus && !editorHasSelection && (resourceScheme == file || resourceScheme == vscode-remote)",
    },
    {
        "key": "alt+k",
        "command": GLASS_COMMAND,
        "when": GLASS_EDITOR + " && editorHasSelection",
    },
    {
        "key": "alt+k",
        "command": "runCommands",
        "args": GLASS_FILE_COMMANDS,
        "when": GLASS_EDITOR + " && !editorHasSelection",
    },
]
APPLICATION_STATE = "src.vs.platform.reactivestorage.browser.reactiveStorageServiceImpl.persistentStorage.applicationUser"
READ_BOUNDARY = "cursor/agentReadBoundary"
FILE_PROTECTIONS = {"yoloOutsideWorkspaceDisabled": True, "yoloDeleteFileDisabled": False}
JSON_STRING = r'"(?:\\.|[^"\\])*"'
COMMENTS_OR_STRINGS = re.compile(JSON_STRING + r"|//[^\r\n]*|/\*.*?\*/", re.DOTALL)
TRAILING_COMMAS_OR_STRINGS = re.compile(JSON_STRING + r"|,(?=\s*[\]}])")
WHITESPACE = re.compile(r"\s*")
UTF8_BOM = b"\xef\xbb\xbf"


def parse_keymap(text):
    # Mask JSONC syntax without changing offsets into the original file.
    clean = COMMENTS_OR_STRINGS.sub(
        lambda match: re.sub(r"[^\r\n]", " ", match[0]) if match[0].startswith("/") else match[0],
        text,
    )
    strict = TRAILING_COMMAS_OR_STRINGS.sub(
        lambda match: " " if match[0] == "," and clean[:match.start()].rstrip()[-1:] not in ("", "[", "{", ",") else match[0],
        clean,
    )
    entries = json.loads(strict) if strict.strip() else []
    if not isinstance(entries, list) or any(not isinstance(entry, dict) for entry in entries):
        raise ValueError("keybindings.json 必须是快捷键对象数组")
    return entries, clean, strict


def managed_binding(entry):
    key = entry.get("key")
    command = entry.get("command")
    return (
        isinstance(key, str)
        and key.strip().lower().replace("-", "+") in {"alt+k", "alt+[keyk]"}
        and (
            any(command == binding["command"] for binding in BINDINGS if command != "runCommands")
            or command == "runCommands" and entry.get("args") == GLASS_FILE_COMMANDS
        )
    )


def prepare_keymap(before):
    text = before.decode("utf-8-sig") if before is not None else ""
    entries, clean, strict = parse_keymap(text)
    expected = [entry for entry in entries if not managed_binding(entry)] + BINDINGS
    if entries == expected:
        return before

    newline = "\r\n" if "\r\n" in text else "\n"
    if not clean.strip():
        separator = newline if text and not text.endswith("\n") else ""
        text += separator + "[" + newline + "]" + newline
        _, clean, strict = parse_keymap(text)

    decoder = json.JSONDecoder()
    position = clean.index("[") + 1
    edits = []
    indent = "    "
    for index, entry in enumerate(entries):
        start = WHITESPACE.match(clean, position).end()
        _, end = decoder.raw_decode(strict, start)
        delimiter = WHITESPACE.match(clean, end).end()
        position = delimiter + 1
        line_start = text.rfind("\n", 0, start) + 1
        indent_prefix = text[line_start:start]
        if index == 0 and indent_prefix and not indent_prefix.strip():
            indent = indent_prefix
        if managed_binding(entry):
            if clean[delimiter] == ",":
                if text[end:delimiter].strip():
                    edits.append((delimiter, delimiter + 1))
                else:
                    end = delimiter + 1
            line_end = text.find("\n", end)
            if line_end != -1 and not indent_prefix.strip() and not text[end:line_end].strip():
                start, end = line_start, line_end + 1
            edits.append((start, end))

    closing = clean.rindex("]")
    trailing = clean[:closing].rstrip().endswith(",")
    for start, end in sorted(edits, reverse=True):
        text = text[:start] + text[end:]

    _, clean, _ = parse_keymap(text)
    closing = clean.rindex("]")
    last = len(clean[:closing].rstrip()) - 1
    line_start = text.rfind("\n", 0, closing) + 1
    insert = line_start if not text[line_start:closing].strip() else closing
    prefix = text[:insert]
    if clean[last] not in "[,":
        prefix = prefix[:last + 1] + "," + prefix[last + 1:]
    if not prefix.endswith("\n"):
        prefix += newline
    body = ("," + newline).join(
        indent + json.dumps(binding, indent=indent).replace("\n", newline + indent)
        for binding in BINDINGS
    )
    updated = prefix + body + ("," if trailing else "") + newline + text[insert:]
    if parse_keymap(updated)[0] != expected:
        raise ValueError("快捷键更新结果校验失败")
    bom = UTF8_BOM if before and before.startswith(UTF8_BOM) else b""
    return bom + updated.encode("utf-8")


def read_optional(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def write_keymap(path, before, after):
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    temporary = None
    try:
        if read_optional(path) != before:
            raise ValueError(f"快捷键文件已被其他程序修改，请重试：{path}")
        if before is not None:
            with tempfile.NamedTemporaryFile(
                dir=path.parent, prefix="keybindings.das-cursor-", suffix=".bak", delete=False,
            ) as stream:
                backup = Path(stream.name)
                stream.write(before)
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".keybindings-", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(after)
        if read_optional(path) != before:
            raise ValueError(f"快捷键文件已被其他程序修改，请重试：{path}")
        temporary.replace(path)
        if read_optional(path) != after:
            raise ValueError(f"快捷键写入后校验失败：{path}")
    except (OSError, ValueError) as exc:
        if backup is not None:
            raise ValueError(f"{exc}（备份：{backup}）") from exc
        raise
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return backup


def cursor_running(user_dir):
    lock = user_dir.parent / "code.lock"
    try:
        pid = int(lock.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return False
    result = subprocess.run(
        ["tasklist.exe", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
        capture_output=True, check=True, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return result.stdout.lower().startswith((b'"cursor.exe",', b'"grok build.exe",'))


def permissions_state(connection):
    rows = dict(connection.execute(
        "SELECT key, value FROM ItemTable WHERE key IN (?, ?)", (APPLICATION_STATE, READ_BOUNDARY),
    ))
    state = json.loads(rows.get(APPLICATION_STATE, "null"))
    composer = state.get("composerState") if isinstance(state, dict) else None
    if not isinstance(composer, dict) or not any(key in composer for key in FILE_PROTECTIONS):
        raise ValueError("未识别 Cursor 文件保护设置，请在 Agents > Approvals & Execution 中检查")
    read_boundary = rows.get(READ_BOUNDARY)
    if read_boundary not in (None, "system", "workspace"):
        raise ValueError("未识别 Cursor Read Access 的存储值")
    return state, composer, read_boundary


def configure_file_access(user_dir, check):
    path = user_dir / "globalStorage" / "state.vscdb"
    with closing(sqlite3.connect(path.as_uri() + "?mode=" + ("ro" if check else "rw"), uri=True)) as db:
        if not check:
            db.execute("BEGIN IMMEDIATE")
        state, composer, read_boundary = permissions_state(db)
        protected = [key for key, default in FILE_PROTECTIONS.items() if composer.get(key, default)]
        result = {"database": str(path), "changed": False}
        pending = read_boundary == "workspace" or bool(protected)
        if pending and not check:
            if cursor_running(user_dir):
                result["status"] = "cursor-running"
                return result
            backup = {key: composer[key] for key in protected if key in composer}
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=path.parent,
                prefix="file-access.das-cursor-", suffix=".bak", delete=False,
            ) as stream:
                json.dump({"composerState": backup, READ_BOUNDARY: read_boundary}, stream)
                result["backup"] = stream.name
            with db:
                if protected:
                    composer.update(dict.fromkeys(protected, False))
                    db.execute("UPDATE ItemTable SET value = ? WHERE key = ?", (
                        json.dumps(state, ensure_ascii=False, separators=(",", ":")), APPLICATION_STATE,
                    ))
                if read_boundary == "workspace":
                    db.execute("UPDATE ItemTable SET value = ? WHERE key = ?", ("system", READ_BOUNDARY))
            result["changed"] = True
        result["status"] = "needs-configuration" if pending and check else "configured"
        return result


def main(argv=None):
    appdata = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cursor-user-dir", type=Path, default=appdata / "Cursor" / "User",
                        help="Cursor 的 User 目录")
    parser.add_argument("--profile-dir", type=Path, help="命名 Profile 的快捷键目录")
    parser.add_argument("--shortcuts-only", action="store_true", help="仅配置或检查快捷键")
    parser.add_argument("--check", action="store_true", help="只检查；需要配置时返回 2")
    args = parser.parse_args(argv)
    user_dir = args.cursor_user_dir.expanduser().resolve()
    path = (args.profile_dir or user_dir).expanduser().resolve() / "keybindings.json"
    try:
        before = read_optional(path)
        after = prepare_keymap(before)
        pending = before != after
        shortcuts = {"keybindings": str(path), "changed": False}
        if pending and not args.check:
            backup = write_keymap(path, before, after)
            shortcuts["changed"] = True
            if backup is not None:
                shortcuts["backup"] = str(backup)
        shortcuts["status"] = "needs-configuration" if pending and args.check else "configured"
        result = {"shortcuts": shortcuts}
        if not args.shortcuts_only:
            result["permissions"] = configure_file_access(user_dir, args.check)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if all(item["status"] == "configured" for item in result.values()) else 2
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
