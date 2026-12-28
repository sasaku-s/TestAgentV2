"""v2.2 regressions. test_modules creates isolated directories before importing config."""

import json
import unittest
from unittest.mock import patch

from tests.test_modules import Application, Fake, Session, only
from tests.test_core import Replay, call
from agent_core import Agent, Limits, Tool, tool
from agent_core.summary import parse_summary, render_summary
from langchain_core.messages import AIMessage
from management import manage
from modules.memory.manage import manage as change
from modules.memory.repository import Repository
from modules.memory.retrieval import selected
from modules.memory.extractor import Organizer
from modules.memory.ranking import score
from modules.memory.store import get_memory_store
from shared.identity import owner
import config


class Memory220(unittest.TestCase):
    def setUp(self):
        self.s = Session(self._testMethodName, "one", "a")
        self.other = Session(self.s.user, "one", "b")

    def add(self, kind, content, **fields):
        result = change(self.s, dict(op="add", type=kind, content=content, **fields))
        return next(r for r in result["items"] if r["content"] == content)

    def test_global_private_and_move(self):
        p = self.add("profile", "示例用户", scope="global")
        self.add("project", "内部约定")
        self.assertEqual([r["id"] for r in selected(self.other, "好")], [p["id"]])
        self.assertFalse(change(Session("stranger", "one", "a"), {})["items"])
        change(self.other, dict(op="policy", mode="manual", shared=False))
        self.assertFalse(selected(self.other, "好"))
        with self.assertRaises(ValueError):
            change(self.other, dict(op="delete", id=p["id"], confirm=True))
        change(
            self.s,
            dict(
                op="edit", id=p["id"], scope="workspace", content="局部", type="profile"
            ),
        )
        self.assertFalse(Repository(self.other).records())
        self.assertEqual(len(Repository(self.s).records()), 2)

    def test_clear_only_local_and_disabled(self):
        p = self.add("profile", "保留项", scope="global")
        self.add("episode", "测试事件")
        change(self.s, dict(op="preference", enabled=False))
        self.assertFalse(selected(self.s, "测试"))
        result = change(self.s, dict(op="clear", confirm=True))
        self.assertEqual([r["id"] for r in result["items"]], [p["id"]])

    def test_archive_recent_and_pins(self):
        self.add("project", "曾经的决定", state="archived", pinned=True)
        self.add("episode", "模拟进度", state="deferred")
        self.add("fact", "固定约定", pinned=True)
        with patch("modules.memory.retrieval.embed_query", side_effect=TimeoutError):
            hits = selected(self.s, "继续")
        self.assertEqual({r["content"] for r in hits}, {"模拟进度", "固定约定"})
        with self.assertRaises(ValueError):
            self.add("project", "禁止跨区", scope="global")

    def test_decay(self):
        item = dict(kind="episode", updated=0, distance=0.1)
        self.assertGreater(score(item, 0), score(item, 86400 * 30))
        self.assertGreater(score(dict(item, uses=10), 0), score(item, 0))
        item["pinned"] = True
        self.assertEqual(score(item, 0), score(item, 86400 * 30))

    def test_legacy_read_and_explicit_edit(self):
        store = get_memory_store()
        key = store.save(owner(self.s), "旧记录", "fact")
        self.assertEqual(selected(self.s, "旧记录")[0]["id"], key)
        self.assertFalse(Repository(self.s).records())
        change(self.s, dict(op="edit", id=key, type="profile", content="保留标识"))
        self.assertEqual([r["id"] for r in change(self.s, {})["items"]], [key])
        self.assertFalse(selected(self.other, "旧记录"))

    def test_no_model_deletion(self):
        store = get_memory_store()
        key = store.save(owner(self.s), "周五开会", "fact")

        class Judge:
            def invoke(self, _):
                return AIMessage(
                    content=json.dumps(dict(action="DELETE", target_id=key))
                )

        with patch.object(
            store, "recall", return_value=[dict(id=key, content="周五开会")]
        ):
            store.remember_smart(owner(self.s), "会议取消", llm=Judge())
        self.assertTrue(store.find(owner(self.s), key))

    def test_auto_mode_source_and_protection(self):
        o = Organizer()
        repo = Repository(self.s)
        repo.configure("auto", True)
        o.collect(
            self.s,
            [
                dict(seq=1, kind="episode", content="完成测试"),
                dict(seq=1, kind="profile", content="我是测试员"),
                dict(seq=2, kind="fact", content="其他信息"),
                dict(seq=1, kind="fact", content="模型推断"),
            ],
            {1: ("mock", "我是测试员，完成测试"), 2: ("mock2", "密码及其他信息")},
        )
        items = repo.records()
        self.assertEqual(
            {i["kind"]: i["review"] for i in items}, {"episode": False, "profile": True}
        )
        repo.configure("manual", True)
        self.assertFalse(o.instructions(self.s))
        o.collect(
            self.s, [dict(seq=3, kind="habit", content="习惯")], {3: ("mock", "习惯")}
        )
        self.assertEqual(len(repo.records()), 2)

    def test_summary_to_review_and_trace(self):
        class Fast:
            def invoke(self, messages):
                seq = int(messages[-1].content.split()[0][1:])
                return AIMessage(
                    content=json.dumps(
                        dict(
                            summary="测试",
                            pending=["核对记录"],
                            suggestions=[
                                dict(seq=seq, content="周一例会", kind="episode")
                            ],
                        )
                    )
                )

        with Application(
            Fake("收到", "好的"), fast=Fast(), settings=only("memory")
        ) as app:
            ctx = app.agent.context
            ctx.limits = Limits(keep_turns=1, summarize_after=1)
            for text in ("周一例会", "继续"):
                list(app.agent.stream(self.s, text))
                ctx.pool.submit(lambda: None).result()
            ctx.pool.shutdown(wait=True)
            if not app.agent.store.summary(self.s)[0]:
                ctx._compress(self.s)
            item = manage("/manage/memory", app, self.s, {})["items"][0]
            self.assertTrue(item["review"])
            self.assertEqual(item["evidence"], "周一例会")
            self.assertFalse(selected(self.s, "周一例会"))
            change(self.s, dict(op="approve", id=item["id"], confirm=True))
            self.assertTrue(selected(self.s, "继续"))

    def test_explicit_proposal_scoped_and_always_reviewed(self):
        class Fast:
            def invoke(self, messages):
                self.seen = messages[-1].content
                seq = int(self.seen.split()[0][1:])
                return AIMessage(
                    content=json.dumps(
                        {
                            "suggestions": [
                                {"seq": seq, "content": "蓝色月报", "kind": "fact"}
                            ]
                        }
                    )
                )

        fast = Fast()
        with Application(Fake("模拟回复"), fast=fast, settings=only("memory")) as app:
            Repository(self.s).configure("auto", True)
            list(app.agent.stream(self.s, "蓝色月报"))
            result = manage("/manage/propose", app, self.other, {"confirm": True})
            self.assertEqual(result["added"], 0)
            result = manage("/manage/propose", app, self.s, {"confirm": True})
            self.assertEqual(result["added"], 1)
            self.assertNotIn("模拟回复", fast.seen)
            self.assertTrue(Repository(self.s).records()[0]["review"])
            self.assertFalse(selected(self.s, "蓝色月报"))

    def test_bad_summary_preserves_prior_cursor(self):
        with Agent(
            Replay("a", "b", "c"),
            db=config.DATA_DIR / "summary_test.db",
            summarize=False,
            limits=Limits(keep_turns=1, summarize_after=1),
        ) as agent:
            for message in ("开场", "需要保留的历史", "后续"):
                list(agent.stream(self.s, message))
            base = agent.store.turns(self.s)[0][0]
            agent.store.save_summary(self.s, 0, base, "旧版摘要")
            agent.context.fast = Fake()
            with self.assertLogs("agent_core.context", level="WARNING"):
                agent.context._compress(self.s)
            self.assertEqual(agent.store.summary(self.s), (base, "旧版摘要"))
            self.assertEqual(len(agent.history(self.s)), 6)

    def test_summary_validation_and_legacy(self):
        self.assertEqual(render_summary("旧版摘要"), "旧版摘要")
        value, _ = parse_summary('```json\n{"summary":"测试","pending":["事项"]}\n```')
        self.assertIn("待办：事项", render_summary(value))
        for malformed in ("{}", '{"summary":"好","facts":42}', "invalid"):
            with self.assertRaises(ValueError):
                parse_summary(malformed)

    def test_cache_metrics_and_invalidation(self):
        self.add("profile", "完整内容不写入报告")

        @tool
        def double(n: int):
            """Double."""
            return 2 * n

        for writes in (False, True):
            with Application(
                Replay([call()], "好"),
                settings=only("memory"),
                extra_tools=[Tool(double, writes=writes)],
            ) as app:
                events = list(app.agent.stream(self.s, "测试"))
                reports = next(e.data for e in events if e.kind == "turn_metrics")[
                    "contexts"
                ]
                self.assertEqual(reports[-1]["hits"], int(not writes))
                self.assertNotIn("完整内容", str(reports))
                self.assertFalse(app.agent.context.caches)

    def test_unlimited_keeps_user_input(self):
        model = Replay("好")
        original = "  代码行\n" * 11000
        with Agent(
            model, db=config.DATA_DIR / "large_test.db", limits=Limits(input_tokens=0)
        ) as a:
            list(a.stream(self.s, original))
            self.assertEqual(model.prompts[0][-1].content, original)
