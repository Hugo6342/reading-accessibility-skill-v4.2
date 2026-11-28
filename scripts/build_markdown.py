#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""build_markdown.py — 从统一 route_data.json 生成轻量 Markdown。

只消费 analyze.route_text 已生成的结构化结果，不重新进行语义分析。
保留标题层级、原文顺序和已校验的局部 emphasis，不模拟 HTML 控件。

用法:
    python build_markdown.py route_data.json output.md
"""
import json
import os
import sys


def _load_media_module():
    import importlib.util as _ilu
    here = os.path.dirname(os.path.abspath(__file__))
    spec = _ilu.spec_from_file_location('media', os.path.join(here, 'media.py'))
    module = _ilu.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _escape_table_cell(value):
    return str(value).replace('\\', '\\\\').replace('|', '\\|').replace('\n', ' ').strip()


def render_media_block(block):
    """把图片/公式/表格块渲染为 Markdown；不可用时给出明确提示，不输出占位符。"""
    kind = block.get('kind')
    if kind == 'image':
        caption = block.get('caption') or block.get('alt') or '图片'
        if block.get('media_status') == 'unavailable':
            error = block.get('media_error') or '图片文件不存在'
            return f"> **图表无法显示：{error}**  \n> {caption}"
        alt = block.get('alt') or caption
        src = block.get('src') or ''
        return f"![{alt}]({src})\n\n*{caption}*"
    if kind == 'formula':
        form = block.get('form')
        latex = block.get('latex')
        mathml = block.get('mathml')
        unicode_text = block.get('text') if form == 'unicode' else None
        if not unicode_text and form == 'unicode':
            unicode_text = block.get('alt')
        if not latex and form in ('latex_block', 'latex_inline'):
            latex = block.get('text')
        if block.get('media_status') == 'unavailable':
            error = block.get('media_error') or '公式数据不可用'
            source = latex or mathml or unicode_text
            body = f"> **公式无法显示：{error}**"
            if source:
                body += f"\n>\n> `{source}`"
            return body
        if form == 'mathml' and mathml:
            return str(mathml).strip()
        if form == 'unicode' and unicode_text:
            return str(unicode_text)
        if not latex:
            return "> **公式无法显示：缺少 LaTeX 源。**"
        if form == 'latex_inline':
            return f"${latex}$"
        return f"$$\n{latex}\n$$"
    if kind == 'table':
        header = block.get('header') or []
        rows = block.get('rows') or []
        lines = []
        if header:
            lines.append('| ' + ' | '.join(_escape_table_cell(h) for h in header) + ' |')
            lines.append('| ' + ' | '.join('---' for _ in header) + ' |')
        for row in rows:
            lines.append('| ' + ' | '.join(_escape_table_cell(cell) for cell in row) + ' |')
        table = '\n'.join(lines)
        caption = block.get('caption')
        return f"{table}\n\n*{caption}*" if caption else table
    return block.get('text') or ''


def render_block_text(block):
    """在原文块内插入已校验 emphasis；除 Markdown 标记外不修改字符。"""
    text = block.get("text") or ""
    points = {0, len(text)}
    for item in block.get("emphasis") or []:
        start = max(0, int(item.get("start", 0)))
        end = min(len(text), int(item.get("end", 0)))
        if start < end:
            points.add(start)
            points.add(end)
    ordered = sorted(points)
    ranges = block.get("emphasis") or []
    parts = []
    for left, right in zip(ordered, ordered[1:]):
        if left == right:
            continue
        value = text[left:right]
        emphasized = any(
            int(item.get("start", 0)) <= left and right <= int(item.get("end", 0))
            for item in ranges
        )
        parts.append(f"**{value}**" if emphasized else value)
    return "".join(parts)


def render_segment(segment):
    blocks = segment.get("blocks") or []
    if len(blocks) == 1 and blocks[0].get("heading_level") is not None:
        level = max(0, min(6, int(blocks[0]["heading_level"])))
        prefix = "#" * min(6, level + 1)
        return f"{prefix} {blocks[0].get('text') or ''}"

    original = segment.get("original") or ""
    cursor = 0
    chunks = []
    text_buffer = []

    def flush_text():
        if text_buffer:
            value = "".join(text_buffer)
            text_buffer.clear()
            if value.strip():
                chunks.append(value)

    for block in blocks:
        if block.get("kind") in ("image", "table", "formula"):
            # 媒体块前后都要断开，避免 Markdown 表格/公式紧贴在正文行尾。
            flush_text()
            rendered = render_media_block(block)
            if rendered.strip():
                chunks.append(rendered)
            continue
        text = block.get("text") or ""
        at = original.find(text, cursor)
        if at < 0:
            at = original.find(text)
        if at < 0:
            text_buffer.append(render_block_text(block))
            continue
        if at > cursor:
            text_buffer.append(original[cursor:at])
        text_buffer.append(render_block_text(block))
        cursor = at + len(text)
    if cursor < len(original):
        text_buffer.append(original[cursor:])
    flush_text()
    return "\n\n".join(chunks) if chunks else original


def render_markdown(data, include_modules=True):
    sections = [f"# {data.get('title') or '阅读辅助'}"]
    modules = data.get("modules") or []
    if include_modules and modules:
        module_parts = ["## 理解框架"]
        for module in modules:
            module_parts.append(f"### {module.get('title') or '内容模块'}\n\n{module.get('content') or ''}")
        sections.append("\n\n".join(module_parts))
    body = "\n\n".join(render_segment(segment) for segment in data.get("segments") or [])
    sections.append("## 辅助阅读正文\n\n" + body)
    return "\n\n".join(sections).rstrip() + "\n"


def _extract_asset_roots(argv):
    roots, cleaned = [], []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == '--asset-root':
            if i + 1 >= len(argv):
                raise SystemExit('--asset-root 需要一个目录参数')
            roots.append(argv[i + 1])
            i += 2
            continue
        if arg.startswith('--asset-root='):
            roots.append(arg.split('=', 1)[1])
            i += 1
            continue
        cleaned.append(arg)
        i += 1
    return cleaned, roots


def main():
    args, asset_roots = _extract_asset_roots(sys.argv[1:])
    if len(args) != 2:
        print(__doc__)
        sys.exit(1)
    with open(args[0], "r", encoding="utf-8") as file:
        data = json.load(file)
    base_dirs = [os.path.dirname(os.path.abspath(args[1])),
                 os.path.dirname(os.path.abspath(args[0])), os.getcwd()]
    prior_issues = list(data.get("media_issues") or [])
    media_module = _load_media_module()
    data, media_issues = media_module.prepare_media_assets(
        data, base_dirs, allowed_roots=base_dirs, asset_roots=asset_roots)
    data["media_issues"] = media_module.dedupe_media_issues(prior_issues + media_issues)
    markdown = render_markdown(data)
    with open(args[1], "w", encoding="utf-8", newline="\n") as file:
        file.write(markdown)
    print(f"已生成 Markdown：{args[1]}")
    print(f"  段数：{len(data.get('segments') or [])}（复用统一分析数据）")


if __name__ == "__main__":
    main()
