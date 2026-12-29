"""
【模块 3.6：多格式文档导出器 exporter.py】
把模型整理好的 Markdown 正文安全渲染并落盘为 .md / .docx / .pdf：
- 目录按 user_id 强隔离：data/users/<safe_user_id>/exports/
- 文件名清洗 + 时间戳防覆盖、防路径穿越
- .docx 复用 python-docx（支持标题、列表、表格、代码块与微软雅黑字体）
- .pdf 复用 PyMuPDF (fitz.Story) + 系统自带中文字体，自动流式分页
"""

import html
import re
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from config import EXPORT_FONT_PATH

from .catalog import EXPORT_FORMATS, Catalog, FileError
from .catalog import user_export_dir as user_export_dir

MAX_EXPORT_CHARS = 30000


def _safe_filename(title: str, ext: str) -> str:
    """过滤路径穿越和 Windows 非法文件名字符，前缀拼时间戳防覆盖。"""
    cleaned = re.sub(r'[\\/:*?"<>|\r\n]+', "_", title.strip())
    cleaned = cleaned.replace("..", "_").strip("._ ") or "导出文档"
    cleaned = cleaned[:40]
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{ts}_{cleaned}_{uuid4().hex[:10]}.{ext}"


def list_exports(user_id: str) -> list[Path]:
    """按修改时间倒序返回该用户的导出文件列表，供前端展示下载。"""
    catalog = Catalog(user_id)
    return [catalog.folder / item["filename"] for item in catalog.items()]


def _write_md(path, title, content, options):
    # 快捷导出保留回答正文及换行。只有用户明确修改标题或要求附注时才加入额外内容。
    if title:
        content = f"# {title}\n\n" + content
    path.write_bytes(content.encode("utf8"))


def _add_inline_runs(paragraph, text: str) -> None:
    """把行内 **粗体** 和 `行内代码` 简单拆成 Word Run 写入段落。"""
    pattern = re.compile(r"(\*\*.*?\*\*|`[^`]+`)")
    for part in pattern.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            run = paragraph.add_run(part[2:-2])
            run.bold = True
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            run = paragraph.add_run(part[1:-1])
            run.font.name = "Consolas"
        else:
            paragraph.add_run(part)


def _flush_md_table(doc, table_lines: list[str]) -> None:
    """把连续的 Markdown 表格行渲染成真正的 Word 表格。"""
    rows = []
    for line in table_lines:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c or "") for c in cells):
            continue
        rows.append(cells)
    if not rows:
        return

    col_count = max(len(r) for r in rows)
    # 不规则的宽表会令 Word 创建大量空单元格，超过限制时保留原文。
    if col_count > 63 or col_count * len(rows) > 4000:
        doc.add_paragraph("\n".join(table_lines))
        return
    table = doc.add_table(rows=len(rows), cols=col_count)
    table.style = "Table Grid"
    for r_idx, (row, target) in enumerate(zip(rows, table.rows, strict=True)):
        cells = target.cells
        for c_idx in range(col_count):
            val = row[c_idx] if c_idx < len(row) else ""
            cell = cells[c_idx]
            cell.text = val
            if r_idx == 0:
                for p in cell.paragraphs:
                    for run in p.runs:
                        run.bold = True


