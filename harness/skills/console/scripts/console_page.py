#!/usr/bin/env python3
"""console_page.py: draws the console's HTML page from plain data.

It reads nothing and runs nothing. `console.py` gathers the data and calls
`render`. It imports only the standard library, so it works in an install that
has this skill's folder and nothing else.

`render(page)` takes:

    {"made": epoch,
     "numbers": [(label, text or None), ...],
     "sections": [{"name", "status", "count", "figure", "blocks": [...]}, ...],
     "scorecard": text}

A status is "act", "look", "ok", "info" (a section that only counts) or
"nodata". A block is one of:

    {"type": "note", "text": ...}
    {"type": "facts", "items": [(label, cell), ...]}
    {"type": "lines", "title": ..., "lines": [...]}
    {"type": "table", "title": ..., "columns": [label, ...], "rows": [[cell, ...]],
     "sort": (column, "ascending" or "descending") or None, "width": px}

A table may also carry "fit" (it has to fit a phone; any other table says when
it scrolls sideways), "cols" (column widths, None to share the rest) and
"stack" ({"full": [column, ...], "label": [column, ...]}: on a phone each row is
a block, the "full" cells on lines of their own after the others, and the
"label" cells with their column's name).

A cell is a string (plain text), or a dict: {"money": n}, {"int": n},
{"time": epoch or None}, or {"text": ..., "sort": n}. A dict may also carry
"share" (0 to 1, a bar behind the text), "sub" (a second line), "mark" (a status
icon beside the text) and "key" (a short name that stays on one line). A cell
with "clip" stays three lines high until it is opened: its text is cut after
two, and its "sub" after one, or its "more" ({"label": ..., "lines": [...]})
is folded under it.

Everything that comes from data is escaped. The script holds no data.
"""
from __future__ import annotations

import datetime
import html
import re

# The colors, the status icons and the font stack are copied from the proof
# page: `_LIGHT`, `_DARK`, `_ICONS` and the body font in
# scripts/health/proof_look.py. scripts/test_console_page.py holds them equal.
LIGHT = ("--bg:#eef2ef;--card:#fff;--ink:#1b211e;--mut:#4f5a54;--line:#d5ddd8;--act:#8b1e24;--actin:#fff7f5;--actsub:#ffdad7;"
         "--actwell:#74161c;--look:#fbf0d9;--lookin:#563004;--lookwell:#f1dfb9;--ok:#e0f0e6;--okin:#164a30;--okwell:#c9e4d4;"
         "--green:#1e6b47;--hot:#b3262e;--old:#e3e7e4;--oldin:#414a45;--oldwell:#d3dad6;--sh:0 1px 2px #1b211e0d,0 6px 20px #1b211e12;"
         "color-scheme:light")
DARK = ("--bg:#111513;--card:#1b211e;--ink:#edf2ee;--mut:#a4b0a8;--line:#36403a;--act:#5e161c;--actin:#ffebe9;--actsub:#f7b5b0;"
        "--actwell:#7a2229;--look:#2e2312;--lookin:#f8ce7d;--lookwell:#45351b;--ok:#162b1f;--okin:#8ee0b0;--okwell:#1f4230;"
        "--green:#5cbd8b;--hot:#e8747a;--old:#262c29;--oldin:#b7c1bb;--oldwell:#38403c;--sh:none;color-scheme:dark")
ICONS = {
    "ok": '<circle cx="12" cy="12" r="9"/><path d="m8.2 12.3 2.6 2.6 5-5.6"/>',
    "act": '<path d="M12 4 2.8 19.5h18.4z"/><path d="M12 10v4.2M12 16.9v.1"/>',
    "look": '<circle cx="12" cy="12" r="9"/><path d="M12 7.6v5.2M12 16.2v.1"/>',
    "old": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5.3l3.3 2"/>',
    "none": '<path d="M7 12h10"/>',
}
FONT = 'ui-rounded,"SF Pro Rounded",system-ui,-apple-system,"Segoe UI",Roboto,sans-serif'

