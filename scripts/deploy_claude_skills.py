#!/usr/bin/env python3
"""将共享 Skill 与 Claude 专用 Skill 安装到支持的 AI 客户端。"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
import uuid
from pathlib import Path


NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
FRONTMATTER_RE = re.compile(r"\A---\s*\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", re.DOTALL)
ROOT = Path(__file__).resolve().parent.parent
SHARED_SOURCE_ROOT = ROOT / ".agents" / "skills"
CLAUDE_SOURCE_ROOT = ROOT / ".claude" / "skills"
SPATIAL_MIND_UE_MCP = "das-ue-mcp"
MERGED_UE_SKILLS = ("das-ue-import-obj", "das-ue-weather")


class SkillMissing(Exception):
    """源目录中不存在该 Skill，属正常跳过。"""


class SkillInvalid(Exception):
    """Skill 存在但无法部署，需记为失败。"""


def workbuddy_config_dir() -> Path:
    """与 WorkBuddy 桌面端 getWorkbuddyConfigDir() 一致地解析配置目录。

    桌面端启动时会由 ensureWorkbuddyCustomUserDataDirEnv() 依据
    cli/product.json 的 customUserDataDir 把 WORKBUDDY_CONFIG_DIR 设为
    ~/.workbuddy-ai，因此脚本在应用进程外运行时以该目录为默认值。
    """
    for key in ("WORKBUDDY_CONFIG_DIR", "CODEBUDDY_CONFIG_DIR"):
        value = os.environ.get(key, "").strip()
        if value:
            return Path(value)
    return Path.home() / ".workbuddy-ai"


def spatial_mind_skills_dir() -> Path:
    """解析 SpatialMind 桌面端的自定义 Skill 目录。"""
    app_data = os.environ.get("APPDATA", "").strip()
    roaming = Path(app_data) if app_data else Path.home() / "AppData" / "Roaming"
    return roaming / "spatial-mind-desktop" / "skills" / "custom"


def build_target_roots() -> tuple[tuple[str, Path], ...]:
    home = Path.home()
    candidates = (
        ("Claude", home / ".claude" / "skills"),
        ("Codex", home / ".agents" / "skills"),
        ("Cursor", home / ".cursor" / "skills"),
        ("Antigravity", home / ".gemini" / "config" / "skills"),
        ("Antigravity Legacy", home / ".gemini" / "antigravity" / "skills"),
        ("WorkBuddy", workbuddy_config_dir() / "skills"),
        ("WorkBuddy Compat", home / ".codebuddy" / "skills"),
        ("WorkBuddy Legacy", home / ".workbuddy" / "skills"),
        ("SpatialMind", spatial_mind_skills_dir()),
    )
    roots: list[tuple[str, Path]] = []
    seen: set[Path] = set()
    for product, root in candidates:
        if root in seen:
            continue
        seen.add(root)
        roots.append((product, root))
    return tuple(roots)


TARGET_ROOTS = build_target_roots()

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")


def remove(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


def validate_name(name: str) -> None:
    if not NAME_RE.fullmatch(name):
        raise ValueError(f"非法 Skill 名称：{name}")


def declared_name(skill_file: Path) -> str:
    text = skill_file.read_text(encoding="utf-8-sig")
    match = FRONTMATTER_RE.match(text)
    if not match:
        raise ValueError(f"无效的 YAML frontmatter：{skill_file}")
    names = [
        line.split(":", 1)[1].strip()
        for line in match.group(1).splitlines()
        if line.startswith("name:")
    ]
    if len(names) != 1:
        raise ValueError(f"YAML frontmatter 必须且只能包含一个 name：{skill_file}")
    validate_name(names[0])
    return names[0]


def has_skill_name(directory: Path, name: str) -> bool:
    try:
        return declared_name(directory / "SKILL.md") == name
    except (OSError, UnicodeError, ValueError):
        return False


def remove_legacy_install(name: str, target_root: Path, product: str) -> None:
    if not name.startswith("das-"):
        return
    legacy = target_root / name.removeprefix("das-")
    if not has_skill_name(legacy, name):
        return
    remove(legacy)
    print(f"已清理 {product} 旧版无前缀目录：{legacy}")


def retire_spatial_mind_ue_entries(target_root: Path) -> None:
    for name in MERGED_UE_SKILLS:
        for basename in (name, name.removeprefix("das-")):
            directory = target_root / basename
            if not has_skill_name(directory, name):
                continue
            if directory.resolve() != target_root.resolve() / basename:
                raise SkillInvalid(f"旧 UE Skill 目录是链接，请检查其目标：{directory}")
            # 启动编辑器等共享 Skill 仍会使用旧 OBJ 目录内的运行程序。
            (directory / "SKILL.md").unlink(missing_ok=True)
            print(f"已将 SpatialMind 业务入口合并至 {SPATIAL_MIND_UE_MCP}：{basename}")


def install_to(
    name: str,
    source: Path,
    target_root: Path,
    product: str,
    ignored_root_names: frozenset[str] = frozenset(),
) -> None:
    target_root.mkdir(parents=True, exist_ok=True)
    target = target_root / name
    staging = target_root / f".{name}.tmp-{uuid.uuid4().hex}"
    backup = target_root / f".{name}.bak-{uuid.uuid4().hex}"
    source_resolved = source.resolve()

    def ignore(directory: str, names: list[str]) -> set[str]:
        ignored = {item for item in names if item == "__pycache__" or item.endswith(".pyc")}
        if Path(directory).resolve() == source_resolved:
            ignored.update(item for item in names if item in ignored_root_names)
            if product != "Codex" and "agents" in names:
                ignored.add("agents")
        return ignored

    shutil.copytree(source, staging, ignore=ignore)
    moved_old = False
    try:
        if target.exists() or target.is_symlink():
            target.rename(backup)
            moved_old = True
        staging.rename(target)
    except Exception:
        remove(staging)
        if moved_old and not target.exists():
            backup.rename(target)
        raise
    else:
        remove(backup)
    print(f"已安装到 {product}：{name} -> {target}")
    remove_legacy_install(name, target_root, product)


def locate_skill(name: str) -> tuple[Path, set[str]]:
    validate_name(name)
    matches = [
        (SHARED_SOURCE_ROOT / name, {product for product, _ in TARGET_ROOTS}),
        (CLAUDE_SOURCE_ROOT / name, {"Claude"}),
    ]
    matches = [
        (source, products)
        for source, products in matches
        if (source / "SKILL.md").is_file()
    ]
    if not matches:
        raise SkillMissing(f"未找到 Skill：{name}")
    if len(matches) > 1:
        raise SkillInvalid(f"Skill 同时存在于共享与 Claude 专用目录：{name}")
    return matches[0]


def install(name: str) -> None:
    source, products = locate_skill(name)
    skill_file = source / "SKILL.md"
    metadata_name = declared_name(skill_file)
    if metadata_name != name:
        raise SkillInvalid(
            f"Skill 目录名必须与 YAML name 一致：{name} != {metadata_name}"
        )
    for product, target_root in TARGET_ROOTS:
        if product in products:
            install_to(name, source, target_root, product)
            if (
                product == "SpatialMind"
                and name in MERGED_UE_SKILLS
                and has_skill_name(target_root / SPATIAL_MIND_UE_MCP, SPATIAL_MIND_UE_MCP)
            ):
                retire_spatial_mind_ue_entries(target_root)
            continue
        target = target_root / name
        if target.exists() or target.is_symlink():
            remove(target)
            print(f"已清理 {product} 不适用的 Skill：{name} -> {target}")
        remove_legacy_install(name, target_root, product)


def uninstall(name: str) -> None:
    validate_name(name)
    for product, target_root in TARGET_ROOTS:
        target = target_root / name
        if not (target.exists() or target.is_symlink()):
            print(f"{product} 未安装：{name}")
            remove_legacy_install(name, target_root, product)
            continue
        remove(target)
        print(f"已从 {product} 卸载：{name} -> {target}")
        remove_legacy_install(name, target_root, product)


def available_skills() -> list[str]:
    """列出两个源根下含 SKILL.md 的目录名；具体校验留给 install/uninstall 逐个处理。"""
    source_roots = [
        root
        for root in (SHARED_SOURCE_ROOT, CLAUDE_SOURCE_ROOT)
        if root.is_dir()
    ]
    if not source_roots:
        raise FileNotFoundError(
            f"未找到 Skill 目录：{SHARED_SOURCE_ROOT} 或 {CLAUDE_SOURCE_ROOT}"
        )
    names = {
        path.name
        for source_root in source_roots
        for path in source_root.iterdir()
        if (path / "SKILL.md").is_file()
    }
    return sorted(names)


def read_key() -> str:
    if sys.platform == "win32" and sys.stdin.isatty():
        import msvcrt

        while True:
            key = msvcrt.getwch()
            if key in {"\x00", "\xe0"}:
                msvcrt.getwch()
                continue
            print(key)
            return key
    return input().strip()


def choose_action() -> str | None:
    print("Claude/Codex/Cursor/Antigravity/WorkBuddy/SpatialMind 用户级 Skill 部署工具")
    print(f"共享 Skill 源：{SHARED_SOURCE_ROOT}")
    print(f"Claude 专用 Skill 源：{CLAUDE_SOURCE_ROOT}")
    for product, target_root in TARGET_ROOTS:
        print(f"{product} 目标目录：{target_root}")
    print("[1] 安装或更新全部")
    print("[2] 卸载全部")
    print("[0] 退出")
    while True:
        print("请选择操作：", end="", flush=True)
        choice = read_key().lower()
        if choice in {"1", "i"}:
            return "install"
        if choice in {"2", "u"}:
            return "uninstall"
        if choice in {"0", "q"}:
            return None
        print("无效按键，请按 1、2 或 0。")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skills", nargs="*", help="Skill 名称；省略时处理全部")
    parser.add_argument(
        "--action",
        choices=("install", "uninstall"),
        help="直接指定操作；省略时显示按键菜单",
    )
    args = parser.parse_args()

    action = args.action or choose_action()
    if action is None:
        print("已退出，未做更改。")
        return 0

    names = args.skills or available_skills()
    if not names:
        print("没有找到可处理的 Skill，未做更改。")
        return 0

    operation = install if action == "install" else uninstall
    succeeded: list[str] = []
    skipped: list[str] = []
    failed: list[str] = []
    for name in names:
        try:
            operation(name)
        except SkillMissing as error:
            skipped.append(name)
            print(f"已跳过（源中不存在）：{error}")
        except (SkillInvalid, ValueError, OSError, UnicodeError) as error:
            failed.append(f"{name}：{error}")
            sys.stdout.flush()
            print(f"已跳过（处理失败）：{name}：{error}", file=sys.stderr)
        else:
            succeeded.append(name)

    print(
        f"汇总：成功 {len(succeeded)} 个 / 跳过 {len(skipped)} 个 / 失败 {len(failed)} 个"
    )
    for failure in failed:
        print(f"失败：{failure}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
