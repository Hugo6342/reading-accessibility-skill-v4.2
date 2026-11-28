#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_reader.py — HTML 交互阅读器生成器（V2.3.2，零依赖）
读取语义分析数据 JSON + HTML 模板，注入安全转义后的数据，生成可离线打开的独立 HTML。

核心数据：title、mode、segments[].blocks、original_text、conservative。
每个 block 包含 text、role、priority（精读/速览/跳读）、sentences、preview，
以及可选 emphasis（相对本块的 start/end/text/score 区间）。
原文模式使用 original_text 逐字恢复；辅助版只生成一份文本 DOM。

用法:
    python build_reader.py data.json output.html
    python build_reader.py data.json output.html path/to/reader_template.html
    python build_reader.py --from-text input.txt output.html   # 从纯文本快速构建（自动切句，全标重点读）
"""
import sys
import os
import json
import re
import base64

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_TEMPLATE = os.path.join(HERE, '..', 'assets', 'reader_template.html')
KATEX_DIR = os.path.join(HERE, '..', 'assets', 'vendor', 'katex')
SENT_SPLIT = re.compile(r'([。！？；.!?])')


def _load_media_module():
    import importlib.util as _ilu
    path = os.path.join(HERE, 'media.py')
    spec = _ilu.spec_from_file_location('media', path)
    module = _ilu.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _inline_katex_fonts(css, fonts_dir):
    """把 KaTeX CSS 中的 fonts/*.woff2 引用替换为 data URI，保证 HTML 自包含。"""
    def repl(match):
        name = match.group(1).strip().strip('"\'')
        if '/' in name:
            name = name.rsplit('/', 1)[-1]
        path = os.path.join(fonts_dir, name)
        if not os.path.isfile(path):
            return match.group(0)
        with open(path, 'rb') as fh:
            encoded = base64.b64encode(fh.read()).decode('ascii')
        mime = 'font/woff2' if name.lower().endswith('.woff2') else 'font/woff'
        return 'url(data:%s;base64,%s)' % (mime, encoded)

    css = re.sub(r'url\((?:\./)?fonts/([^)]+)\)', repl, css)
    # 仓库只保留 woff2，删除未内联的 woff/ttf 回退，避免引用不存在的文件。
    css = re.sub(
        r',\s*url\((?:\./)?fonts/[^)]+\.(?:woff|ttf)\)\s*format\("(?:woff|truetype)"\)',
        '', css)
    return css


def load_katex_assets():
    """读取内置离线 KaTeX 的 CSS（字体已内联）与 JS。"""
    css_path = os.path.join(KATEX_DIR, 'katex.min.css')
    js_path = os.path.join(KATEX_DIR, 'katex.min.js')
    if not os.path.isfile(css_path) or not os.path.isfile(js_path):
        raise FileNotFoundError('缺少内置 KaTeX 资源：%s' % KATEX_DIR)
    with open(css_path, 'r', encoding='utf-8') as fh:
        css = _inline_katex_fonts(fh.read(), os.path.join(KATEX_DIR, 'fonts'))
    with open(js_path, 'r', encoding='utf-8') as fh:
        js = fh.read()
    return {'css': css, 'js': js}



def split_sentences(text):
    """V4.1: delegate to the unified sentence splitter, consistent with acs.py/analyze.py."""
    import importlib.util as _ilu, os as _os
    _here = _os.path.dirname(_os.path.abspath(__file__))
    _spec = _ilu.spec_from_file_location("sentence_splitter", _os.path.join(_here, "sentence_splitter.py"))
    _ss = _ilu.module_from_spec(_spec); _spec.loader.exec_module(_ss)
    return [sp.text.strip() for sp in _ss.split_sentences_spans(text) if sp.text.strip()] or [text.strip()]


def build_data_from_text(text, title="阅读辅助", analysis=None):
    """从纯文本构建数据：调用统一处理层 analyze.route_text（V2.3）。
    有 Agent analysis 时用语义路由；无则保守模式（全文呈现，不贴标签，不折叠）。"""
    try:
        import importlib.util as _ilu
        _ap = os.path.join(HERE, 'analyze.py')
        _spec = _ilu.spec_from_file_location('analyze', _ap)
        _am = _ilu.module_from_spec(_spec); _spec.loader.exec_module(_am)
        result = _am.route_text(text, analysis=analysis)
        result["title"] = title
        meta = result.pop("_meta", None) or {}
        diagnostic = meta.get("diagnostic") or {}
        media = diagnostic.get("media") or {}
        if media.get("issues"):
            result["media_issues"] = media["issues"]
        return result
    except Exception:
        import traceback as _tb
        _tb.print_exc()
        segs_raw = [s.strip() for s in re.split(r'\n\s*\n', text.strip()) if s.strip()]
        segments = []
        for i, s in enumerate(segs_raw, 1):
            segments.append({
                "seg_no": i, "priority": None, "reason": None,
                "original": s, "sentences": split_sentences(s),
                "blocks": [{"text": s, "role": None, "priority": None,
                            "sentences": split_sentences(s), "preview": None}],
                "foldable": False,
            })
        return {"title": title, "mode": "聚焦阅读", "high_risk": False,
                "segments": segments, "original_text": text, "conservative": True}


def inject(template_html, data, katex_assets=None):
    """把 data 注入 __READER_DATA__，并把离线 KaTeX 的 CSS/JS 注入模板占位符。"""
    # 用 json.dumps(ensure_ascii=False) 后再转义 </script> 防止破出脚本块
    raw = json.dumps(data, ensure_ascii=False)
    safe = raw.replace('</script>', '<\\/script>')
    if '__READER_DATA__' not in template_html:
        raise ValueError("模板中未找到 __READER_DATA__ 占位符")
    result = template_html.replace('__READER_DATA__', safe)
    if '__KATEX_CSS__' in result or '__KATEX_JS__' in result:
        assets = katex_assets if katex_assets is not None else load_katex_assets()
        result = result.replace('__KATEX_CSS__', assets['css'])
        result = result.replace('__KATEX_JS__', assets['js'])
    return result


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        sys.exit(1)

    if args[0] == '--from-text':
        if len(args) < 3:
            print("用法: build_reader.py --from-text input.txt output.html [analysis.json] [template]")
            sys.exit(1)
        with open(args[1], 'r', encoding='utf-8') as f:
            text = f.read()
        analysis = None
        if len(args) > 3 and not args[3].endswith('.html'):
            with open(args[3], 'r', encoding='utf-8') as f:
                analysis = json.load(f)
        data = build_data_from_text(text, analysis=analysis)
        out_path = args[2]
        tpl_idx = 4 if analysis else 3
        tpl_path = args[tpl_idx] if len(args) > tpl_idx else DEFAULT_TEMPLATE
    else:
        if len(args) < 2:
            print("用法: build_reader.py data.json output.html [template]")
            sys.exit(1)
        with open(args[0], 'r', encoding='utf-8') as f:
            data = json.load(f)
        out_path = args[1]
        tpl_path = args[2] if len(args) > 2 else DEFAULT_TEMPLATE

    with open(tpl_path, 'r', encoding='utf-8') as f:
        template = f.read()

    data_dir = os.getcwd() if args[0] == '--from-text' else os.path.dirname(os.path.abspath(args[0]))
    base_dirs = [os.path.dirname(os.path.abspath(out_path)), data_dir, os.getcwd()]
    prior_issues = list(data.get('media_issues') or [])
    data, media_issues = _load_media_module().prepare_media_assets(data, base_dirs)
    data['media_issues'] = prior_issues + media_issues

    html = inject(template, data)
    with open(out_path, 'w', encoding='utf-8') as f:
        f.write(html)
    print(f"已生成 HTML 阅读器：{out_path}")
    print(f"  段数：{len(data.get('segments', []))}  模式：{data.get('mode','?')}")
    if media_issues:
        print(f"  媒体问题：{len(media_issues)} 项（已在页面标注，未静默丢弃）")
    print("  已内联图片、KaTeX 与字体；离线运行，无需联网。")


if __name__ == '__main__':
    main()