# What the proof page has no name for: a table's heading row and the bar behind
# a spend name.
LIGHT_MORE = "--head:#f3f6f4;--barfill:#dcece3"
DARK_MORE = "--head:#252d29;--barfill:#243a2f"

# status: (color class, icon, the word for it)
STATUS = {
    "act": ("act", "act", "Act"),
    "look": ("look", "look", "Look"),
    "ok": ("ok", "ok", "OK"),
    "info": ("old", "none", "Info"),
    "nodata": ("old", "none", "No data"),
}
NEEDS_A_LOOK = ("act", "look")
ROWS_FIRST = 10
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def e(value) -> str:
    return html.escape(str(value), quote=True)


def when(ts: float, now: float) -> str:
    """A local time a reader can take in: `1 Jan, 10:11`, with the year when it
    isn't this one."""
    t = datetime.datetime.fromtimestamp(ts)
    year = "" if t.year == datetime.datetime.fromtimestamp(now).year else f" {t.year}"
    return f"{t.day} {MONTHS[t.month - 1]}{year}, {t:%H:%M}"


def age(ts: float, now: float) -> str:
    seconds = max(0.0, now - ts)
    if seconds < 120:
        return "just now"
    if seconds < 5400:
        return f"{seconds / 60:.0f} min ago"
    if seconds < 129600:
        hours = round(seconds / 3600)
        return f"{hours} hour{'' if hours == 1 else 's'} ago"
    return f"{seconds / 86400:.0f} days ago"


def money(value: float) -> str:
    return f"${value:,.2f}"


def icon(kind: str, size: int = 16) -> str:
    return (f'<svg class="ic" viewBox="0 0 24 24" width="{size}" height="{size}" '
            f'aria-hidden="true">{ICONS[kind]}</svg>')


def pill(status: str) -> str:
    color, mark, word = STATUS[status]
    return f'<span class="pill {color}">{icon(mark)}<span>{word}</span></span>'


def verdict(sections: list) -> tuple:
    """(status, the one line at the top). A section with no data is never
    counted as fine: the line says how many there are, and it is green only
    when there are none and something was checked."""
    statuses = [s["status"] for s in sections]
    n = sum(1 for s in statuses if s in NEEDS_A_LOOK)
    blind = statuses.count("nodata")
    said = "" if not blind else " · 1 section has no data" if blind == 1 else f" · {blind} sections have no data"
    if n:
        line = "1 section needs a look" if n == 1 else f"{n} sections need a look"
        return ("act" if "act" in statuses else "look"), line + said
    if "ok" not in statuses:
        return "nodata", "No section could be checked" + said
    return ("nodata" if blind else "ok"), "Nothing needs a look" + said


def section_id(name: str) -> str:
    return "s-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def _jumps(sections: list) -> str:
    """The sections that need a look, by name, worst first."""
    worst = sorted((s for s in sections if s["status"] in NEEDS_A_LOOK),
                   key=lambda s: NEEDS_A_LOOK.index(s["status"]))
    if not worst:
        return ""
    links = "".join(
        f'<li><a class="jump" href="#{e(section_id(s["name"]))}"><span class="mark {STATUS[s["status"]][0]}">'
        f'{icon(STATUS[s["status"]][1])}<span>{e(s["name"])}</span></span></a></li>' for s in worst)
    return f'<nav aria-label="Sections that need a look"><ul class="jumps">{links}</ul></nav>'


# ── tables ───────────────────────────────────────────────────────────────────

def _clipped(text, cell: dict) -> str:
    """One disclosure: closed it is three lines at most, open it is all there,
    by mouse, by keyboard and with scripts off."""
    more = cell.get("more")
    second = more["label"] if more else cell.get("sub", "")
    head = f'<span class="first">{e(text)}</span>' + (f' <span class="second">{e(second)}</span>' if second else "")
    rest = "" if not more else " <ul>" + " ".join(f"<li>{e(line)}</li>" for line in more["lines"]) + "</ul>"
    return f'<details class="clip"><summary>{head}</summary>{rest}</details>'


