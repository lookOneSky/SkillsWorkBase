import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).parent
SPEC = importlib.util.spec_from_file_location("configure_codex", ROOT / "configure_codex.py")
cfg = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cfg)
ORIGINAL = b'export function mode(){let N=M?.mode??v??`default`;return {collaborationMode:N};}\n'
RSPACK_HOOK = (
    b'export const __rspack_esm_ids=[123];export const __webpack_modules__={'
    b'Hook(e,t,n){var c=n("ModeValues");function useMode(){'
    b'let F={model:null,reasoningEffort:null},Q=null,q=null,L=Q?.mode??q??c.C;'
    b'logger.error("Failed to set collaboration mode");'
    b'return {modelSettings:F,collaborationMode:L,update:()=>'
    b'api.updateThreadSettingsForNextTurn("id",{collaborationMode:L})};}}};\n'
)
RSPACK_DEFAULTS = (
    b'export const __rspack_esm_ids=[456];export const __webpack_modules__={'
    b'ModeValues(e,t,n){n.d(t,{},{C:"default",Y:"explicitRequestOnly"})}};\n'
)
ALT_K_BINDINGS = [
    {"key": "alt+k", "command": "-claude-vscode.insertAtMention", "when": "editorTextFocus"},
    {
        "key": "alt+k",
        "command": "chatgpt.addToThread",
        "when": "editorTextFocus && editorHasSelection && resourceScheme == file",
    },
    {
        "key": "alt+k",
        "command": "chatgpt.addFileToThread",
        "when": "editorTextFocus && !editorHasSelection && resourceScheme == file",
    },
]


class ConfigureCodexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="das-codex-test-")
        self.root = Path(self.tmp.name)
        assert self.root.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
        self.addCleanup(self.tmp.cleanup)
        self.extensions = self.root / "extensions"
        self.extension = self.extensions / "openai.chatgpt-1.2.3"
        self.assets = self.extension / "webview" / "assets"
        self.assets.mkdir(parents=True)
        (self.extension / "out").mkdir()
        (self.extension / "out" / "extension.js").write_bytes(b"commandKeybindings")
        (self.assets / "src-registry.js").write_bytes(b"composer.togglePlanMode")
        self.module = self.assets / "use-collaboration-mode-fixture.js"
        self.module.write_bytes(ORIGINAL)
        self.package = self.extension / "package.json"
        self.package.write_bytes(cfg.json_bytes({
            "publisher": "openai",
            "name": "chatgpt",
            "version": "1.2.3",
            "contributes": {
                "commands": [{"command": binding["command"]} for binding in ALT_K_BINDINGS[1:]],
            },
        }))
        (self.extensions / "extensions.json").write_bytes(cfg.json_bytes([{"identifier": {"id": "openai.chatgpt"}, "relativeLocation": self.extension.name}]))
        self.home = self.root / "home"
        self.keymap = self.home / "keybindings.json"
        appdata = self.root / "appdata"
        self.vscode_keymap = appdata / "Code" / "User" / "keybindings.json"
        appdata_patch = patch.dict(cfg.os.environ, {"APPDATA": str(appdata)})
        appdata_patch.start()
        self.addCleanup(appdata_patch.stop)
        self.args = ["--extensions-dir", str(self.extensions), "--codex-home", str(self.home)]

    def run_cli(self, *extra):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = cfg.main(self.args + list(extra))
        return code, output.getvalue()

    def set_keymap(self, entries):
        self.home.mkdir(exist_ok=True)
        self.keymap.write_bytes(cfg.json_bytes(entries))

    def set_vscode_keymap(self, content):
        self.vscode_keymap.parent.mkdir(parents=True, exist_ok=True)
        self.vscode_keymap.write_bytes(content)

    def set_rspack_assets(self):
        self.module.unlink()
        (self.assets / "src-registry.js").unlink()
        chunks = self.assets / "async"
        chunks.mkdir()
        (chunks / "120000.abc123.js").write_bytes(b'const command="composer.togglePlanMode";')
        defaults = chunks / "120001.def456.js"
        defaults.write_bytes(RSPACK_DEFAULTS)
        hooks = [chunks / "120002.abc456.js", chunks / "120003.def123.js"]
        for path in hooks:
            path.write_bytes(RSPACK_HOOK)
        unrelated = chunks / "120004.abc789.js"
        unrelated.write_bytes(b'let x=y?.mode??z??"default";')
        return defaults, hooks, unrelated

    def test_rspack_duplicate_hooks_initialize_check_and_restore(self):
        defaults, hooks, unrelated = self.set_rspack_assets()
        original = {path: path.read_bytes() for path in (defaults, *hooks, unrelated)}
        code, output = self.run_cli("--check")
        self.assertEqual(code, 2, output)
        expected_paths = {str(path) for path in (self.keymap, self.vscode_keymap, *hooks)}
        self.assertEqual(set(json.loads(output)["pending_files"]), expected_paths)
        self.assertFalse(self.home.exists())
        self.assertFalse(self.vscode_keymap.exists())
        self.assertEqual(original, {path: path.read_bytes() for path in original})

        code, output = self.run_cli()
        self.assertEqual(code, 0, output)
        result = json.loads(output)
        self.assertTrue(all(result["checks"].values()))
        for path in hooks:
            self.assertIn(b'L=Q?.mode??q??"plan"', path.read_bytes())
        self.assertEqual(defaults.read_bytes(), original[defaults])
        self.assertEqual(unrelated.read_bytes(), original[unrelated])
        manifest = cfg.load_json(Path(result["backup"]) / "manifest.json")
        self.assertEqual({entry["path"] for entry in manifest["files"]}, expected_paths)

        code, output = self.run_cli("--check")
        self.assertEqual(code, 0, output)
        self.assertEqual(json.loads(output)["pending_files"], [])
        before_repeat = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in (*hooks, self.keymap)}
        code, output = self.run_cli()
        self.assertEqual(code, 0, output)
        self.assertNotIn("backup", json.loads(output))
        self.assertEqual(before_repeat, {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in before_repeat})

        code, output = self.run_cli("--restore", result["backup"])
        self.assertEqual(code, 0, output)
        self.assertFalse(self.keymap.exists())
        self.assertFalse(self.vscode_keymap.exists())
        self.assertEqual(original, {path: path.read_bytes() for path in original})

    def test_rspack_unknown_default_constant_stops_before_writing(self):
        defaults, hooks, _ = self.set_rspack_assets()
        defaults.write_bytes(RSPACK_DEFAULTS.replace(b'C:"default"', b'C:"unknown"'))
        code, output = self.run_cli()
        self.assertEqual(code, 1, output)
        self.assertFalse(self.home.exists())
        self.assertTrue(all(path.read_bytes() == RSPACK_HOOK for path in hooks))

    def test_rspack_missing_default_module_stops_before_writing(self):
        defaults, hooks, _ = self.set_rspack_assets()
        defaults.unlink()
        code, output = self.run_cli()
        self.assertEqual(code, 1, output)
        self.assertFalse(self.home.exists())
        self.assertTrue(all(path.read_bytes() == RSPACK_HOOK for path in hooks))

    def test_rspack_ambiguous_hook_stops_before_writing(self):
        _, hooks, _ = self.set_rspack_assets()
        ambiguous = RSPACK_HOOK.replace(b'L=Q?.mode??q??c.C;', b'L=Q?.mode??q??c.C,X=Y?.mode??Z??c.C;')
        hooks[1].write_bytes(ambiguous)
        code, output = self.run_cli()
        self.assertEqual(code, 1, output)
        self.assertFalse(self.home.exists())
        self.assertEqual(hooks[0].read_bytes(), RSPACK_HOOK)
        self.assertEqual(hooks[1].read_bytes(), ambiguous)

    def test_initialize_and_restore_exact_bytes(self):
        self.set_keymap([{"command": "newTask", "key": "Ctrl+Alt+N", "version": 1}])
        before = self.keymap.read_bytes()
        code, output = self.run_cli()
        self.assertEqual(code, 0, output)
        result = json.loads(output)
        entries = cfg.load_json(self.keymap)
        self.assertEqual(entries[0], {"command": "newTask", "key": "Ctrl+Alt+N", "version": 1})
        self.assertEqual(entries[-1], {"command": cfg.COMMAND, "key": cfg.KEY})
        self.assertEqual(cfg.load_json(self.vscode_keymap), ALT_K_BINDINGS)
        self.assertTrue(all(result["checks"].values()))
        self.assertNotEqual(self.module.read_bytes(), ORIGINAL)
        self.assertTrue(result["reload_required"])
        code, output = self.run_cli("--restore", result["backup"])
        self.assertEqual(code, 0, output)
        self.assertEqual(self.module.read_bytes(), ORIGINAL)
        self.assertEqual(self.keymap.read_bytes(), before)
        self.assertFalse(self.vscode_keymap.exists())

    def test_repeat_execution_does_not_write_or_create_backup(self):
        code, output = self.run_cli()
        self.assertEqual(code, 0, output)
        before = {
            path: (path.read_bytes(), path.stat().st_mtime_ns)
            for path in (self.keymap, self.vscode_keymap, self.module)
        }
        backups = list((self.home / "backups").iterdir())
        code, output = self.run_cli()
        self.assertEqual(code, 0, output)
        self.assertNotIn("backup", json.loads(output))
        self.assertEqual(backups, list((self.home / "backups").iterdir()))
        self.assertEqual(before, {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in before})

    def test_new_keymap_is_removed_on_restore(self):
        code, output = self.run_cli()
        self.assertEqual(code, 0, output)
        backup = json.loads(output)["backup"]
        code, output = self.run_cli("--restore", backup)
        self.assertEqual(code, 0, output)
        self.assertFalse(self.keymap.exists())
        self.assertFalse(self.vscode_keymap.exists())
        self.assertEqual(self.module.read_bytes(), ORIGINAL)

    def test_key_conflict_stops_before_any_write(self):
        self.set_keymap([{"command": "newTask", "key": "Tab+Shift"}])
        before = self.keymap.read_bytes()
        code, output = self.run_cli()
        self.assertEqual(code, 1, output)
        self.assertEqual(self.keymap.read_bytes(), before)
        self.assertEqual(self.module.read_bytes(), ORIGINAL)
        self.assertFalse((self.home / "backups").exists())

    def test_invalid_json_stops_before_any_write(self):
        self.home.mkdir()
        self.keymap.write_bytes(b"[{invalid json}]")
        code, output = self.run_cli()
        self.assertEqual(code, 1, output)
        self.assertEqual(self.module.read_bytes(), ORIGINAL)
        self.assertEqual(self.keymap.read_bytes(), b"[{invalid json}]")

    def test_unknown_plugin_structure_is_not_patched(self):
        self.module.write_bytes(b"new code structure")
        code, output = self.run_cli()
        self.assertEqual(code, 1, output)
        self.assertEqual(self.module.read_bytes(), b"new code structure")
        self.assertFalse(self.home.exists())
        self.assertFalse(self.vscode_keymap.exists())

    def test_failed_second_write_rolls_back_first(self):
        original_write = cfg.atomic_write
        def failing_write(path, data):
            if path == self.module:
                raise PermissionError("simulated locked plugin")
            return original_write(path, data)
        with patch.object(cfg, "atomic_write", side_effect=failing_write):
            code, output = self.run_cli()
        self.assertEqual(code, 1, output)
        self.assertFalse(self.keymap.exists())
        self.assertFalse(self.vscode_keymap.exists())
        self.assertEqual(self.module.read_bytes(), ORIGINAL)
        self.assertEqual(len(list((self.home / "backups").iterdir())), 1)

    def test_restore_preserves_changes_made_after_initialization(self):
        code, output = self.run_cli()
        self.assertEqual(code, 0, output)
        backup = json.loads(output)["backup"]
        current_mode = self.module.read_bytes()
        entries = cfg.load_json(self.keymap) + [{"command": "newTask", "key": "Ctrl+N"}]
        self.keymap.write_bytes(cfg.json_bytes(entries))
        code, output = self.run_cli("--restore", backup)
        self.assertEqual(code, 1, output)
        self.assertEqual(cfg.load_json(self.keymap), entries)
        self.assertEqual(self.module.read_bytes(), current_mode)

    def test_registered_version_is_selected(self):
        (self.extensions / "openai.chatgpt-999.0.0").mkdir()
        code, output = self.run_cli()
        self.assertEqual(code, 0, output)
        self.assertEqual(json.loads(output)["extension"], str(self.extension))

    def test_check_never_writes_and_reports_pending_configuration(self):
        code, output = self.run_cli("--check")
        self.assertEqual(code, 2, output)
        self.assertFalse(self.home.exists())
        self.assertEqual(self.module.read_bytes(), ORIGINAL)
        self.assertEqual(self.run_cli()[0], 0)
        code, output = self.run_cli("--check")
        self.assertEqual(code, 0, output)
        self.assertEqual(json.loads(output)["pending_files"], [])

    def test_other_plan_binding_is_preserved_and_null_binding_removed(self):
        self.set_keymap([{"command": cfg.COMMAND, "key": "Ctrl+Alt+P"}, {"command": cfg.COMMAND, "key": None}])
        code, output = self.run_cli()
        self.assertEqual(code, 0, output)
        self.assertEqual(cfg.load_json(self.keymap), [{"command": cfg.COMMAND, "key": "Ctrl+Alt+P"}, {"command": cfg.COMMAND, "key": cfg.KEY}])

    def test_renamed_minified_variables_are_supported(self):
        renamed = ORIGINAL.replace(b'N=M?.mode??v??`default`', b'selected=$thread?.mode??$draft??"default"')
        self.assertNotEqual(renamed, ORIGINAL)
        self.module.write_bytes(renamed)
        code, output = self.run_cli()
        self.assertEqual(code, 0, output)
        self.assertIn(b'selected=$thread?.mode??$draft??"plan"', self.module.read_bytes())

    def test_alt_k_force_migrates_editor_shortcuts_and_restores_exact_jsonc(self):
        preserved = (
            b'    {"key":"shift+alt+k","command":"keybindings.editor.recordSearchKeys"},\r\n'
            b'    {"key":"alt+k","command":"-keybindings.editor.recordSearchKeys"},\r\n'
            b'    {"key":"alt+k","command":"custom.editor","when":"editorTextFocus"},\r\n'
            b'    {"key":"ctrl+k","command":"chatgpt.addToThread",'
            b'"args":{"text":"https://example.test/x",},}, /* keep */\r\n'
        )
        before = (
            b"\xef\xbb\xbf// VS Code user shortcuts\r\n[\r\n"
            + preserved
            + b'    {"key":"alt+k","command":"-claude-vscode.insertAtMention"},\r\n'
              b'    {"key":"Alt+K","command":"claude-vscode.insertAtMention"},\r\n'
              b'    {"key":"alt+k","command":"antigravity.insertSnippet","when":"editorHasSelection"},\r\n'
              b'    {"key":"alt+k","command":"antigravity.addFileToChat"},\r\n'
              b'    {"key":"alt+k","command":"chatgpt.addToThread"},\r\n'
              b'    {"key":"alt+k","command":"-chatgpt.addFileToThread"},\r\n'
              b"] // end of bindings\r\n"
        )
        self.set_vscode_keymap(before)
        code, output = self.run_cli("--check")
        self.assertEqual(code, 2, output)
        self.assertFalse(json.loads(output)["checks"]["vscode_alt_k"])
        self.assertEqual(self.vscode_keymap.read_bytes(), before)
        self.assertFalse(self.home.exists())

        code, output = self.run_cli()
        self.assertEqual(code, 0, output)
        result = json.loads(output)
        self.assertTrue(result["checks"]["vscode_alt_k"])
        after = self.vscode_keymap.read_bytes()
        self.assertTrue(after.startswith(b"\xef\xbb\xbf// VS Code user shortcuts\r\n[\r\n"))
        self.assertIn(preserved, after)
        self.assertTrue(after.endswith(b"] // end of bindings\r\n"))
        self.assertNotIn(b"\n", after.replace(b"\r\n", b""))
        new_bindings = after[after.index(preserved) + len(preserved):after.rindex(b"]")]
        self.assertEqual(json.loads(b"[" + new_bindings + b"]"), ALT_K_BINDINGS)

        backup = Path(result["backup"])
        manifest = cfg.load_json(backup / "manifest.json")
        record = next(entry for entry in manifest["files"] if entry["path"] == str(self.vscode_keymap))
        self.assertEqual((backup / record["file"]).read_bytes(), before)
        code, output = self.run_cli("--check")
        self.assertEqual(code, 0, output)
        self.assertTrue(json.loads(output)["checks"]["vscode_alt_k"])
        code, output = self.run_cli()
        self.assertEqual(code, 0, output)
        self.assertNotIn("backup", json.loads(output))
        self.assertEqual(self.vscode_keymap.read_bytes(), after)

        code, output = self.run_cli("--restore", str(backup))
        self.assertEqual(code, 0, output)
        self.assertEqual(self.vscode_keymap.read_bytes(), before)

    def test_vscode_user_dir_targets_only_selected_profile(self):
        profile = self.root / "profile"
        code, output = self.run_cli("--vscode-user-dir", str(profile))
        self.assertEqual(code, 0, output)
        self.assertFalse(self.vscode_keymap.exists())
        self.assertEqual(cfg.load_json(profile / "keybindings.json"), ALT_K_BINDINGS)
        self.assertEqual(self.run_cli("--vscode-user-dir", str(profile), "--check")[0], 0)

    def test_invalid_vscode_jsonc_stops_before_writing_any_settings(self):
        before = b'[{"key":"alt+k", /* unterminated'
        self.set_vscode_keymap(before)
        for options in ((), ("--check",)):
            with self.subTest(options=options):
                code, output = self.run_cli(*options)
                self.assertEqual(code, 1, output)
                self.assertEqual(self.vscode_keymap.read_bytes(), before)
                self.assertFalse(self.home.exists())
                self.assertEqual(self.module.read_bytes(), ORIGINAL)

    def test_missing_vscode_command_stops_before_any_write(self):
        for binding in ALT_K_BINDINGS[1:]:
            missing = binding["command"]
            with self.subTest(missing=missing):
                package = cfg.load_json(self.package)
                package["contributes"]["commands"] = [
                    {"command": other["command"]} for other in ALT_K_BINDINGS[1:] if other["command"] != missing
                ]
                self.package.write_bytes(cfg.json_bytes(package))
                code, output = self.run_cli()
                self.assertEqual(code, 1, output)
                self.assertIn(missing, json.loads(output)["error"])
                self.assertFalse(self.home.exists())
                self.assertFalse(self.vscode_keymap.exists())
                self.assertEqual(self.module.read_bytes(), ORIGINAL)

    def test_legacy_vscode_keybindings_backup_can_still_be_restored(self):
        self.vscode_keymap.parent.mkdir(parents=True)
        before = b"[]"
        after = b'[{"key":"alt+k","command":"chatgpt.addToThread"}]'
        backup = cfg.create_backup(self.home, [(self.vscode_keymap, before, after)])
        self.vscode_keymap.write_bytes(after)
        code, output = self.run_cli("--restore", str(backup))
        self.assertEqual(code, 0, output)
        self.assertEqual(self.vscode_keymap.read_bytes(), before)

    def test_post_write_verification_failure_reports_recoverable_backup(self):
        original_verify = cfg.verify_configuration
        calls = 0
        def failing_verification(*args):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise cfg.ConfigError("simulated post-write verification failure")
            return original_verify(*args)
        with patch.object(cfg, "verify_configuration", side_effect=failing_verification):
            code, output = self.run_cli()
        self.assertEqual(code, 1, output)
        result = json.loads(output)
        self.assertEqual(result["status"], "failed")
        backup = next((self.home / "backups").iterdir())
        self.assertIn(str(backup), result["error"])
        self.assertIn("simulated post-write verification failure", result["error"])
        code, output = self.run_cli("--restore", str(backup))
        self.assertEqual(code, 0, output)
        self.assertFalse(self.keymap.exists())
        self.assertFalse(self.vscode_keymap.exists())
        self.assertEqual(self.module.read_bytes(), ORIGINAL)


if __name__ == "__main__":
    unittest.main(verbosity=2)
