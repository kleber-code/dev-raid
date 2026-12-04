"""/dev/raid coding agent (raidpoint agent): python3 tests/test_agent.py"""
import json, os, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["RAIDPOINT_HOME"] = tempfile.mkdtemp(prefix="devraid-agent-test-")
os.environ["OPENROUTER_API_KEY"] = "sk-or-test-key-123456"
os.environ["RAIDPOINT_SECRETS"] = "file"          # never touch the real keyring
sys.path.insert(0, str(ROOT))
from raidpoint import agent, core, llm   # noqa: E402


def yes(*a): return True, ""
def no(*a): return False, "not now"


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.t = agent.Tools(self.d, yes, secrets=["supersecretvalue"])
        Path(self.d, "a.py").write_text("x = 1\ny = 2\nx = 1\n")

    def run_(self, name, **a): return self.t.run(name, json.dumps(a))

    def test_edit_needs_a_read_and_an_exact_unique_match(self):
        self.assertIn("read", self.run_("edit_file", path="a.py", old_string="y = 2", new_string="y = 3"))
        self.assertIn("     2\ty = 2", self.run_("read_file", path="a.py"))
        self.assertIn("not found", self.run_("edit_file", path="a.py", old_string="y=2", new_string="y = 3"))
        self.assertIn("2 times", self.run_("edit_file", path="a.py", old_string="x = 1", new_string="x = 0"))
        self.assertIn("ok", self.run_("edit_file", path="a.py", old_string="y = 2", new_string="y = 3"))
        self.assertIn("ok: 2", self.run_("edit_file", path="a.py", old_string="x = 1", new_string="x = 0", replace_all=True))
        self.assertEqual(Path(self.d, "a.py").read_text(), "x = 0\ny = 3\nx = 0\n")

    def test_stale_read_and_overwrite_rules(self):
        self.run_("read_file", path="a.py")
        os.utime(Path(self.d, "a.py"), (1, 1))                     # changed on disk after the read
        self.assertIn("changed on disk", self.run_("edit_file", path="a.py", old_string="y = 2", new_string="z"))
        self.assertIn("read", self.run_("write_file", path=str(Path(self.d, "b.txt").parent / "a.py"), content="new"))
        self.assertIn("ok", self.run_("write_file", path="sub/new.txt", content="hi\n"))
        self.assertEqual(Path(self.d, "sub/new.txt").read_text(), "hi\n")

    def test_denied_edit_reports_the_reason(self):
        t = agent.Tools(self.d, no); t.run("read_file", '{"path": "a.py"}')
        r = t.run("edit_file", json.dumps({"path": "a.py", "old_string": "y = 2", "new_string": "y = 9"}))
        self.assertEqual(r, "denied by the user: not now"); self.assertIn("y = 2", Path(self.d, "a.py").read_text())

    def test_bash_safe_commands_skip_approval_others_ask(self):
        t = agent.Tools(self.d, no)
        self.assertIn("a.py", t.run("bash", '{"command": "ls"}'))
        self.assertIn("denied", t.run("bash", '{"command": "rm a.py"}'))
        self.assertIn("denied", t.run("bash", '{"command": "ls; rm a.py"}'))
        self.assertIn("denied", t.run("bash", '{"command": "find . -delete"}'))
        self.assertIn("denied", t.run("bash", '{"command": "cat $(echo a.py)"}'))
        self.assertTrue(Path(self.d, "a.py").exists())
        self.assertIn("[exit 3]", self.t.run("bash", '{"command": "exit 3"}'))
        self.assertIn("killed after 1 s", self.t.run("bash", '{"command": "sleep 5", "timeout": 1}'))

    def test_bash_hides_the_key_and_masks_secrets(self):
        r = self.t.run("bash", '{"command": "echo key=$OPENROUTER_API_KEY; echo supersecretvalue"}')
        self.assertIn("key=\n", r); self.assertNotIn("supersecretvalue", r); self.assertIn("•••", r)

    def test_glob_grep_list(self):
        Path(self.d, "node_modules").mkdir(); Path(self.d, "node_modules/x.py").write_text("y = 2")
        self.assertEqual(self.run_("glob", pattern="**/*.py"), "a.py")
        self.assertIn("a.py", self.run_("grep", pattern=r"y = \d"))
        self.assertIn("a.py:2:", self.run_("grep", pattern="y = 2", output="content"))
        self.assertIn("node_modules/", self.run_("list_dir"))

    def test_todos_and_bad_args(self):
        self.assertIn("◐ b", self.run_("todo_write", todos=[{"content": "a", "status": "completed"}, {"content": "b", "status": "in_progress"}]))
        self.assertIn("not valid JSON", self.t.run("read_file", "{nope"))
        self.assertIn("unknown tool", self.t.run("nope", "{}"))

    def test_html_to_text(self):
        self.assertEqual(agent.html_to_text("<html><head><title>t</title></head><body><script>x()</script><p>Hi &amp; bye</p></body>"), "Hi & bye")