def _cell(cell, now: float) -> str:
    if not isinstance(cell, dict):
        return f'<td class="txt">{e(cell)}</td>'
    sort, cls, aside = cell.get("sort"), "txt", ""
    if "money" in cell:
        sort, text, cls = cell["money"], money(cell["money"]), "num"
    elif "int" in cell:
        sort, text, cls = cell["int"], f"{cell['int']:,}", "num"
    elif "time" in cell:
        ts, cls = cell["time"], "date"
        sort, text = (0, cell.get("never", "Never")) if ts is None else (ts, when(ts, now))
        if ts is not None:
            aside = f' <span class="age">{age(ts, now)}</span>'
    else:
        text = cell.get("text", "")
        if "sort" in cell:
            cls = "num" if cell.get("num") else "txt"
    if cell.get("key"):
        cls += " key"
    inner = f"<span>{e(text)}</span>{aside}"
    if cell.get("mark"):
        inner = f'<span class="mark {STATUS[cell["mark"]][0]}">{icon(STATUS[cell["mark"]][1])}{inner}</span>'
    # A space before each further line, so that the row's text, which the
    # filter reads, never joins two of them into one word.
    if cell.get("clip"):
        inner = _clipped(text, cell)
    elif cell.get("sub"):
        inner += f' <span class="sub">{e(cell["sub"])}</span>'
    if "share" in cell:
        cls += " barred"
        width = 100 * min(1.0, max(0.0, cell["share"]))
        inner = f'<i class="bar" style="width:{width:.1f}%"></i><div>{inner}</div>'
    value = "" if sort is None else f' data-v="{e(sort)}"'
    return f'<td class="{cls}"{value}>{inner}</td>'


_SORT_MARK = ('<svg class="so" viewBox="0 0 12 16" width="9" height="12" aria-hidden="true">'
              '<path class="up" d="M2.5 6 6 2.5 9.5 6"/><path class="dn" d="M2.5 10 6 13.5 9.5 10"/></svg>')


def _table(block: dict, now: float) -> str:
    title = block["title"]
    head = f"<h3>{e(title)}</h3>"
    if not block["rows"]:
        return head + f'<p class="note">{e(block.get("empty", "No data yet."))}</p>'
    sort_col, direction = block.get("sort") or (None, None)
    numeric = [isinstance(c, dict) and ("money" in c or "int" in c or bool(c.get("num")))
               for c in block["rows"][0]]
    ths = "".join(
        f'<th scope="col" aria-sort="{direction if i == sort_col else "none"}"{" class=num" if numeric[i] else ""}>'
        f'<button type="button">{e(label)}{_SORT_MARK}</button></th>'
        for i, label in enumerate(block["columns"]))
    stack = block.get("stack")

    def cell(i: int, c) -> str:
        td = _cell(c, now)
        if stack and i in stack.get("full", ()):
            td = td.replace('<td class="', '<td class="full ', 1)
        if stack and i in stack.get("label", ()):
            td = td.replace("<td ", f'<td data-label="{e(block["columns"][i])}" ', 1)
        return td

    rows = "".join("<tr>" + "".join(cell(i, c) for i, c in enumerate(row)) + "</tr>\n" for row in block["rows"])
    width, cols, fit = block.get("width"), block.get("cols"), block.get("fit")
    style = f' style="min-width:{int(width)}px"' if width else ""
    classes = " ".join(c for c, on in (("fit", fit), ("fixed", cols), ("stack", stack)) if on)
    classes = f' class="{classes}"' if classes else ""
    group = "" if not cols else "<colgroup>" + "".join(
        f'<col style="width:{int(w)}px">' if w else "<col>" for w in cols) + "</colgroup>"
    hint = "" if fit else (f'<p class="sidehint{" stacked" if stack else ""}">'
                           "More columns to the side. Scroll the table sideways.</p>")
    return (f'{head}<div class="tbl">{hint}<div class="edge"><div class="scroll" tabindex="0" role="region" '
            f'aria-label="{e(title)}"><table data-name="{e(title)}"{classes}{style}>{group}'
            f"<thead><tr>{ths}</tr></thead><tbody>\n{rows}</tbody></table></div></div></div>")


