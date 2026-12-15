#!/usr/bin/env python3
"""Render the documentation set into one self-contained HTML file.

This bundles ``docs/handbook.md`` and the reference documents listed in
``_ORDER`` into a single ``docs/handbook.html`` that opens directly in any
browser. The root README, the index ``docs/README.md``, and the README files next
to the code are not included. Links between the documents are copied unchanged and
point to the Markdown files. The committed Markdown remains the source of truth.

The converter uses the Python standard library only. It supports the Markdown
subset used by this repository: ATX headings, fenced code blocks, GitHub-style
pipe tables, ordered and unordered lists, block quotes, horizontal rules,
paragraphs, and inline code, bold, and links.

Usage:
    python tools/build_docs_handbook.py [--out docs/handbook.html]
"""

from __future__ import annotations

import argparse
import html
import re
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_DOCS_DIR = _REPO_ROOT / "docs"

# Documents are concatenated in this order. handbook.md leads because it is the
# guided overview; the remaining references follow in reading order.
_ORDER = [
    "handbook.md",
    "quick_reference.md",
    "system_tour.md",
    "algorithms.md",
    "state_machine.md",
    "orchestration_flow.md",
    "context_ownership.md",
    "safety.md",
    "carmaker_testrun_selection.md",
    "kpis.md",
    "telemetry_columns.md",
    "extending.md",
    "test_organization.md",
    "style_guide.md",
]

_INLINE_CODE = re.compile(r"`([^`]+)`")
_BOLD = re.compile(r"\*\*([^*]+)\*\*")
_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")


def _render_inline(text: str) -> str:
    """Convert inline Markdown in a single line to HTML.

    Args:
        text: Raw Markdown text for one line (no block structure).

    Returns:
        HTML string with code, link, and bold spans applied and all other
        characters HTML-escaped.
    """
    placeholders: list[str] = []

    def _stash_code(match: re.Match[str]) -> str:
        placeholders.append("<code>" + html.escape(match.group(1)) + "</code>")
        return f"\x00{len(placeholders) - 1}\x00"

    # Protect code spans from escaping and further inline processing.
    text = _INLINE_CODE.sub(_stash_code, text)
    text = html.escape(text)
    text = _LINK.sub(lambda m: f'<a href="{m.group(2)}">{m.group(1)}</a>', text)
    text = _BOLD.sub(lambda m: f"<strong>{m.group(1)}</strong>", text)

    def _restore(match: re.Match[str]) -> str:
        return placeholders[int(match.group(1))]

    return re.sub(r"\x00(\d+)\x00", _restore, text)


def _render_table(rows: list[str]) -> str:
    """Render a GitHub-style pipe table to HTML.

    Args:
        rows: Table lines, including the header and the ``---`` separator row.

    Returns:
        An HTML ``<table>`` element.
    """

    def _cells(line: str) -> list[str]:
        stripped = line.strip().strip("|")
        cells: list[str] = []
        buf: list[str] = []
        i = 0
        while i < len(stripped):
            ch = stripped[i]
            if ch == "\\" and i + 1 < len(stripped) and stripped[i + 1] == "|":
                buf.append("|")
                i += 2
                continue
            if ch == "|":
                cells.append("".join(buf).strip())
                buf = []
                i += 1
                continue
            buf.append(ch)
            i += 1
        cells.append("".join(buf).strip())
        return cells

    header = _cells(rows[0])
    body = [_cells(line) for line in rows[2:]]
    out = ["<table>", "<thead><tr>"]
    out += [f"<th>{_render_inline(cell)}</th>" for cell in header]
    out.append("</tr></thead>")
    out.append("<tbody>")
    for record in body:
        cells = "".join(f"<td>{_render_inline(c)}</td>" for c in record)
        out.append(f"<tr>{cells}</tr>")
    out.append("</tbody></table>")
    return "".join(out)


def _is_table_separator(line: str) -> bool:
    """Return True if ``line`` is a Markdown table separator row."""
    stripped = line.strip().strip("|")
    if "|" not in stripped and "-" not in stripped:
        return False
    return bool(re.fullmatch(r"[\s:|-]+", line.strip())) and "-" in line


