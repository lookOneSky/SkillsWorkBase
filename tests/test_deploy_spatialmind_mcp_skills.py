from __future__ import annotations

import contextlib
import importlib.util
import io
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SCRIPT = SCRIPTS / "deploy_spatialmind_mcp_skills.py"
sys.path.insert(0, str(SCRIPTS))
SPEC = importlib.util.spec_from_file_location("deploy_spatialmind_mcp_skills", SCRIPT)
assert SPEC and SPEC.loader
deploy_mcp = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(deploy_mcp)


class DeploySpatialMindMcpSkillsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name)
        self.source = self.root / "sources" / "MCP"
        self.target = self.root / "target" / "skills" / "custom"
        self.patcher = patch.object(deploy_mcp, "MCP_SOURCE_ROOT", self.source)
        self.patcher.start()

    def tearDown(self) -> None:
        self.patcher.stop()
        self.temporary_directory.cleanup()

    def create_skill(self, name: str, *, metadata_name: str | None = None) -> Path:
        skill = self.source / name
        (skill / "agents").mkdir(parents=True)
        (skill / "SKILL.md").write_text(
            f"---\nname: {metadata_name or name}\ndescription: test\n---\n",
            encoding="utf-8",
        )
        (skill / "agents" / "openai.yaml").write_text(
            "interface:\n  display_name: test\n",
            encoding="utf-8",
        )
        (skill / "payload.txt").write_text("mcp", encoding="utf-8")
        (skill / f"{name}.zip").write_bytes(b"packaged copy")
        return skill

    def run_main(self, *arguments: str) -> int:
        argv = [
            "deploy_spatialmind_mcp_skills.py",
            "--target-dir",
            str(self.target),
            *arguments,
        ]
        with patch.object(sys, "argv", argv), contextlib.redirect_stdout(
            io.StringIO()
        ), contextlib.redirect_stderr(io.StringIO()):
            return deploy_mcp.main()

    def test_all_mcp_skills_are_installed_without_codex_metadata(self) -> None:
        self.create_skill("das-one")
        self.create_skill("das-two")

        self.assertEqual(self.run_main(), 0)

        for name in ("das-one", "das-two"):
            installed = self.target / name
            self.assertEqual(
                (installed / "payload.txt").read_text(encoding="utf-8"),
                "mcp",
            )
            self.assertFalse((installed / "agents").exists())
            self.assertFalse((installed / f"{name}.zip").exists())

    def test_existing_spatialmind_skill_is_replaced(self) -> None:
        self.create_skill("das-replace")
        stale = self.target / "das-replace"
        stale.mkdir(parents=True)
        (stale / "stale.txt").write_text("stale", encoding="utf-8")

        self.assertEqual(self.run_main(), 0)

        self.assertFalse((stale / "stale.txt").exists())
        self.assertTrue((stale / "payload.txt").is_file())

    def test_invalid_skill_does_not_block_valid_skill(self) -> None:
        self.create_skill("das-good")
        self.create_skill("das-bad", metadata_name="das-other")

        self.assertEqual(self.run_main(), 1)

        self.assertTrue((self.target / "das-good" / "payload.txt").is_file())
        self.assertFalse((self.target / "das-bad").exists())

    def test_named_missing_skill_is_skipped(self) -> None:
        self.source.mkdir(parents=True)

        self.assertEqual(self.run_main("das-missing"), 0)
        self.assertFalse((self.target / "das-missing").exists())

    def test_installed_routers_contain_four_readable_business_guides(self) -> None:
        name = deploy_mcp.skill_deployer.SPATIAL_MIND_UE_MCP
        with patch.object(deploy_mcp, "MCP_SOURCE_ROOT", ROOT / ".agents" / "skills" / "MCP"):
            self.assertEqual(self.run_main(), 0)

        manifests = [
            self.target / router / "SKILL.md"
            for router in (name, f"{name}-en")
        ]
        ue_entries = [
            entry for entry in self.target.rglob("SKILL.md")
            if entry.relative_to(self.target).parts[0].startswith(("das-ue-", "das-unreal-"))
        ]
        self.assertCountEqual(ue_entries, manifests)
        for manifest in manifests:
            with self.subTest(router=manifest.parent.name):
                links = re.findall(r"\]\(([^)]+\.md)\)", manifest.read_text(encoding="utf-8"))
                self.assertEqual(len(set(links)), 4)
                for link in links:
                    guide = manifest.parent / link
                    self.assertTrue(guide.read_text(encoding="utf-8").strip(), link)

    def test_migration_preserves_payload_other_skills_and_renamed_entries(self) -> None:
        deployer = deploy_mcp.skill_deployer
        name = deployer.SPATIAL_MIND_UE_MCP
        self.create_skill(name)
        for old_name in deployer.MERGED_UE_SKILLS:
            old = self.target / old_name
            old.mkdir(parents=True)
            (old / "SKILL.md").write_text(
                f"---\nname: {old_name}\nallowed-tools: [obj-ue-import-mcp:tool]\n---\n",
                encoding="utf-8",
            )
        local_tool = self.target / "das-ue-import-obj" / "ObjUeImport" / "das_ue_launcher.exe"
        local_tool.parent.mkdir()
        local_tool.write_bytes(b"launcher")
        manifests = {
            "unrelated": "unrelated",
            "renamed": "das-ue-weather",
            "ue-weather": "das-ue-weather",
            "ue-import-obj": "my-own-skill",
        }
        for directory_name, declared in manifests.items():
            directory = self.target / directory_name
            directory.mkdir()
            (directory / "SKILL.md").write_text(f"---\nname: {declared}\n---\n", encoding="utf-8")

        self.assertEqual(self.run_main(), 0)
        self.assertEqual(self.run_main(), 0)

        self.assertEqual(local_tool.read_bytes(), b"launcher")
        self.assertEqual(
            {entry.parent.name for entry in self.target.rglob("SKILL.md")},
            {name, "unrelated", "renamed", "ue-import-obj"},
        )

    def test_legacy_named_requests_install_the_router_once(self) -> None:
        deployer = deploy_mcp.skill_deployer
        name = deployer.SPATIAL_MIND_UE_MCP
        self.create_skill(name)
        with patch.object(deploy_mcp, "install", wraps=deploy_mcp.install) as install:
            self.assertEqual(self.run_main(*deployer.MERGED_UE_SKILLS, name), 0)

        install.assert_called_once_with(name, self.target)
        self.assertEqual(deploy_mcp.available_skills(), [name])

    def test_spatial_mind_router_stays_active_after_shared_skill_updates(self) -> None:
        deployer = deploy_mcp.skill_deployer
        name = deployer.SPATIAL_MIND_UE_MCP
        self.create_skill(name)
        shared = self.root / "shared"
        codex = self.root / "codex"
        for old_name in deployer.MERGED_UE_SKILLS:
            package = shared / old_name
            package.mkdir(parents=True)
            (package / "SKILL.md").write_text(f"---\nname: {old_name}\n---\n", encoding="utf-8")
            (package / "payload").write_bytes(b"old")

        with (
            patch.object(deployer, "SHARED_SOURCE_ROOT", shared),
            patch.object(deployer, "CLAUDE_SOURCE_ROOT", self.root / "claude"),
            patch.object(deployer, "TARGET_ROOTS", (("SpatialMind", self.target), ("Codex", codex))),
        ):
            for old_name in deployer.MERGED_UE_SKILLS:
                deployer.install(old_name)
                self.assertTrue((self.target / old_name / "SKILL.md").is_file())
            self.assertEqual(self.run_main(), 0)
            for old_name in deployer.MERGED_UE_SKILLS:
                self.assertFalse((self.target / old_name / "SKILL.md").exists())
                (shared / old_name / "payload").write_bytes(b"updated")
                deployer.install(old_name)
                self.assertTrue((codex / old_name / "SKILL.md").is_file())
                self.assertEqual((self.target / old_name / "payload").read_bytes(), b"updated")

        self.assertEqual(list(self.target.rglob("SKILL.md")), [self.target / name / "SKILL.md"])


if __name__ == "__main__":
    unittest.main()