def _block(block: dict, now: float) -> str:
    kind = block["type"]
    if kind == "table":
        return _table(block, now)
    if kind == "facts":
        items = []
        for label, cell in block["items"]:
            td = _cell(cell, now)
            items.append(f"<div><dt>{e(label)}</dt><dd>{td[td.index('>') + 1:-len('</td>')]}</dd></div>")
        return f'<dl class="facts">{"".join(items)}</dl>'
    if kind == "lines":
        head = f'<h3>{e(block["title"])}</h3>' if block.get("title") else ""
        return head + '<ul class="lines">' + "".join(f"<li>{e(line)}</li>" for line in block["lines"]) + "</ul>"
    return f'<p class="note">{e(block["text"])}</p>'


# ── the page ─────────────────────────────────────────────────────────────────

_CHEVRON = ('<svg class="ic chev" viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">'
            '<path d="m6 9 6 6 6-6"/></svg>')


def _section(section: dict, now: float) -> str:
    status = section["status"]
    opened = " open" if status in NEEDS_A_LOOK else ""
    body = "".join(_block(b, now) for b in section["blocks"])
    return (f'<details class="card sec" id="{e(section_id(section["name"]))}"{opened}><summary>{pill(status)}'
            f'<h2>{e(section["name"])}</h2><span class="count">{e(section.get("count", ""))}</span>'
            f'<span class="figure">{e(section.get("figure", ""))}</span>{_CHEVRON}</summary>'
            f'<div class="body">{body}</div></details>')


def _number(label: str, value) -> str:
    if value is None:
        return f'<div><span class="label">{e(label)}</span><span class="big none">No data</span></div>'
    return f'<div><span class="label">{e(label)}</span><span class="big">{e(value)}</span></div>'


def render(page: dict) -> str:
    now = page["made"]
    status, line = verdict(page["sections"])
    t = datetime.datetime.fromtimestamp(now)
    made = f"{t.day} {MONTHS[t.month - 1]} {t.year}, {t:%H:%M}"
    return (
        '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
        f"<title>AgentM Console</title>\n<style>{CSS}</style>\n</head>\n<body>\n<main>\n"
        f'<header class="top"><h1>AgentM Console</h1>'
        f'<p class="verdict {STATUS[status][0]}">{icon(STATUS[status][1], 20)}<span>{e(line)}</span></p>'
        f'<p class="made">Made <time>{made}</time></p>{_jumps(page["sections"])}</header>\n'
        f'<div class="card nums">{"".join(_number(*n) for n in page["numbers"])}</div>\n'
        + "\n".join(_section(s, now) for s in page["sections"])
        + f'\n<p class="card foot">{e(page["scorecard"])}</p>\n'
        f"</main>\n<script>{JS}</script>\n</body>\n</html>\n"
    )