def _write_docx(path: Path, title: str, content: str, options) -> None:
    from docx import Document
    from docx.oxml.ns import qn
    from docx.shared import Pt

    doc = Document()

    normal = doc.styles["Normal"]
    normal.font.name = "Microsoft YaHei"
    normal.font.size = Pt(10.5)
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")

    if options.get("style") == "compact":
        normal.font.size = Pt(9.5)
        normal.paragraph_format.space_after = Pt(3)
        normal.paragraph_format.line_spacing = 1.1
    if title:
        doc.add_heading(title, level=0)

    lines = content.splitlines()
    in_code = False
    code_buf: list[str] = []
    table_buf: list[str] = []

    def _flush_table():
        if table_buf:
            if options.get("tables", True):
                _flush_md_table(doc, table_buf)
            else:
                doc.add_paragraph("\n".join(table_buf))
            table_buf.clear()

    def _flush_code():
        if code_buf:
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Pt(16)
            run = p.add_run("\n".join(code_buf))
            if options.get("code", True):
                run.font.name = "Consolas"
                run.font.size = Pt(9.5)
            else:
                p.paragraph_format.left_indent = Pt(0)
            code_buf.clear()

    for raw_line in lines:
        stripped = raw_line.strip()

        if stripped.startswith("```"):
            _flush_table()
            if in_code:
                _flush_code()
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_buf.append(raw_line)
            continue

        if (
            stripped.startswith("|")
            and stripped.endswith("|")
            and "|" in stripped[1:-1]
        ):
            table_buf.append(stripped)
            continue
        _flush_table()

        if not stripped:
            continue

        m_head = re.match(r"^(#{1,4})\s+(.*)", stripped)
        if m_head:
            level = min(len(m_head.group(1)), 4)
            if options.get("headings", True):
                doc.add_heading(m_head.group(2).strip(), level=level)
            else:
                doc.add_paragraph(m_head.group(2).strip())
            continue

        m_ul = re.match(r"^[-*+]\s+(.*)", stripped)
        if m_ul:
            p = doc.add_paragraph(style="List Bullet")
            _add_inline_runs(p, m_ul.group(1))
            continue

        m_ol = re.match(r"^\d+\.\s+(.*)", stripped)
        if m_ol:
            p = doc.add_paragraph(style="List Number")
            _add_inline_runs(p, m_ol.group(1))
            continue

        p = doc.add_paragraph()
        _add_inline_runs(p, stripped)

    _flush_table()
    _flush_code()
    doc.save(str(path))


# ==================== 【块 3】渲染 PDF（PyMuPDF Story + 系统自带中文字体） ====================
def _find_cjk_font() -> tuple[Path | None, str | None]:
    """查找中文字体目录与文件名（优先 EXPORT_FONT_PATH，再探测 Windows / macOS / Linux）。"""
    if EXPORT_FONT_PATH:
        explicit = Path(EXPORT_FONT_PATH).expanduser()
        if explicit.is_file():
            return explicit.parent, explicit.name

    candidates = [
        (Path("C:/Windows/Fonts"), ["msyh.ttc", "simhei.ttf", "simsun.ttc"]),
        (Path("/System/Library/Fonts"), ["PingFang.ttc", "STHeiti Light.ttc"]),
        (
            Path("/System/Library/Fonts/Supplemental"),
            ["Songti.ttc", "Arial Unicode.ttf"],
        ),
        (Path("/Library/Fonts"), ["Arial Unicode.ttf"]),
        (Path("/usr/share/fonts"), ["NotoSansCJK-Regular.ttc", "wqy-zenhei.ttc"]),
        (Path("/usr/share/fonts/opentype/noto"), ["NotoSansCJK-Regular.ttc"]),
        (Path("/usr/share/fonts/truetype/wqy"), ["wqy-zenhei.ttc"]),
    ]
    for folder, names in candidates:
        if not folder.exists():
            continue
        for name in names:
            if (folder / name).exists():
                return folder, name
    return None, None


