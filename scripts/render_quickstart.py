"""Build the offline Windows guide from the two release quick starts."""

import re
import shutil
from html import escape
from pathlib import Path


# The release pages use a small, deliberately restricted subset of Markdown.
_INLINE = re.compile(r"`([^`]+)`|\*\*(.+?)\*\*|\[([^\]]+)\]\((https://[^\s<>\"()]+|quickstart\.(?:en|zh-CN)\.md)\)")
_IMAGE = re.compile(r"!\[([^\]]*)\]\((images/quickstart/[a-zA-Z0-9_-]+\.png)\)")
_ITEM = re.compile(r"(?:(\d+)\.|-)\s+(.+)")


def _inline(line: str) -> str:
    result, pos = [], 0
    for match in _INLINE.finditer(line):
        result.append(escape(line[pos:match.start()]))
        code, bold, label, url = match.groups()
        if code:
            result.append(f"<code>{escape(code)}</code>")
        elif bold:
            result.append(f"<strong>{_inline(bold)}</strong>")
        else:
            url = {"quickstart.en.md": "#en", "quickstart.zh-CN.md": "#zh"}.get(url, url)
            result.append(f'<a href="{escape(url)}">{escape(label)}</a>')
        pos = match.end()
    result.append(escape(line[pos:]))
    return "".join(result)


def _page(source: Path, images: set[str]) -> str:
    html, paragraph = [], []
    active_list = None

    def finish():
        nonlocal active_list
        if active_list:
            html.append(f"</{active_list}>")
            active_list = None
        if paragraph:
            html.append(f"<p>{_inline(' '.join(paragraph))}</p>")
            paragraph.clear()

    for raw in source.read_text(encoding="utf-8-sig").splitlines():
        line = re.sub(r" · \[[^]]+\]\(macOS\.md(?:#[^)]*)?\)$", "", raw.strip())
        image = _IMAGE.fullmatch(line)
        item = _ITEM.fullmatch(line)
        if item:
            tag = "ol" if item[1] else "ul"
            if tag != active_list:
                finish()
                active_list = tag
                start = f' start="{int(item[1])}"' if item[1] and item[1] != "1" else ""
                html.append(f"<{tag}{start}>")
            html.append(f"<li>{_inline(item[2])}</li>")
        elif line and not line.startswith(("# ", "## ", "> ", "![")):
            if active_list:
                finish()
            paragraph.append(line)
        else:
            finish()
            if image:
                alt, path = image.groups()
                images.add(path)
                html.append(f'<figure><a href="{path}"><img src="{path}" alt="{escape(alt)}"></a></figure>')
            elif line.startswith("!["):
                raise ValueError(f"Unsupported screenshot path in {source.name}")
            elif line.startswith("# "):
                html.append(f"<h1>{_inline(line[2:])}</h1>")
            elif line.startswith("## "):
                html.append(f"<h2>{_inline(line[3:])}</h2>")
            elif line.startswith("> "):
                html.append(f"<blockquote>{_inline(line[2:])}</blockquote>")
    finish()
    return "\n".join(html)


_STYLE = """
:root { color-scheme: dark; --ink: #f4f7f5; --line: #2b3430; --accent: #82ed70; }
* { box-sizing: border-box; }
body { margin: 0; background: #0e100f; color: #cbd3cf;
       font: 16px/1.7 "Segoe UI", "Microsoft YaHei UI", sans-serif; overflow-wrap: anywhere; }
header { position: sticky; top: 0; background: #121513; border-bottom: 1px solid var(--line); }
nav, main { max-width: 976px; margin: auto; padding: 0 28px; }
nav { display: flex; align-items: center; gap: 4px; min-height: 62px; }
nav strong { font-size: 20px; letter-spacing: -.6px; margin-right: auto; }
nav strong::before { content: ""; display: inline-block; width: 9px; height: 9px;
                     border-radius: 50%; background: #44d62c; margin: 0 10px 2px 0; }
nav a { color: #bcc7c1; padding: 4px 13px; border-radius: 7px; font-size: 14px; text-decoration: none; }
nav a:hover { background: #252b28; }
#en:target ~ header .english, #zh:not(:target) ~ header .english, #zh:target ~ header .chinese
    { color: var(--accent); background: #203522; }
#zh:target ~ main [lang="en"], #zh:not(:target) ~ main [lang="zh-CN"] { display: none; }
main { padding-bottom: 64px; }
h1, h2, strong { color: var(--ink); }
h1, h2 { line-height: 1.25; letter-spacing: -.025em; }
h1 { margin: 44px 0 16px; font-size: clamp(27px, 4vw, 38px); }
h2 { font-size: 24px; margin: 34px 0 14px; padding-top: 24px; border-top: 1px solid var(--line); }
p { margin: 10px 0; }
main a { color: var(--accent); text-underline-offset: .2em; }
a:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
ol, ul { padding-left: 1.5em; }
li { padding-left: .3em; margin: 7px 0; }
li::marker { font-weight: 650; color: var(--accent); }
code { font: .91em Consolas, monospace; background: #252c28; border-radius: 4px;
       color: #ebf5ef; padding: 2px 5px; }
blockquote { margin: 14px 0; padding: 14px 20px; border-left: 3px solid #44d62c;
             color: #e0eddf; background: #171f19; border-radius: 0 9px 9px 0; }
figure { margin: 22px 0; }
figure a { display: block; width: fit-content; max-width: 100%; margin: auto; cursor: zoom-in; }
img { display: block; width: auto; height: auto; max-width: 100%; max-height: 780px;
      border: 1px solid #36403b; border-radius: 12px; }
@media print {
  :root { color-scheme: light; --line: #ddd; --ink: black; --accent: #1f5d13; }
  header { display: none; }
  body, blockquote, code { background: white; color: black; }
  h2 { break-after: avoid; }
  img { max-height: 70vh; break-inside: avoid; }
}
"""


def render(docs: Path, app: Path) -> None:
    """Write a self-contained, script-free guide with only local screenshot assets."""
    images: set[str] = set()
    en = _page(docs / "quickstart.en.md", images)
    zh = _page(docs / "quickstart.zh-CN.md", images)
    app.mkdir(parents=True, exist_ok=True)
    for path in sorted(images):
        (app / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(docs / path, app / path)
    html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:; style-src 'unsafe-inline'">
<title>ImageLab · Quick start / 快速开始</title>
<style>{_STYLE}</style>
</head>
<body>
<div id="en"></div><div id="zh"></div>
<header><nav><strong>ImageLab</strong>
<a class="english" lang="en" href="#en">English</a>
<a class="chinese" lang="zh-CN" href="#zh">简体中文</a>
</nav></header>
<main>
<article lang="en">{en}</article>
<article lang="zh-CN">{zh}</article>
</main>
</body></html>
"""
    (app / "START-HERE.html").write_text(html, encoding="utf-8", newline="\n")