CSS = (":root{" + LIGHT + ";" + LIGHT_MORE + "}@media(prefers-color-scheme:dark){:root{" + DARK + ";" + DARK_MORE + "}}"
       + """
*{box-sizing:border-box;margin:0;padding:0}
[hidden]{display:none!important}
body{background:var(--bg);color:var(--ink);font:15px/1.45 """ + FONT + """;font-variant-numeric:tabular-nums;overflow-wrap:break-word}
main{max-width:1100px;margin:0 auto;padding:24px 20px 40px;display:flex;flex-direction:column;gap:12px}
.ic{fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;flex:none}
h1{font-size:24px;letter-spacing:-.02em}h2{font-size:17px}h3{font-size:14px;margin:18px 0 8px}
.top{display:flex;flex-wrap:wrap;align-items:center;gap:8px 16px;margin-bottom:4px}
.verdict{display:inline-flex;align-items:center;gap:8px;padding:6px 14px 6px 11px;border-radius:99px;font-size:17px;font-weight:650}
.made{margin-left:auto;color:var(--mut);font-size:14px}
.ok{background:var(--okwell);color:var(--okin)}.act{background:var(--act);color:var(--actin)}
.look{background:var(--lookwell);color:var(--lookin)}.old{background:var(--oldwell);color:var(--oldin)}
.card{background:var(--card);border-radius:16px;box-shadow:var(--sh);min-width:0}
.nums{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));padding:16px 0}
.nums>div{padding:0 20px;border-left:1px solid var(--line)}.nums>div:first-child{border-left:0}
.label{display:block;font-size:13px;font-weight:650;color:var(--mut);text-transform:uppercase;letter-spacing:.04em}
.big{display:block;font-size:30px;font-weight:700;line-height:1.25;letter-spacing:-.02em}
.big.none{font-size:18px;line-height:2.1;color:var(--mut)}
.sec{scroll-margin-top:8px}
.sec>summary{display:flex;align-items:center;gap:6px 14px;padding:13px 18px;cursor:pointer;list-style:none;border-radius:16px}
.sec>summary::-webkit-details-marker{display:none}
.pill{display:inline-flex;align-items:center;gap:5px;min-width:92px;padding:3px 10px 3px 8px;border-radius:99px;font-size:13px;font-weight:650;white-space:nowrap}
.sec>summary h2{white-space:nowrap}
.count{color:var(--mut);font-size:14px;min-width:0}
.figure{margin-left:auto;font-size:18px;font-weight:700;text-align:right}
.chev{color:var(--mut);transition:transform .15s}.sec[open]>summary .chev{transform:rotate(180deg)}
.body{padding:2px 18px 18px;border-top:1px solid var(--line)}
.body>h3:first-child,.body>.note:first-child,.body>.facts:first-child{margin-top:14px}
.note{margin-top:10px;max-width:80ch}
.facts{display:flex;flex-wrap:wrap;gap:12px 36px;margin-top:14px}
.facts dt{font-size:13px;color:var(--mut)}.facts dd{font-size:16px;font-weight:600}
.facts .age,.facts .sub{font-weight:400}
.lines{list-style:none;overflow-wrap:anywhere}.lines li{padding:5px 0;border-top:1px solid var(--line);font-size:14px}.lines li:first-child{border-top:0}
.tools{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;margin-bottom:8px}
input,.more{font:inherit;font-size:14px;color:var(--ink);background:var(--card);border:1px solid var(--mut);border-radius:10px;padding:6px 12px}
input{width:260px;max-width:100%}input::placeholder{color:var(--mut);opacity:1}.more{margin-top:10px;cursor:pointer;font-weight:650}
.matched,.nomatch{color:var(--mut);font-size:13px}.nomatch{padding:10px}
.scroll{overflow-x:auto;max-width:100%}
table{width:100%;border-collapse:collapse;font-size:14px}
th{background:var(--head);text-align:left;white-space:nowrap}
th button{display:inline-flex;align-items:center;gap:6px;width:100%;padding:8px 10px;border:0;background:none;color:var(--mut);font:inherit;font-size:13px;font-weight:650;cursor:pointer}
th.num button{justify-content:flex-end}
.so{flex:none;fill:none;stroke:currentColor;stroke-width:1.6;stroke-linecap:round;stroke-linejoin:round}
th[aria-sort=ascending] button,th[aria-sort=descending] button{color:var(--ink)}
th[aria-sort=ascending] .dn,th[aria-sort=descending] .up{visibility:hidden}
td{padding:8px 10px;border-top:1px solid var(--line);vertical-align:top}
td.txt{overflow-wrap:anywhere;min-width:84px}
table.fixed{table-layout:fixed}table.fixed td{font-size:13px}table.fixed td.key{white-space:normal;overflow-wrap:anywhere}
.clip>summary{display:block;cursor:pointer;list-style:none}.clip>summary::-webkit-details-marker{display:none}
.clip .first{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden}
.clip .second{display:block;color:var(--mut);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.clip .second::before{content:"\\25B8";display:inline-block;width:1.1em}.clip[open] .second::before{content:"\\25BE"}
.clip[open] .first{display:block}.clip[open] .second{white-space:normal}
.clip ul{list-style:none;padding-left:1.1em;color:var(--mut)}.clip li{padding-top:3px}
.edge{position:relative}
.edge::before,.edge::after{content:"";position:absolute;top:0;bottom:0;width:40px;pointer-events:none;display:none;z-index:2}
.edge::before{left:0;border-left:3px solid var(--mut);background:linear-gradient(to right,var(--card),transparent)}
.edge::after{right:0;border-right:3px solid var(--mut);background:linear-gradient(to left,var(--card),transparent)}
.edge.cut-left::before,.edge.cut-right::after{display:block}
.sidehint{display:none;color:var(--mut);font-size:13px;margin-bottom:6px}
.jumps{display:flex;flex-wrap:wrap;gap:6px 18px;list-style:none;font-size:14px}.top nav{flex-basis:100%}
.jump{display:inline-flex;padding:5px 12px 5px 10px;border:1px solid var(--mut);border-radius:10px;background:var(--card);color:var(--ink);text-decoration:none;font-weight:650}
.jump .mark>span{text-decoration:underline;text-underline-offset:3px}.jump:hover{background:var(--head)}
td.key{white-space:nowrap}
td.num{text-align:right;white-space:nowrap}td.date{white-space:nowrap}
.age,.sub{color:var(--mut);font-size:13px}.sub{display:block}
.mark{display:inline-flex;align-items:center;gap:6px;white-space:nowrap;background:none}
.mark.ok{color:var(--okin)}.mark.act{color:var(--hot)}.mark.look{color:var(--lookin)}.mark.old{color:var(--oldin)}
td.barred{position:relative;min-width:180px}
.bar{position:absolute;left:0;top:5px;bottom:5px;background:var(--barfill);border-radius:5px}
.barred>div{position:relative}
.foot{padding:13px 18px;color:var(--mut);font-size:13px;overflow-wrap:anywhere}
:focus-visible{outline:3px solid var(--green);outline-offset:2px}
@media(max-width:700px){main{padding:14px 12px 30px}.made{margin-left:0;flex-basis:100%}
.nums{grid-template-columns:repeat(2,minmax(0,1fr));row-gap:14px;padding:14px 0}.nums>div{padding:0 16px}.nums>div:nth-child(odd){border-left:0}
.sec>summary{flex-wrap:wrap;padding:12px 14px;gap:4px 10px}.pill{min-width:0}.sec>summary h2{flex:1}.figure{margin-left:0;font-size:16px}
.count{order:1;flex-basis:100%}.count:empty{display:none}.body{padding:2px 12px 14px}
.sidehint{display:block}
table.fit td{padding:8px 6px}table.fit th button{padding:8px 6px}table.fit td.txt,table.fit td.barred{min-width:0}
table.fit td.date{white-space:normal}table.fit td.date>div>span,table.fit td.date>span{white-space:nowrap}table.fit .age{display:block}
.sidehint.stacked{display:none}
table.stack{display:block;min-width:0!important}table.stack colgroup{display:none}table.stack thead,table.stack tbody{display:block}
table.stack thead tr{display:flex;flex-wrap:wrap;background:var(--head)}table.stack th{display:block;background:none}table.stack th button{width:auto;padding:8px 8px}
table.stack tbody tr{display:flex;flex-wrap:wrap;align-items:flex-start;gap:3px 12px;padding:10px 4px;border-top:1px solid var(--line)}
table.stack td{display:block;min-width:0;max-width:100%;padding:0;border:0;text-align:left;white-space:normal}
table.stack td.full{order:1;flex-basis:100%}table.stack td[data-label]::before{content:attr(data-label) ": ";color:var(--mut);font-size:13px}
table.stack .clip .first{display:block}}
@media(prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important}}
""")