# ---------------------------------------------------------------- the loop against a fake OpenRouter
STATE = {"bodies": []}

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        STATE["bodies"].append(body)
        msgs = body["messages"]
        last = msgs[-1]
        if last["role"] == "tool":
            ev = [{"choices": [{"delta": {"content": "done: " + last["content"][:30]}, "finish_reason": "stop"}]},
                  {"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 5, "cost": 0.001}}]
        else:
            text = last["content"] if isinstance(last["content"], str) else last["content"][0]["text"]
            if text == "fail":
                self.send_response(402); self.send_header("Content-Type", "application/json"); self.end_headers()
                self.wfile.write(b'{"error": {"code": 402, "message": "Insufficient credits"}}'); return
            args = json.dumps({"path": "f.txt", "content": "hello\n"})
            ev = [{"choices": [{"delta": {"reasoning": "let me write"}}]},
                  {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "write_file", "arguments": args[:10]}}]}}]},
                  {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": args[10:]}}]}, "finish_reason": "tool_calls"}]}]
        raw = "".join(f"data: {json.dumps(e)}\n\n" for e in ev) + "data: [DONE]\n\n"
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
        self.wfile.write(raw.encode())


class LoopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_port}/api/v1"
    @classmethod
    def tearDownClass(cls): cls.srv.shutdown(); cls.srv.server_close()

    def mk(self, mode):
        d = tempfile.mkdtemp()
        cli = llm.OpenRouter(model="deepseek/deepseek-v4.1-flash", url=self.url); cli.BACKOFF = 0.01
        a = agent.Agent(cwd=d, mode=mode, project="", interactive=False, client=cli)
        a._ctx = 1_000_000
        return a, d

    def test_tool_loop_writes_saves_and_counts(self):
        a, d = self.mk("yolo")
        self.assertTrue(a.turn("write it", show=False).startswith("done: ok: wrote "))
        self.assertEqual(Path(d, "f.txt").read_text(), "hello\n")
        self.assertEqual([m["role"] for m in a.messages], ["system", "user", "assistant", "tool", "assistant"])
        self.assertAlmostEqual(a.cost, 0.001)
        body = STATE["bodies"][-1]
        self.assertIn("write_file", [t["function"]["name"] for t in body["tools"]])
        self.assertIn("spawn_agent", [t["function"]["name"] for t in body["tools"]])      # raidpoint tools too
        self.assertTrue(agent.load_session(a.s["id"])["messages"])

    def test_non_interactive_ask_mode_denies_and_explains(self):
        a, d = self.mk("ask")
        out = a.turn("write it", show=False)
        self.assertIn("denied", out); self.assertFalse(Path(d, "f.txt").exists())

    def test_auto_mode_edits_inside_the_folder(self):
        a, d = self.mk("auto")
        a.turn("write it", show=False); self.assertTrue(Path(d, "f.txt").exists())

    def test_errors_raise_in_print_mode_and_leave_a_valid_conversation(self):
        a, d = self.mk("yolo")
        with self.assertRaisesRegex(llm.LLMError, "402"): a.turn("fail", show=False)
        self.assertEqual([m["role"] for m in a.messages], ["system", "user", "assistant"])

    def test_system_prompt_has_environment_and_instructions(self):
        a, d = self.mk("ask")
        Path(d, "AGENTS.md").write_text("Always answer in pirate.")
        sp = agent.system_prompt(d, None, "x/y", "ask")
        self.assertIn("Always answer in pirate.", sp); self.assertIn(f"Working folder: {d}", sp)


class IntegrationTests(unittest.TestCase):
    def test_presets_added_once_and_launch_without_briefing_intro(self):
        (core.CFG / "agents.json").write_text(json.dumps([{"name": "Claude", "cmd": "claude"}, {"name": "Shell", "cmd": ""}]))
        names = [a["name"] for a in core.agents_cfg()]
        self.assertEqual(names[:2], ["Claude", "Raid"]); self.assertIn("Raid Kimi", names)
        core.save_agents([{"name": "Claude", "cmd": "claude"}])                           # the user removes them
        self.assertEqual([a["name"] for a in core.agents_cfg()], ["Claude"])               # ...and they stay removed
        cmd, keys = core.agent_launch_cmd({"name": "Raid", "cmd": "raidpoint agent"}, "fix the bug")
        self.assertEqual((cmd, keys), ("raidpoint agent 'fix the bug'", False))

    def test_cache_marks_only_for_anthropic(self):
        m = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]
        self.assertIsInstance(llm.with_cache_marks(m, "anthropic/claude-sonnet-5.5")[0]["content"], list)
        self.assertIs(llm.with_cache_marks(m, "deepseek/deepseek-v4.1-flash"), m)

    def test_key_sources(self):
        self.assertEqual(llm.get_key(), "sk-or-test-key-123456")
        old = os.environ.pop("OPENROUTER_API_KEY")
        try:
            with self.assertRaisesRegex(llm.LLMError, "openrouter.ai/keys"): llm.get_key()
        finally:
            os.environ["OPENROUTER_API_KEY"] = old


if __name__ == "__main__":
    unittest.main()
