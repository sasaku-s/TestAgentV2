"""Real loopback desktop in a clean copy. No real service, profile or source documents."""

import os, sys, subprocess, tempfile, time, shutil, json
from pathlib import Path
from urllib.request import Request, build_opener, ProxyHandler
from urllib.error import HTTPError


def main():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        base = Path(tmp)
        app = base / "clean"
        app.mkdir()
        for name in ("frontend", "workspace", "agent_core", "modules", "shared"):
            shutil.copytree(
                name,
                app / name,
                ignore=shutil.ignore_patterns("__pycache__", ".env*", "*.db*"),
            )
        for f in [*Path(".").glob("*.py"), Path("modules.yaml")]:
            shutil.copy(f, app / f.name)
        docs = base / "docs"
        docs.mkdir()
        (docs / "demo.md").write_text("模拟资料 123", "utf8")
        (docs / "sheet.csv").write_text("item,count\nabc,3\n", "utf8")
        keys = (
            "SYSTEMROOT",
            "PATH",
            "TEMP",
            "TMP",
            "USERPROFILE",
            "LOCALAPPDATA",
            "APPDATA",
            "WINDIR",
            "PROGRAMDATA",
            "PROGRAMFILES",
        )
        env = {k: v for k, v in os.environ.items() if k.upper() in keys}
        env.update(
            LLM_API_KEY="mock",
            LLM_BASE_URL="http://127.0.0.1:1",
            EMBED_PROVIDER="hash",
            RERANK_PROVIDER="none",
            ANONYMIZED_TELEMETRY="False",
        )
        proc = subprocess.Popen(
            [sys.executable, "-B", "-X", "utf8", "desktop.py", "--managed"],
            cwd=app,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        try:
            url = proc.stdout.readline().decode().split()[1]
            version = ""

            def post(action, **data):
                nonlocal version
                req = Request(
                    url + "/" + action,
                    data=json.dumps(
                        dict(user="demo", thread="a", version=version, **data)
                    ).encode(),
                    headers={"Origin": url, "X-TestAgent": "1"},
                )
                try:
                    with build_opener(ProxyHandler({})).open(req, timeout=60) as r:
                        result = json.load(r)
                except HTTPError as e:
                    print(action, e.read().decode())
                    raise
                version = result.get("version", version)
                return result

            def wait():
                for _ in range(90):
                    state = post("workspace-status")["index"]
                    if state["status"] == "done":
                        return
                    if state["status"] == "partial":
                        raise AssertionError(state)
                    time.sleep(0.4)
                raise TimeoutError()

            assert post("spaces/list")["items"] == {}
            assert post("state")["emptyWorkspace"]
            a = post("spaces/create", name="A")["active"]
            d = dict(
                path=str(docs), name="demo", deep=True, hidden=True, types=["md", "csv"]
            )
            assert post("spaces/preview", **d)["count"] == 2
            item = post("spaces/mount", **d)["items"][a]["mounts"][0]
            wait()
            assert len(post("manage/library")["items"]) >= 2
            assert post("manage/exports", op="list")["items"] == []
            report=post("manage/index-report")
            assert report["app_version"]=="2.3.1" and report["status"]=="done"
            assert report["processed_files"]==2 and "stats" not in report
            print("PASS mount, index report and empty file center", flush=True)
            (docs / "extra.md").write_text("added content", "utf8")
            for _ in range(35):
                time.sleep(1)
                if post("workspace-status")["index"]["status"] == "done" and any(
                    "extra.md" in x["source"] for x in post("manage/library")["items"]
                ):
                    break
            else:
                raise AssertionError("watcher missed file")
            print("PASS watch", flush=True)
            post("workspace-sync", mount=item["id"])
            wait()
            post("spaces/toggle", id=item["id"])
            wait()
            assert not post("manage/library")["items"]
            post("spaces/toggle", id=item["id"])
            wait()
            assert post("manage/library")["items"]
            print("PASS pause", flush=True)
            post(
                "manage/memory",
                op="add",
                type="profile",
                scope="global",
                content="模拟共享画像",
            )
            post("manage/memory", op="add", type="project", content="模拟项目甲")
            post("spaces/create", name="B")
            wait()
            assert not post("manage/library")["items"]
            assert [r["content"] for r in post("manage/memory")["items"]] == [
                "模拟共享画像"
            ]
            assert not post("manage/memory", op="policy", mode="manual", shared=False)[
                "items"
            ]
            post("spaces/switch", id=a)
            wait()
            assert post("manage/library")["items"]
            assert len(post("manage/memory")["items"]) == 2
            print("PASS scoped memory", flush=True)
            post("spaces/detach", id=item["id"])
            wait()
            assert not post("manage/library")["items"]
            assert (docs / "demo.md").read_text("utf8") == "模拟资料 123"
            print("PASS isolation and detach")
        finally:
            proc.stdin.close()
            proc.wait(timeout=45)


if __name__ == "__main__":
    main()