# Sorting, filtering, "show all", the mark on a table that is cut at a side, and
# opening a section that a link at the top goes to. Without it every row shows.
JS = """
for (const link of document.querySelectorAll('a.jump')) {
  link.addEventListener('click', () => { document.getElementById(link.hash.slice(1)).open = true; });
}
for (const edge of document.querySelectorAll('.edge')) {
  const area = edge.firstElementChild, hint = edge.parentNode.querySelector('.sidehint');
  const mark = () => {
    const left = area.scrollLeft > 1, right = area.scrollLeft + area.clientWidth < area.scrollWidth - 1;
    edge.classList.toggle('cut-left', left);
    edge.classList.toggle('cut-right', right);
    if (hint && area.clientWidth) hint.style.display = left || right ? 'block' : 'none';
  };
  area.addEventListener('scroll', mark);
  const watch = new ResizeObserver(mark);
  watch.observe(area);
  watch.observe(area.firstElementChild);
}
for (const table of document.querySelectorAll('table')) {
  const body = table.tBodies[0], rows = [...body.rows], heads = [...table.tHead.rows[0].cells];
  const paged = rows.length > %d, box = table.closest('.tbl');
  let query = '', all = false, count, more, none;
  const plain = text => text.replace(/\\s+/g, ' ').trim().toLowerCase();
  rows.forEach((row, i) => { row.n = i; row.said = plain([...row.cells].map(c => c.textContent).join(' ')); });
  const show = () => {
    const found = rows.filter(row => row.said.includes(query));
    const limit = paged && !all ? %d : found.length;
    rows.forEach(row => { row.hidden = true; });
    found.sort((a, b) => a.at - b.at).slice(0, limit).forEach(row => { row.hidden = false; });
    if (!paged) return;
    count.textContent = found.length.toLocaleString('en-US') + ' of ' + rows.length.toLocaleString('en-US');
    more.textContent = 'Show all ' + found.length.toLocaleString('en-US');
    more.hidden = found.length <= limit;
    none.hidden = found.length > 0;
  };
  const value = (row, i) => {
    const cell = row.cells[i];
    return cell.dataset.v === undefined ? cell.textContent.trim() : Number(cell.dataset.v);
  };
  const order = (i, way) => {
    const sorted = [...rows].sort((a, b) => {
      const x = value(a, i), y = value(b, i);
      const c = typeof x === 'number' ? x - y : x.localeCompare(y, undefined, {numeric: true, sensitivity: 'base'});
      return c * way || a.n - b.n;
    });
    sorted.forEach((row, at) => { row.at = at; body.appendChild(row); });
    show();
  };
  rows.forEach(row => { row.at = row.n; });
  heads.forEach((th, i) => th.querySelector('button').addEventListener('click', () => {
    const was = th.getAttribute('aria-sort');
    const numbers = rows[0].cells[i].dataset.v !== undefined;
    const next = was === 'ascending' ? 'descending' : was === 'descending' ? 'ascending' : numbers ? 'descending' : 'ascending';
    heads.forEach(h => h.setAttribute('aria-sort', h === th ? next : 'none'));
    order(i, next === 'ascending' ? 1 : -1);
  }));
  if (paged) {
    const tools = document.createElement('div'), input = document.createElement('input');
    tools.className = 'tools';
    input.type = 'search';
    input.placeholder = 'Filter rows';
    input.setAttribute('aria-label', 'Filter ' + table.dataset.name);
    count = document.createElement('span');
    count.className = 'matched';
    count.setAttribute('aria-live', 'polite');
    tools.append(input, count);
    box.prepend(tools);
    none = document.createElement('p');
    none.className = 'nomatch';
    none.textContent = 'No rows match.';
    more = document.createElement('button');
    more.type = 'button';
    more.className = 'more';
    box.append(none, more);
    input.addEventListener('input', () => { query = plain(input.value); show(); });
    more.addEventListener('click', () => { all = true; show(); });
    show();
  }
}
""" % (ROWS_FIRST, ROWS_FIRST)
