"""Keep one explicitly configured Obsidian note in sync with local Git history."""
import argparse
from collections import defaultdict
from pathlib import Path
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BEGIN = "<!-- TestAgentV2:git:start -->"
END = "<!-- TestAgentV2:git:end -->"


def git(*args):
    return subprocess.check_output(
        ["git", *args], cwd=ROOT, encoding="utf-8", errors="strict"
    ).rstrip("\n")


def inline(text):
    # Commit subjects are data, never Markdown links, embeds or HTML.
    return chr(96) + text.replace(chr(96), "′").replace("<", "＜") + chr(96)


def render():
    # Peel annotated tags as well as reading lightweight tags.
    labels = defaultdict(list)
    for ref in git("for-each-ref", "--format=%(objectname) %(*objectname) %(refname:short)",
                   "refs/tags").splitlines():
        obj, peeled, tag = ref.split(" ", 2)
        labels[peeled or obj].append(inline(tag))
    output = []
    history = git("log", "--date-order", "--no-show-signature", "-z",
                  "--format=%H%x09%cs%x09%s%x00%b", "--branches", "--tags", "HEAD")
    fields = history.removesuffix("\0").split("\0")
    for header, body in zip(fields[::2], fields[1::2], strict=True):
        commit, date, subject = header.split("\t", 2)
        heading = [date, *labels[commit], inline(commit[:12])]
        output.append("### " + " · ".join(heading))
        output.append("\n" + inline(subject or "无标题"))
        # Only publish explicitly marked notes, never raw diffs or the entire body.
        for line in body.splitlines():
            if line.startswith(("变更：", "验证：")):
                output.append("- " + inline(line))
        output.append("")
    return "\n".join(output).strip()


def sync(note, check):
    original = note.read_bytes()
    text = original.decode("utf-8")
    if text.count(BEGIN) != 1 or text.count(END) != 1 or text.index(BEGIN) >= text.index(END):
        raise ValueError("日志自动区标记缺失或重复，已保留原件")
    before, _, rest = text.partition(BEGIN)
    after = rest.partition(END)[2]
    newline = "\r\n" if "\r\n" in text else "\n"
    section = ("\n\n" + render() + "\n\n").replace("\n", newline)
    updated = (before + BEGIN + section + END + after).encode("utf-8")
    if updated == original:
        return
    if check:
        raise ValueError("日志与本地提交或标签不一致")
    # Keep all hand-written content outside the markers byte-for-byte.
    with tempfile.NamedTemporaryFile(dir=note.parent, delete=False) as tmp:
        temp_path = Path(tmp.name)
    try:
        temp_path.write_bytes(updated)
        if note.read_bytes() != original:
            raise ValueError("检测到日志正在被修改，请稍后重试")
        os.replace(temp_path, note)
    finally:
        temp_path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    note = Path(git("config", "--local", "--get", "testagent.obsidianLog"))
    if not note.is_absolute() or note.name != "TestAgentV2 变更日志.md" or not note.is_file():
        raise ValueError("请核对本仓库 testagent.obsidianLog 路径")
    sync(note, args.check)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f"TestAgentV2 日志同步失败：{exc}", file=sys.stderr)
        print("修复后运行 python tools/sync_obsidian.py 补齐历史。", file=sys.stderr)
        sys.exit(1)
