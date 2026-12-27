import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from agent_core.models import UsageChatOpenAI as ChatOpenAI

from agent_core import Agent, Session, tool


class Protocol(unittest.TestCase):
    def test_fragmented_arguments(self):
        requests = []

        def handler(request):
            payload = json.loads(request.content)
            requests.append(payload)
            if len(requests) == 1:
                chunks = [
                    {
                        "role": "assistant",
                        "tool_calls": [
                            {
                                "index": 0,
                                "id": "a1",
                                "type": "function",
                                "function": {"name": "double", "arguments": '{"n":'},
                            }
                        ],
                    },
                    {"tool_calls": [{"index": 0, "function": {"arguments": "12}"}}]},
                ]
                finish = "tool_calls"
            else:
                chunks = [{"role": "assistant", "content": "24"}]
                finish = "stop"
            body = ""
            for i, delta in enumerate(chunks + [{}]):
                packet = {
                    "object": "chat.completion.chunk",
                    "model": "demo",
                    "id": "chatcmpl-local",
                    "created": 1,
                    "choices": [
                        {
                            "delta": delta,
                            "index": 0,
                            "finish_reason": finish if i == len(chunks) else None,
                        }
                    ],
                }
                body += "data: " + json.dumps(packet) + "\n\n"
            body += (
                "data: "
                + json.dumps(
                    {
                        "object": "chat.completion.chunk",
                        "model": "demo",
                        "id": "chatcmpl-local",
                        "created": 1,
                        "choices": [],
                        "usage": {
                            "prompt_tokens": 20,
                            "completion_tokens": 5,
                            "total_tokens": 25,
                            "prompt_cache_hit_tokens": 10,
                        },
                    }
                )
                + "\n\n"
            )
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                text=body + "data: [DONE]\n\n",
            )

        @tool
        def double(n: int):
            """Double a number."""
            return n * 2

        with (
            patch.dict("os.environ", {"NO_PROXY": "*"}),
            tempfile.TemporaryDirectory() as tmp,
            httpx.Client(transport=httpx.MockTransport(handler)) as client,
        ):
            model = ChatOpenAI(
                model="demo",
                api_key="mock",
                base_url="https://offline.invalid/v1",
                http_socket_options=(),
                http_client=client,
                max_retries=0,
            )
            with Agent(model, db=Path(tmp) / "mock.db", tools=[double]) as agent:
                events = list(agent.stream(Session("demo", "one"), "12 的两倍"))
                self.assertEqual(events[-1].kind, "turn_completed", events)
                self.assertEqual(events[-1].data["text"], "24")
                metrics = next(e.data for e in events if e.kind == "turn_metrics")
                self.assertEqual((metrics["input"], metrics["cached"]), (40, 20))
                self.assertEqual(len(requests), 2)
                self.assertEqual(requests[-1]["messages"][-1]["tool_call_id"], "a1")
                self.assertEqual(
                    json.loads(requests[-1]["messages"][-1]["content"])["data"], 24
                )