def _write_pdf(path: Path, title: str, content: str, options) -> None:
    import pymupdf as fitz
    from markdown_it import MarkdownIt

    # 不解析回答中的原始 HTML、图片或外部资源。
    parser = MarkdownIt("commonmark", {"html": False, "breaks": True}).disable("image")
    if options.get("tables", True):
        parser.enable("table")
    body_html = parser.render(content)
    if not options.get("headings", True):
        body_html = re.sub(r"<(/?)h[1-6]>", r"<\1p>", body_html)
    font_dir, font_file = _find_cjk_font()

    font_face = (
        f'@font-face {{ font-family: "CJK"; src: url("{font_file}"); }}'
        if font_file
        else ""
    )
    css = f"""
    {font_face}
    body {{ font-family: "CJK", sans-serif; font-size: 10.5pt; line-height: 1.65; color: #222; }}
    h1 {{ font-size: 18pt; border-bottom: 1px solid #ddd; padding-bottom: 6px; margin-top: 0; }}
    h2 {{ font-size: 14pt; margin-top: 16px; color: #1a1a1a; }}
    h3 {{ font-size: 12pt; margin-top: 12px; }}
    table {{ border-collapse: collapse; width: 100%; margin: 10px 0; font-size: 9.5pt; }}
    th, td {{ border: 1px solid #bbb; padding: 5px 8px; text-align: left; }}
    th {{ background-color: #f2f4f7; }}
    pre {{ background-color: #f6f8fa; padding: 8px; border-radius: 4px; font-size: 9pt; white-space: pre-wrap; }}
    code {{ background-color: #f2f4f7; padding: 1px 4px; font-size: 9.5pt; }}
    blockquote {{ border-left: 3px solid #999; margin: 8px 0; padding-left: 10px; color: #555; }}
    """

    if options.get("style") == "compact":
        css += "body {font-size:9.5pt;line-height:1.25} p {margin:4px 0}"
    if not options.get("code", True):
        css += "pre,code {background-color:white;font-family:CJK,sans-serif;padding:0}"
    full_html = (f"<h1>{html.escape(title)}</h1>" if title else "") + body_html
    archive = fitz.Archive(str(font_dir)) if font_dir else None
    story = fitz.Story(html=full_html, user_css=css, archive=archive)

    mediabox = fitz.paper_rect("a4")
    where = mediabox + (48, 48, -48, -48)

    writer = fitz.DocumentWriter(str(path))
    try:
        more = True
        pages = 0
        while more:
            pages += 1
            if pages > 500:
                raise ValueError("PDF pagination failed")
            dev = writer.begin_page(mediabox)
            more, _ = story.place(where)
            story.draw(dev)
            writer.end_page()
    finally:
        writer.close()


# ==================== 【块 4】统一对外入口 ====================
_WRITERS = {
    "md": _write_md,
    "docx": _write_docx,
    "pdf": _write_pdf,
}


def export_document(
    user_id: str,
    title: str,
    content: str,
    fmt: str = "docx",
    *,
    mode="smart",
    source=None,
    options=None,
):
    """工具和界面共用发布路径。仅导出成功后对外返回可下载文件名。"""

    options = options or {}
    fmt = fmt.strip().lower().lstrip(".")
    if fmt not in EXPORT_FORMATS:
        raise FileError("请选择 Word、PDF 或 Markdown。")
    if not isinstance(content, str) or not content.strip():
        raise FileError("导出正文不能为空。")
    if len(content) > MAX_EXPORT_CHARS:
        raise FileError(f"单次最多导出 {MAX_EXPORT_CHARS} 字，未截断原文。")
    now = datetime.now()
    title = title.strip()[:100] or "导出文档"
    meta = dict(
        title=title,
        mode=mode,
        created=now.timestamp(),
        chars=len(content),
        source=source,
    )
    additions = []
    if options.get("date"):
        additions.append("生成日期 " + now.strftime("%Y-%m-%d"))
    if options.get("source") and source:
        additions.append("来源对话 " + source["thread"])
    text = content
    if additions:
        text += "\n\n" + " · ".join(additions)
    heading = title
    # 自动推断的首行只用于文件名，避免快捷导出时把首句重复写成标题。
    if mode != "smart" and not options.get("custom"):
        heading = ""
    elif text.lstrip().splitlines()[0].strip() == "# " + title:
        heading = ""
    catalog = Catalog(user_id)
    catalog.prepare()
    name = _safe_filename(title, fmt)
    temp = catalog.folder / (".render-" + uuid4().hex + ".tmp")
    try:
        _WRITERS[fmt](temp, heading, text, options)
        if not temp.stat().st_size:
            raise FileError("文档未生成，请重新导出。")
    except Exception:
        temp.unlink(missing_ok=True)
        raise
    meta["added_heading"] = bool(heading)
    key = catalog.publish(temp, name, meta, text)
    return dict(id=key, filename=name, format=fmt, chars=len(content))
