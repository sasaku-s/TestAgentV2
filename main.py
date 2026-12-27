from agent_core import Session
from app import Application


def main():
    s = Session("local", "default")
    with Application() as app:
        print("资料同步", app.index.run())
        agent = app.agent
        print(
            "TestAgentV2", *app.modules.items, "/sync /new /exit", *app.modules.commands
        )
        while True:
            state = agent.status(s)
            if pending := state["pending"]:
                print(pending["name"], pending["args"])
                decision = input("确认执行？[y/N/exit] ").strip()
                if decision == "exit":
                    break
                events = agent.resume(s, pending["approval_id"], decision == "y")
            elif state["active"]:
                choice = input("未完成任务 [retry/abandon/exit] ").strip()
                if choice == "abandon":
                    agent.abandon(s, state["request_id"])
                    continue
                if choice != "retry":
                    break
                events = agent.retry(s)
            else:
                text = input("> ").strip()
                if not text:
                    continue
                cmd, _, arg = text.partition(" ")
                if text == "/exit":
                    break
                if cmd == "/new":
                    from uuid import uuid4

                    s = Session("local", arg or uuid4().hex)
                    print(s.thread)
                    continue
                if text == "/sync":
                    print(app.index.run())
                    continue
                if cmd in app.modules.commands:
                    print(app.modules.commands[cmd](s, arg))
                    continue
                events = agent.stream(s, text)
            for event in events:
                if event.kind == "text_delta":
                    print(event.data["text"], end="", flush=True)
                elif event.kind in {
                    "request_wait",
                    "tool_cached",
                    "turn_failed",
                    "turn_stopped",
                    "tool_failed",
                    "tool_started",
                    "tool_cancelled",
                }:
                    print(
                        event.kind,
                        {k: v for k, v in event.data.items() if k != "ticket"},
                    )
            print()


if __name__ == "__main__":
    main()
