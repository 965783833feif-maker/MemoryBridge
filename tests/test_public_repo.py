"""End-to-end tests with invented data and an isolated user directory."""
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
APP = PROJECT / "app" / "bridge.py"
BOOT = PROJECT / "scripts" / "bootstrap.py"
EXAMPLES = PROJECT / "examples"
KEY = "项目/示例/文档格式"
FACT = dict(key=KEY, category="项目", value="默认文件后缀为 ODT", evidence="explicit",
            kind="fact", day="2020-01-01")


class PublicTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.data = self.home / ".memorybridge"
        self.foreign = self.home / "separate-store"
        self.foreign.mkdir(mode=0o700)
        self.marker = self.foreign / "unrelated.db"
        self.marker.write_bytes(b"independent file")
        self.env = dict(HOME=str(self.home), PATH=os.environ["PATH"],
                        PYTHONUTF8="1")
        self.command(BOOT)

    def command(self, *args, stdin="", fail=False):
        proc = subprocess.run([sys.executable, "-B", *args], env=self.env, cwd=self.home,
                              text=True, input=stdin, capture_output=True, timeout=15)
        self.assertEqual(proc.returncode != 0, fail, proc.stderr)
        return proc.stderr if fail else proc.stdout

    def rpc(self, method, params=None, client="codex", scope="personal"):
        req = dict(id=1, method=method, params=params or {}, jsonrpc="2.0")
        raw = self.command(APP, "serve", client, "--scope", scope, stdin=json.dumps(req)+"\n")
        return json.loads(raw)["result"]

    def call(self, tool, args, error=False, **kw):
        result = self.rpc("tools/call", dict(name=tool, arguments=args), **kw)
        self.assertEqual(result.get("isError", False), error, result)
        text = result["content"][0]["text"]
        return text if error else json.loads(text)

    def remember(self, item=FACT, **kw):
        return self.call("remember", dict(trigger="requested", items=[item]), **kw)

    def test_default_storage_is_isolated(self):
        self.assertEqual(self.call("status", {})["counts"], {})
        self.assertEqual(self.call("knowledge_search", {})["total"], 0)
        self.assertEqual(self.marker.read_bytes(), b"independent file")
        self.assertEqual(list(self.foreign.iterdir()), [self.marker])
        self.assertEqual(self.data.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.data/"memory.sqlite").stat().st_mode & 0o777, 0o600)
        self.assertFalse((self.data/"tool-registry.json").exists())

    def test_reject_unsafe_storage(self):
        link = self.home / "alias"
        link.symlink_to(self.foreign)
        stale = self.home / "occupied"
        stale.mkdir(mode=0o700)
        (stale/"other.json").write_text("{}")
        for path in (self.foreign, link, stale, PROJECT/"forbidden", "relative", self.home):
            self.env["MEMORYBRIDGE_HOME"] = str(path)
            self.command(BOOT, fail=True)
        self.assertEqual(list(stale.iterdir()), [stale/"other.json"])
        self.assertEqual(list(self.foreign.iterdir()), [self.marker])

    def test_foreign_database_is_untouched(self):
        folder = self.home / "some-store"
        folder.mkdir(mode=0o700)
        db = folder / "memory.sqlite"
        db.write_bytes(b"unrelated bytes")
        self.env["MEMORYBRIDGE_HOME"] = str(folder)
        self.command(BOOT, fail=True)
        self.command(APP, "search", "sample", fail=True)
        self.command(APP, "serve", "editor", fail=True)
        self.assertEqual(db.read_bytes(), b"unrelated bytes")
        self.assertEqual(list(folder.iterdir()), [db])

    def test_custom_client_and_local_report(self):
        client = "editor-7"
        self.remember(client=client)
        self.assertEqual(self.call("search", {}, client="desktop_app")[0]["source"], client)
        note = dict(title="示例手册", summary="本章概述文档格式与转换流程。", type="book", confirmed=True)
        self.call("knowledge_save", note, client=client)
        self.assertEqual(self.call("knowledge_search", {"source":client})["total"], 1)
        self.command(APP, "report")
        report = json.loads((self.data/"report.json").read_text())
        self.assertIn(client, report["activity"]["clients"])
        self.assertIn("desktop_app", report["activity"]["clients"])
        for label in ("all", "url/example", "x"*32):
            self.command(APP, "serve", label, fail=True)

    def test_custom_home_cross_client_and_conflict(self):
        self.data = self.home / "another store"
        self.env["MEMORYBRIDGE_HOME"] = str(self.data)
        self.command(BOOT)
        self.assertEqual(self.remember()[0]["result"], "active")
        self.command(BOOT)
        self.assertEqual(self.call("brief", dict(query=KEY), client="gemini")[0]["preview"], FACT["value"])
        self.assertEqual(self.remember(dict(FACT, value="改用 PDF"))[0]["result"], "pending")
        self.assertEqual(len(self.call("timeline", dict(key=KEY))), 2)
        self.assertEqual(self.call("search", dict(query=KEY), scope="project-demo"), [])
        self.assertNotIn(FACT["value"], (self.data/"audit-events.jsonl").read_text())
        del self.env["MEMORYBRIDGE_HOME"]
        self.assertEqual(self.call("search", dict(query=KEY)), [])

    def test_topic_hints_local_only(self):
        self.remember()
        query = dict(query="交付文件")
        self.assertEqual(self.call("search", query), [])
        rules = self.data/"rules.json"
        rules.write_bytes((EXAMPLES/"rules.example.json").read_bytes())
        self.assertEqual(self.call("search", query)[0]["key"], KEY)
        rules.write_text('{"topics":false}')
        self.call("search", query, error=True)
        rules.write_text('{}')
        self.assertEqual(self.call("search", query), [])

    def test_local_terms_protect_reads_and_writes(self):
        item = dict(FACT, value="示例内部代号已启用")
        self.remember(item)
        task = dict(name="校验", version=0, status="running", summary=item["value"],
                    next_step="检查示例", artifacts="draft.md")
        self.call("task", task)
        note = dict(title="记录样例", summary=item["value"], type="article", confirmed=True)
        self.call("knowledge_save", note)
        rules = self.data/"rules.json"
        rules.write_bytes((EXAMPLES/"rules.example.json").read_bytes())
        self.assertEqual(self.call("search", {}), [])
        self.assertEqual(self.call("timeline", dict(key=KEY)), [])
        self.assertEqual(self.call("task", dict(name="校验")), {})
        self.assertEqual(self.call("knowledge_search", {})["total"], 0)
        self.remember(item, error=True)
        self.remember(item, scope="project-demo", error=True)
        self.call("task", dict(task, version=1), error=True)
        self.call("knowledge_save", note, error=True)
        rules.write_text("{}")
        self.assertEqual(self.call("search", {})[0]["value"], item["value"])
        self.assertEqual(self.call("knowledge_search", {})["total"], 1)

    def test_local_terms_are_literal_and_additive(self):
        rules = self.data/"rules.json"
        rules.write_text(json.dumps({"sensitive_terms": ["demo.*", "Example Label"]}))
        self.remember(dict(FACT, value="DEMO.*"), error=True)
        self.remember(dict(FACT, value="EXAMPLE-LＡBEL"), error=True)
        self.remember(dict(FACT, value="demo classic"))
        for text in ("示例病历", "测试金额 EUR 42", "标价 12 美元", "银行账户", "示例口令"):
            self.remember(dict(FACT, value=text), error=True)
        for invalid in ("plain string", [None], [" "], ["a"*101]):
            rules.write_text(json.dumps({"sensitive_terms": invalid}))
            self.remember(dict(FACT, value="普通文档"), error=True)
        rules.write_text("{}")
        self.assertEqual(len(self.call("search", {})), 1)

    def test_rules_refresh_in_running_server(self):
        rules = self.data/"rules.json"
        self.remember()
        request = json.dumps(dict(id=1, method="tools/call", jsonrpc="2.0",
                                  params=dict(name="search", arguments={})))+"\n"
        with subprocess.Popen([sys.executable, "-B", APP, "serve", "codex"],
                              env=self.env, cwd=self.home, text=True,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as server:
            try:
                for words, count in [([], 1), (["ODT"], 0), ([], 1)]:
                    rules.write_text(json.dumps({"sensitive_terms":words}))
                    server.stdin.write(request)
                    server.stdin.flush()
                    reply = json.loads(server.stdout.readline())
                    rows = json.loads(reply["result"]["content"][0]["text"])
                    self.assertEqual(len(rows), count)
            finally:
                server.stdin.close()
                server.wait(timeout=5)

    def test_registry_requires_opt_in(self):
        cfg = self.home/"editor"
        cfg.mkdir()
        (cfg/"config.toml").write_text('[mcp_servers.example-converter]\ncommand="python3"\n')
        (self.data/"rules.json").write_bytes((EXAMPLES/"rules.example.json").read_bytes())
        names = {t["name"] for t in self.rpc("tools/list")["tools"]}
        self.assertEqual(len(names), 10)
        self.assertNotIn("registry", names)
        self.command(PROJECT/"app/tool_registry.py", fail=True)
        self.assertFalse((self.data/"tool-registry.json").exists())
        self.env["MEMORYBRIDGE_REGISTRY"] = "1"
        self.assertEqual(len(self.rpc("tools/list")["tools"]), 11)
        self.assertFalse((self.data/"tool-registry.json").exists())
        self.assertEqual(self.call("registry", {})["total"], 0)
        rules = json.loads((self.data/"rules.json").read_text())
        rules["registry"] = {"editor":{"configs":["~/editor/config.toml"]}}
        (self.data/"rules.json").write_text(json.dumps(rules))
        hit = self.call("registry", dict(query="转换文档", client="editor"))
        self.assertEqual(hit["items"][0]["name"], "example-converter")
        self.assertTrue(hit["persisted"])

    def test_registry_multiple_sources(self):
        self.env["MEMORYBRIDGE_REGISTRY"] = "1"
        (self.home/"services.json").write_text(json.dumps({
            "mcpServers":{"local-demo":{"command":"python3", "env":{"VALUE":"withheld"}}}
        }))
        skill = self.home/"skills"/"format"
        skill.mkdir(parents=True)
        (skill/"SKILL.md").write_text("---\nname: format\ndescription: Sample converter\n---\n")
        other = self.home/"outside"
        other.mkdir()
        (other/"ignored.json").write_text('{"mcpServers":{"excluded":{}}}')
        rules = {"registry":{"desktop":{"configs":["~/services.json"]},
                             "editor":{"skills":[str(skill.parent)]}}}
        config = self.data/"rules.json"
        config.write_text(json.dumps(rules))
        result = self.call("registry", {}, client="desktop")
        self.assertEqual({r["name"] for r in result["items"]}, {"format", "local-demo"})
        self.assertEqual(set(result["stats"]), {"desktop", "editor"})
        self.assertNotIn(str(self.home), json.dumps(result))
        self.assertNotIn("withheld", (self.data/"tool-registry.json").read_text())
        self.call("registry", {"configs":["~/outside/ignored.json"]}, error=True)
        rules["registry"]["editor"]["skills"] = ["relative/path"]
        config.write_text(json.dumps(rules))
        self.call("registry", {}, error=True)

    def test_opt_in_plugin_and_cache_sources(self):
        self.env["MEMORYBRIDGE_REGISTRY"] = "1"
        plugin = self.home/"plugins"/"demo"
        plugin.mkdir(parents=True)
        (plugin/".mcp.json").write_text('{"mcpServers":{"formats":{"command":"python3"}}}')
        bundle = self.home/"packs"/"store"/"text"/"1"/"skills"/"formatter"
        bundle.mkdir(parents=True)
        (bundle/"SKILL.md").write_text("---\nname: formatter\ndescription: Example\n---\n")
        for client in ("alpha", "beta"):
            folder = self.home/client/"demo_formats"
            folder.mkdir(parents=True)
            (folder/"sample.json").write_text("{}")
        groups = {"alpha":{"plugins":["~/plugins"], "plugin_caches":["~/packs"],
                           "tool_caches":["~/alpha"]}, "beta":{"tool_caches":["~/beta"]}}
        (self.data/"rules.json").write_text(json.dumps({"registry":groups}))
        hits = self.call("registry", {})["items"]
        indexed = {(row["client"], row["name"]):row for row in hits}
        self.assertEqual(indexed["alpha","formats"]["cached_tools"], 1)
        self.assertEqual(indexed["alpha","formatter"]["check"], "cache_only")
        self.assertEqual(indexed["beta","demo_formats"]["check"], "cache_only")

    def test_block_sensitive_and_preview(self):
        for value in ("请不要保存这条信息", "示例验证码", "示例病史", "示例银行卡"):
            self.remember(dict(FACT, value=value), error=True)
        self.call("remember", dict(items=[FACT]), error=True)
        self.call("remember", dict(trigger="requested", items=[FACT], preview=True))
        self.assertEqual(self.call("search", {}), [])
        self.command(APP, "serve", "codex", "--scope", "private", fail=True)

    def test_knowledge_is_separate(self):
        note = dict(title="示例手册", summary="本章概述文档格式与转换流程。", type="book")
        self.call("knowledge_save", note, error=True)
        self.assertEqual(self.call("knowledge_save", dict(note, confirmed=True))["added"], 1)
        self.assertEqual(self.call("knowledge_search", dict(query="示例手册"))["total"], 1)
        self.assertEqual(self.call("search", {}), [])
        self.assertTrue((self.data/"knowledge.sqlite").is_file())
        self.assertFalse((self.foreign/"knowledge.sqlite").exists())

    def test_offline_import_preview_and_apply(self):
        archive = self.home/"conversations.json"
        tool = PROJECT/"app/chatgpt_import.py"
        msg = dict(author=dict(role="assistant"), content=dict(
            content_type="text", parts=["这本书总结了多种材料的制作工艺与应用场景。"]))
        record = dict(title="《示例读物》读书笔记", current_node="a",
                      mapping=dict(a=dict(parent=None, message=msg)))
        archive.write_text(json.dumps([record]))
        preview = json.loads(self.command(tool, "--file", archive))
        self.assertEqual(preview["candidates"], 1)
        self.assertFalse((self.data/"knowledge.sqlite").exists())
        saved = json.loads(self.command(tool, "--file", archive, "--apply"))
        self.assertEqual(saved["added"], 1)
        self.assertEqual(self.call("knowledge_search", {})["total"], 1)
        self.assertEqual(self.call("search", {}), [])
        self.assertEqual(list(self.foreign.iterdir()), [self.marker])

    def test_history_and_confirmation(self):
        self.remember()
        newer = dict(FACT, value="默认文件后缀为 PDF", day="2021-01-01", mode="update")
        self.assertEqual(self.remember(newer)[0]["result"], "active")
        old = self.call("as_of", dict(key=KEY, day="2020-07-01"))
        self.assertEqual(old["fact"]["value"], FACT["value"])
        pending = self.remember(dict(newer, value="使用 TXT"))[0]
        self.assertEqual(pending["result"], "pending")
        self.command(APP, "reject", str(pending["id"]), "--apply")
        self.assertEqual(self.call("search", dict(query=KEY))[0]["value"], newer["value"])
        self.assertEqual(json.loads(self.command(APP, "status", "--days", "2"))["activity"]["days"], 2)

    def test_handoff_and_versions(self):
        task = dict(name="演示", version=0, summary="初稿完成", next_step="校对",
                    artifacts="draft.md", status="running")
        self.assertEqual(self.call("task", task)["version"], 1)
        self.call("task", dict(task, version=1), client="gemini", error=True)
        self.call("task", dict(task, version=1, status="handoff"))
        self.assertEqual(self.call("task", dict(task, version=2), client="gemini")["version"], 3)

    def test_examples_initialize(self):
        codex = tomllib.loads((EXAMPLES/"codex-mcp.toml").read_text())["mcp_servers"]
        gemini = json.loads((EXAMPLES/"gemini-mcp.json").read_text())["mcpServers"]
        for cfg in (codex, gemini):
            args = [a.replace("APP_PATH", str(PROJECT)) for a in cfg["memory_bridge"]["args"]]
            raw = self.command(*args, stdin='{"id":1,"method":"initialize"}\n')
            self.assertEqual(json.loads(raw)["result"]["serverInfo"]["name"], "memory_bridge")


if __name__ == "__main__":
    unittest.main()