def _markdown_to_html(text: str) -> str:
    """Convert a Markdown document to an HTML fragment.

    Args:
        text: Full Markdown source of one document.

    Returns:
        An HTML fragment (no surrounding ``<html>`` document).
    """
    lines = text.splitlines()
    out: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]

        # Fenced code block.
        if line.lstrip().startswith("```"):
            i += 1
            code: list[str] = []
            while i < n and not lines[i].lstrip().startswith("```"):
                code.append(html.escape(lines[i]))
                i += 1
            i += 1  # skip closing fence
            code_block = "\n".join(code)
            out.append(f"<pre><code>{code_block}</code></pre>")
            continue

        # Blank line.
        if not line.strip():
            i += 1
            continue

        # Heading.
        heading = re.match(r"(#{1,6})\s+(.*)$", line)
        if heading:
            level = len(heading.group(1))
            raw_title = heading.group(2).strip()
            rendered = _render_inline(raw_title)
            slug = re.sub(r"[^a-z0-9\s-]", "", raw_title.lower())
            slug = re.sub(r"\s+", "-", slug).strip("-")
            if slug:
                out.append(f'<h{level} id="{slug}">{rendered}</h{level}>')
            else:
                out.append(f"<h{level}>{rendered}</h{level}>")
            i += 1
            continue

        # Horizontal rule.
        if re.fullmatch(r"-{3,}", line.strip()):
            out.append("<hr>")
            i += 1
            continue

        # Table.
        if "|" in line and i + 1 < n and _is_table_separator(lines[i + 1]):
            table: list[str] = [line]
            i += 1
            while i < n and "|" in lines[i] and lines[i].strip():
                table.append(lines[i])
                i += 1
            out.append(_render_table(table))
            continue

        # Block quote.
        if line.lstrip().startswith(">"):
            quote: list[str] = []
            while i < n and lines[i].lstrip().startswith(">"):
                quote.append(_render_inline(lines[i].lstrip()[1:].strip()))
                i += 1
            quote_html = "<br>".join(quote)
            out.append(f"<blockquote>{quote_html}</blockquote>")
            continue

        # Lists (unordered or ordered).
        list_match = re.match(r"\s*([-*]|\d+\.)\s+", line)
        if list_match:
            ordered = bool(re.match(r"\s*\d+\.\s+", line))
            tag = "ol" if ordered else "ul"
            items: list[str] = []
            while i < n and re.match(r"\s*([-*]|\d+\.)\s+", lines[i]):
                content = re.sub(r"\s*([-*]|\d+\.)\s+", "", lines[i], count=1)
                items.append(f"<li>{_render_inline(content)}</li>")
                i += 1
            items_html = "".join(items)
            out.append(f"<{tag}>{items_html}</{tag}>")
            continue

        # Paragraph.
        para: list[str] = []
        while i < n and lines[i].strip() and not lines[i].lstrip().startswith(("```", "#", ">")):
            if re.match(r"\s*([-*]|\d+\.)\s+", lines[i]):
                break
            if "|" in lines[i] and i + 1 < n and _is_table_separator(lines[i + 1]):
                break
            para.append(_render_inline(lines[i].strip()))
            i += 1
        para_html = " ".join(para)
        out.append(f"<p>{para_html}</p>")

    return "\n".join(out)


_HTML_HEADER = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>dil-takeover-platform - Documentation Handbook</title>
<style>
body { font-family: -apple-system, Segoe UI, Roboto, Helvetica, Arial, sans-serif;
       line-height: 1.5; max-width: 50rem; margin: 2rem auto; padding: 0 1rem;
       color: #1b1f23; }
h1, h2, h3, h4 { line-height: 1.25; }
h1 { border-bottom: 2px solid #d0d7de; padding-bottom: .3rem; }
h2 { border-bottom: 1px solid #d0d7de; padding-bottom: .2rem; margin-top: 2rem; }
code { background: #f6f8fa; padding: .1rem .3rem; border-radius: 4px;
       font-family: SFMono-Regular, Consolas, monospace; font-size: .9em; }
pre { background: #f6f8fa; padding: 1rem; border-radius: 6px; overflow-x: auto; }
pre code { background: none; padding: 0; }
table { border-collapse: collapse; width: 100%; margin: 1rem 0; }
th, td { border: 1px solid #d0d7de; padding: .4rem .6rem; text-align: left;
         vertical-align: top; }
th { background: #f6f8fa; }
blockquote { border-left: 4px solid #d0d7de; margin: 1rem 0; padding: .2rem 1rem;
             color: #57606a; }
hr { border: none; border-top: 1px solid #d0d7de; margin: 2rem 0; }
.doc-separator { border-top: 3px double #d0d7de; margin: 3rem 0 1rem; }
</style>
</head>
<body>
"""

_HTML_FOOTER = "</body>\n</html>\n"


def build_handbook(out_path: Path) -> Path:
    """Render all documents into a single HTML file.

    Args:
        out_path: Destination path for the generated HTML file.

    Returns:
        The path that was written.

    Raises:
        FileNotFoundError: If a listed source document is missing.
    """
    parts: list[str] = [_HTML_HEADER]
    for index, rel in enumerate(_ORDER):
        source = (_DOCS_DIR / rel).resolve()
        if not source.is_file():
            raise FileNotFoundError(f"Missing documentation source: {source}")
        if index > 0:
            parts.append('<div class="doc-separator"></div>')
        parts.append(f"<!-- source: {source.relative_to(_REPO_ROOT).as_posix()} -->")
        parts.append(_markdown_to_html(source.read_text(encoding="utf-8")))
    parts.append(_HTML_FOOTER)
    out_path.write_text("\n".join(parts), encoding="utf-8")
    return out_path


def main() -> int:
    """Command-line entry point.

    Returns:
        Process exit code (0 on success).
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        type=Path,
        default=_DOCS_DIR / "handbook.html",
        help="Output HTML path (default: docs/handbook.html).",
    )
    args = parser.parse_args()
    written = build_handbook(args.out)
    print(f"Wrote {written}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
