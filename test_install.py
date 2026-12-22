"""Exercise the installer offline with disposable T3 settings."""

import contextlib
import json
import os
import runpy
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parent


class DotTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Stub the terminal dependency so tests never start Codex.
        with patch.dict(sys.modules, {"pyte": object()}):
            cls.dot = runpy.run_path(str(ROOT / "dot-acp"))

    def parse(self, text):
        return self.dot["user_text"]([{"type": "text", "text": text}])

    def test_quoted_reply_omits_metadata(self):
        citation = {"version": 1, "text": "Quoted", "comment": "Reply", "prefix": "private" * 200}
        payload = json.dumps([{"id": "assistant-quote-1", "citation": citation}])
        message = ("[assistant-quote-1]\n\n<assistant_citations>\nThe following references\n"
                   + payload + "\n</assistant_citations>")
        self.assertEqual(self.parse(message), "> Quoted\n\nReply")

    def test_only_current_turn_survives_handoff(self):
        message = "Context handoff (prior conversation)\n[Historical user] private\n\nUser message:\nHello"
        self.assertEqual(self.parse(message), "Hello")
        for bad in (message + "\n\nUser message:\nAmbiguous", "[assistant-quote-1]", "Hi\x1b",
                    "<runtime_info>Private</runtime_info>", "[Attached image]"):
            with self.subTest(text=bad), self.assertRaises(self.dot["DotError"]):
                self.parse(bad)

    def test_wrong_conversation_is_rejected(self):
        footer = self.dot["footer"]
        for hint in ("⌃c to close", "^c to close"):
            with self.subTest(hint=hint):
                status = "Dot · idle  " + hint
                self.assertFalse(footer(["Another Dot", status]))
                self.assertEqual(footer(["Felix's Dot", status]), status)
        self.assertFalse(footer(["Felix's Dot", "Dot · idle"]))

    def relay(self, history, response, message="new question"):
        """Run the relay against synthetic terminal screens and a virtual clock."""
        dot = self.dot["relay"].__globals__
        state = {"time": 0.0, "stage": 0, "text": "", "writes": [], "submitted": None}

        class Screen:
            @property
            def display(self):
                stage = state["stage"]
                if stage == 0:
                    return [dot["EMPTY"], "for agents"]
                if stage == 1:
                    return ["› /dot", "open your Dot conversation"]
                rows, status = history, dot["IDLE"]
                composer = dot["EMPTY"] if stage in (2, 4) else "› " + state["text"]
                if stage == 4:
                    rows, status = response(state, history, state["time"] - state["submitted"])
                return rows + [composer, dot["NAME"], status + " ⌃c to close"]

        @contextlib.contextmanager
        def terminal():
            yield 7, Screen(), None

        def select(*args):
            state["time"] += 0.2
            return [], [], []

        def write(fd, data):
            state["writes"].append(data)
            if data == b"/dot":
                state["stage"] = 1
            elif data == b"\r":
                if state["stage"] == 1:
                    state["stage"] = 2
                else:
                    state["stage"], state["submitted"] = 4, state["time"]
            else:
                state["text"] += data[6:-6].decode()
                state["stage"] = 3
            return len(data)

        with patch.dict(dot, {"terminal": terminal}), patch.object(dot["select"], "select", select), \
             patch.object(dot["os"], "write", write), patch.object(dot["time"], "monotonic", lambda: state["time"]):
            try:
                result = dot["relay"](message, threading.Event())
            except dot["DotError"] as exc:
                result = exc
        return result, state

    def test_relay_pending_and_replies(self):
        row = lambda author, text: [f"12:00 {author} │ {text}"]
        history = row("you", "old question") + row("dot", "old answer")
        pending = history + row("you", "pending first") + ["       │ wrapped", "       │ Read 12:00"] + row("you", "pending second")
        for message in ("pending first wrapped", "pending second"):
            with self.subTest(message=message):
                result, state = self.relay(pending, None, message)
                self.assertIn("already visible", result)
                self.assertEqual(state["writes"], [b"/dot", b"\r"])
        for late_first in (True, False):
            def ambiguous(state, history, elapsed):
                late = row("dot", "unattributed answer")
                new = row("you", state["text"])
                return history + (late + new if late_first else new + late), "Dot · idle"
            result, state = self.relay(pending, ambiguous)
            self.assertIn("can't tell which message", result)
            self.assertNotIn("unattributed answer", result)
            self.assertEqual(state["text"], "new question")
        for answer in ("new answer", "old answer"):
            result, _ = self.relay(history, lambda state, history, elapsed: (
                history + row("you", state["text"]) + row("dot", answer), "Dot · idle"))
            self.assertEqual(result, answer)

    def test_relay_timeouts(self):
        history = ["12:00 you │ old", "12:00 dot │ answer"]
        def response(state, history, elapsed, busy=False, echo=True):
            rows = history + (["12:01 you │ " + state["text"]] if echo else [])
            return rows, "Dot · busy" if busy and 40 <= elapsed < 50 else "Dot · idle"
        for busy in (False, True):
            result, state = self.relay(history, lambda s, h, t: response(s, h, t, busy=busy))
            self.assertIn("idle for 60 seconds", result)
            self.assertGreaterEqual(state["time"] - state["submitted"], 110 if busy else 60)
        result, state = self.relay(history, lambda s, h, t: response(s, h, t, echo=False))
        self.assertIsInstance(result, self.dot["DotError"])
        self.assertIn("Could not verify that your message appeared", str(result))
        self.assertGreaterEqual(state["time"] - state["submitted"], 600)


class InstallerTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="t3 test ")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.data = self.home / ".t3/userdata"
        self.data.mkdir(parents=True)
        self.settings = self.data / "settings.json"
        self.dot = self.home / ".local/share/t3-dot"
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.env = {"HOME": str(self.home), "PATH": str(self.bin), "UV_OFFLINE": "1"}
        self.original = {
            "defaultTheme": "light",
            "favorites": [{"provider": "custom", "model": "old"}],
            "providerInstances": {"custom": {"config": {"local": True}}},
            "other": {"keep": [1, 2]},
        }
        self.settings.write_text(json.dumps(self.original))
        for name in ("codex", "devin"):
            self.executable(name, "exit 1")
        self.executable("uv", """
set -eu
case "$1" in
    venv)
        for dest in "$@"; do :; done
        /bin/mkdir -p "$dest/bin"
        printf '#!/bin/sh\\nexit 0\\n' > "$dest/bin/python"
        /bin/chmod 700 "$dest/bin/python"
        ;;
    pip) test "$2" = install ;;
    *) exit 1 ;;
esac
""")

    def executable(self, name, script):
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + script + "\n")
        path.chmod(0o700)

    def install(self, *args, success=True):
        result = subprocess.run(
            [sys.executable, "-B", str(ROOT / "install.py"), *args],
            env=self.env, cwd=self.home, text=True, capture_output=True, timeout=15,
        )
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)

    def snapshot(self):
        return {p.relative_to(self.home): p.read_bytes() if p.is_file() else None
                for p in self.home.rglob("*")}

    def test_dry_run_writes_nothing(self):
        before = self.snapshot()
        self.install("--dry-run")
        self.assertEqual(self.snapshot(), before)

    def test_install_and_repeat(self):
        self.install()
        settings = json.loads(self.settings.read_text())
        self.assertEqual(settings["favorites"], json.loads((ROOT / "config.json").read_text())["favorites"])
        self.assertEqual(settings["other"], self.original["other"])
        self.assertEqual(settings["defaultTheme"], "dracula")
        providers = settings["providerInstances"]
        self.assertEqual(providers["custom"], self.original["providerInstances"]["custom"])
        self.assertIn("acpRegistry_devin", providers)
        cloud = providers["acpRegistry_devin_cloud"]["config"]
        self.assertEqual(cloud["commandPath"], str(self.bin / "devin"))
        self.assertEqual(cloud["commandArgs"], ["acp", "--cloud"])
        dot = providers["acpRegistry_felix_dot"]
        self.assertEqual(dot["config"]["commandPath"], str(self.dot / ".venv/bin/python"))
        self.assertEqual(dot["config"]["commandArgs"], [
            "-I", str(self.dot / "dot-acp"), "--codex", str(self.bin / "codex"),
            "--name", dot["displayName"],
        ])
        self.assertEqual((self.dot / "dot-acp").read_bytes(), (ROOT / "dot-acp").read_bytes())
        for name in ("dracula.json", "dracula.webp"):
            self.assertEqual((self.data / "themes" / name).read_bytes(), (ROOT / name).read_bytes())
        installed = self.snapshot()
        self.install()
        self.assertEqual(self.snapshot(), installed)

    def test_restore_after_repeat(self):
        themes = self.data / "themes"
        themes.mkdir()
        (themes / "dracula.json").write_text('{"name":"Previous"}')
        self.dot.mkdir(parents=True)
        (self.dot / "dot-acp").write_text("# previous provider")
        self.install()
        self.install()
        self.install("--restore")
        self.assertEqual(json.loads(self.settings.read_text()), self.original)
        self.assertEqual((themes / "dracula.json").read_text(), '{"name":"Previous"}')
        self.assertFalse((themes / "dracula.webp").exists())
        self.assertEqual((self.dot / "dot-acp").read_text(), "# previous provider")

    def test_restore_refuses_later_edits(self):
        self.install()
        self.settings.write_text('{"changed": true}')
        before = self.snapshot()
        self.install("--restore", success=False)
        self.assertEqual(self.snapshot(), before)

    def test_missing_devin_keeps_existing_cloud(self):
        (self.bin / "devin").unlink()
        cloud = {"enabled": False, "config": {"commandPath": str(self.home / "missing")}}
        self.original["providerInstances"]["acpRegistry_devin_cloud"] = cloud
        self.settings.write_text(json.dumps(self.original))
        self.install()
        result = json.loads(self.settings.read_text())["providerInstances"]
        self.assertEqual(result["acpRegistry_devin_cloud"], cloud)

    def test_sync_pulls_and_applies_a_new_commit(self):
        source, dest = self.home / "source", self.home / "clone"
        source.mkdir()
        for name in ("install.py", "config.json", "dot-acp", "dracula.json", "dracula.webp"):
            shutil.copyfile(ROOT / name, source / name)
        git = shutil.which("git")
        self.env["PATH"] += os.pathsep + str(Path(git).parent) + os.pathsep + os.defpath
        self.env["GIT_CONFIG_NOSYSTEM"] = "1"

        def run(*args, cwd=source, ok=True):
            proc = subprocess.run(args, env=self.env, cwd=cwd, text=True, capture_output=True, timeout=20)
            self.assertEqual(proc.returncode == 0, ok, proc.stdout + proc.stderr)

        run(git, "init")
        run(git, "config", "user.name", "Test")
        run(git, "config", "user.email", "test@example.invalid")
        run(git, "add", ".")
        run(git, "commit", "-m", "Original")
        run(git, "clone", str(source), str(dest))
        config = json.loads((source / "config.json").read_text())
        config["favorites"].reverse()
        (source / "config.json").write_text(json.dumps(config))
        run(git, "commit", "-am", "Reverse favorites")
        run(sys.executable, "install.py", "--sync", cwd=dest)
        self.assertEqual(json.loads(self.settings.read_text())["favorites"], config["favorites"])
        (dest / "config.json").write_text("{}")
        run(sys.executable, "install.py", "--sync", cwd=dest, ok=False)
        self.assertEqual((dest / "config.json").read_text(), "{}")

    def test_custom_t3_home(self):
        self.env["T3CODE_HOME"] = str(self.home / "custom")
        custom = self.home / "custom/userdata/settings.json"
        custom.parent.mkdir(parents=True)
        custom.write_text("{}")
        self.install()
        self.assertEqual(json.loads(custom.read_text())["defaultTheme"], "dracula")
        self.assertEqual(json.loads(self.settings.read_text()), self.original)

    def test_restore_does_not_remove_another_profiles_provider(self):
        self.install()
        self.env["T3CODE_HOME"] = str(self.home / "other")
        self.install()
        settings = json.loads((self.home / "other/userdata/settings.json").read_text())
        dot = settings["providerInstances"]["acpRegistry_felix_dot"]["config"]
        del self.env["T3CODE_HOME"]
        self.install("--restore")
        self.assertTrue(Path(dot["commandArgs"][1]).is_file())
        self.assertTrue(Path(dot["commandPath"]).is_file())

    def test_invalid_settings_are_preserved(self):
        self.settings.write_text('{"favorites":')
        before = self.snapshot()
        self.install(success=False)
        self.assertEqual(self.snapshot(), before)

    def test_dependency_failure_preserves_settings(self):
        self.executable("uv", "exit 1")
        self.install(success=False)
        self.assertEqual(json.loads(self.settings.read_text()), self.original)
        self.assertFalse((self.data / "themes/dracula.json").exists())


if __name__ == "__main__":
    unittest.main()
