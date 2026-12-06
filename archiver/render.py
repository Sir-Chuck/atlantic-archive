"""Static site: one page and one CSV per ISO week, plus index.html."""
from __future__ import annotations

import csv
import io
import os
from datetime import date
from html import escape
from pathlib import Path

from . import config
from .store import primary_section
from .textutil import parse_iso

SECTION_NAMES = {
    "ideas": "Ideas", "politics": "Politics", "culture": "Culture",
    "technology": "Technology", "science": "Science", "health": "Health",
    "books": "Books", "family": "Family", "international": "Global",
    "global": "Global", "national": "National", "economy": "Economy",
    "education": "Education", "business": "Business",
    "entertainment": "Entertainment", "magazine": "Magazine",
    "photo": "Photo", "video": "Video", "podcasts": "Podcasts",
    "newsletters": "Newsletters", "projects": "Projects",
    "national-security": "National Security", "uncategorized": "Uncategorized",
}


def section_name(slug: str) -> str:
    return SECTION_NAMES.get(slug, slug.replace("-", " ").title())


def week_range(week: str) -> tuple[date, date]:
    y, w = week.split("-W")
    return date.fromisocalendar(int(y), int(w), 1), date.fromisocalendar(int(y), int(w), 7)


def _fmt_range(week: str) -> str:
    a, b = week_range(week)
    left = a.strftime("%b %-d")
    right = b.strftime("%-d, %Y") if a.month == b.month else b.strftime("%b %-d, %Y")
    return f"{left} – {right}"


def _fmt_dt(iso: str, date_only: bool = False) -> str:
    dt = parse_iso(iso).astimezone(config.TZ)
    return dt.strftime("%a %b %-d") if date_only else dt.strftime("%a %b %-d, %-I:%M %p ET")


def _sitemap_only(a: dict) -> bool:
    return not any(s.startswith("feed:") for s in a.get("sources", []))


def _slug_title(url: str) -> str:
    """Readable stand-in title from the URL slug, for sitemap-only articles."""
    parts = [p for p in url.rstrip("/").split("/") if p]
    slug = parts[-2] if len(parts) >= 2 and parts[-1].isdigit() else parts[-1]
    words = slug.replace("-", " ").strip()
    return words[:1].upper() + words[1:]


CSS = """
:root{--fg:#1a1a1a;--muted:#666;--bg:#fbfaf7;--card:#fff;--line:#e6e2d9;--accent:#b3261e;--done:#9a9a9a}
@media (prefers-color-scheme:dark){:root{--fg:#ececec;--muted:#a3a3a3;--bg:#141414;--card:#1d1d1d;--line:#333;--accent:#ff8a80;--done:#777}}
*{box-sizing:border-box}
body{margin:0;font:17px/1.5 Georgia,"Times New Roman",serif;color:var(--fg);background:var(--bg);-webkit-text-size-adjust:100%}
main{max-width:46rem;margin:0 auto;padding:1rem 1rem 4rem}
h1{font-size:1.6rem;margin:.5rem 0 .25rem;line-height:1.2}
h2{font:700 .8rem/1.2 system-ui,sans-serif;text-transform:uppercase;letter-spacing:.08em;color:var(--accent);margin:2rem 0 .5rem;padding-bottom:.35rem;border-bottom:2px solid var(--accent);display:flex;justify-content:space-between;gap:.5rem}
h2 small{color:var(--muted);font-weight:400;letter-spacing:0}
a{color:inherit}
.sub,.meta,nav,.bar,.toc,.tags{font-family:system-ui,-apple-system,sans-serif}
.sub{color:var(--muted);margin:0 0 1rem;font-size:.95rem}
nav{display:flex;justify-content:space-between;gap:1rem;font-size:.9rem;margin-bottom:.5rem}
nav a{text-decoration:none;color:var(--accent)}
.bar{position:sticky;top:0;z-index:2;background:var(--bg);border-bottom:1px solid var(--line);padding:.6rem 0;display:flex;flex-wrap:wrap;align-items:center;gap:.5rem 1rem;font-size:.9rem}
.bar progress{flex:1 1 8rem;height:.5rem;accent-color:var(--accent)}
.bar label{white-space:nowrap}
.toc{display:flex;flex-wrap:wrap;gap:.4rem;margin:.75rem 0 0;padding:0;list-style:none;font-size:.85rem}
.toc a{display:inline-block;padding:.2rem .6rem;border:1px solid var(--line);border-radius:999px;text-decoration:none;background:var(--card)}
article{display:flex;gap:.75rem;padding:.9rem 0;border-bottom:1px solid var(--line)}
article input{flex:0 0 auto;width:1.35rem;height:1.35rem;margin:.2rem 0 0;accent-color:var(--accent)}
article .body{min-width:0;flex:1}
article h3{font-size:1.1rem;line-height:1.3;margin:0 0 .2rem}
article h3 a{text-decoration:none}
article h3 a:hover{text-decoration:underline}
.meta{font-size:.82rem;color:var(--muted);margin-bottom:.35rem}
.summary{margin:0;font-size:.97rem}
.tags{font-size:.72rem;color:var(--muted);margin-top:.3rem}
article.done h3,article.done .summary{color:var(--done)}
body.hide-done article.done{display:none}
table{width:100%;border-collapse:collapse;font-family:system-ui,sans-serif;font-size:.95rem}
td,th{text-align:left;padding:.55rem .25rem;border-bottom:1px solid var(--line)}
td.n{text-align:right;color:var(--muted)}
footer{margin-top:2rem;font:.8rem system-ui,sans-serif;color:var(--muted)}
"""

JS = """
(function(){
  var KEY='atlantic-reviewed:';
  var boxes=[].slice.call(document.querySelectorAll('article input[type=checkbox]'));
  var bar=document.getElementById('progress'), txt=document.getElementById('count');
  function sync(){
    var done=0;
    boxes.forEach(function(b){b.closest('article').classList.toggle('done',b.checked);if(b.checked)done++;});
    bar.max=boxes.length;bar.value=done;txt.textContent=done+' / '+boxes.length+' reviewed';
    document.querySelectorAll('section[data-section]').forEach(function(s){
      var bs=s.querySelectorAll('input[type=checkbox]'),d=0;bs.forEach(function(b){if(b.checked)d++;});
      s.querySelector('h2 small').textContent=d+'/'+bs.length;
    });
  }
  boxes.forEach(function(b){
    try{b.checked=localStorage.getItem(KEY+b.value)==='1';}catch(e){}
    b.addEventListener('change',function(){
      try{if(b.checked)localStorage.setItem(KEY+b.value,'1');else localStorage.removeItem(KEY+b.value);}catch(e){}
      sync();
    });
  });
  var hide=document.getElementById('hide');
  try{hide.checked=localStorage.getItem('atlantic-hide-done')==='1';}catch(e){}
  function applyHide(){document.body.classList.toggle('hide-done',hide.checked);
    try{localStorage.setItem('atlantic-hide-done',hide.checked?'1':'0');}catch(e){}}
  hide.addEventListener('change',applyHide);applyHide();
  window.addEventListener('storage',function(){boxes.forEach(function(b){try{b.checked=localStorage.getItem(KEY+b.value)==='1';}catch(e){}});sync();});
  sync();
})();
"""


def _page(title: str, body: str, script: str = "") -> str:
    return (
        "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        "<meta name=\"robots\" content=\"noindex\">"
        f"<title>{escape(title)}</title><style>{CSS}</style></head>\n"
        f"<body><main>\n{body}\n</main>"
        + (f"<script>{script}</script>" if script else "")
        + "</body></html>\n"
    )


def render_week(week: str, articles: list[dict], prev_week: str | None, next_week: str | None) -> str:
    groups: dict[str, list[dict]] = {}
    for a in articles:
        groups.setdefault(primary_section(a), []).append(a)
    for arts in groups.values():
        arts.sort(key=lambda a: (a["published"], a["url"]), reverse=True)  # newest first
    order = sorted(groups, key=lambda s: section_name(s).lower())

    nav = ['<nav><a href="index.html">All weeks</a><span>']
    if prev_week:
        nav.append(f'<a href="{prev_week}.html">← {prev_week}</a> ')
    if next_week:
        nav.append(f'<a href="{next_week}.html">{next_week} →</a>')
    nav.append("</span></nav>")

    parts = ["".join(nav),
             f"<h1>The Atlantic, {escape(week)}</h1>",
             f'<p class="sub">{escape(_fmt_range(week))} · {len(articles)} articles · '
             f'<a href="{week}.csv">CSV</a></p>',
             '<div class="bar"><progress id="progress" value="0" max="1"></progress>'
             '<span id="count"></span><label><input type="checkbox" id="hide"> Hide reviewed</label></div>',
             '<ul class="toc">' + "".join(
                 f'<li><a href="#s-{escape(s)}">{escape(section_name(s))} ({len(groups[s])})</a></li>' for s in order
             ) + "</ul>"]
    for s in order:
        parts.append(f'<section data-section="{escape(s)}" id="s-{escape(s)}">'
                     f"<h2><span>{escape(section_name(s))}</span><small></small></h2>")
        for a in groups[s]:
            sm_only = _sitemap_only(a)
            meta = " · ".join(x for x in (escape(a.get("author") or ""),
                                          escape(_fmt_dt(a["published"], date_only=sm_only))) if x)
            if sm_only:
                meta += " · <em>sitemap only (not in any feed)</em>"
            others = [section_name(t) for t in a.get("sections", []) if t != s]
            tags = f'<div class="tags">Also in: {escape(", ".join(others))}</div>' if others else ""
            summary = f'<p class="summary">{escape(a["summary"])}</p>' if a.get("summary") else ""
            title = escape(a.get("title") or _slug_title(a["url"]))
            url = escape(a["url"])
            parts.append(
                f'<article><input type="checkbox" value="{url}" aria-label="Reviewed: {title}">'
                f'<div class="body"><h3><a href="{url}" target="_blank" rel="noopener">{title}</a></h3>'
                f'<div class="meta">{meta}</div>{summary}{tags}</div></article>'
            )
        parts.append("</section>")
    parts.append('<footer>Metadata from The Atlantic’s public RSS feeds and sitemaps. '
                 'Reviewed marks are stored in this browser only.</footer>')
    return _page(f"The Atlantic {week}", "\n".join(parts), JS)


CSV_FIELDS = ["week", "published", "section", "sections", "title", "author", "url", "summary", "sources", "first_seen"]


def render_csv(week: str, articles: list[dict]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CSV_FIELDS, lineterminator="\n")
    w.writeheader()
    rows = list(articles)
    # Same order as the page: section A–Z, newest first inside a section.
    rows.sort(key=lambda a: a["published"], reverse=True)
    rows.sort(key=lambda a: section_name(primary_section(a)).lower())
    for a in rows:
        w.writerow({
            "week": week, "published": a["published"], "section": primary_section(a),
            "sections": ";".join(a.get("sections", [])), "title": a.get("title", ""),
            "author": a.get("author", ""), "url": a["url"], "summary": a.get("summary", ""),
            "sources": ";".join(a.get("sources", [])), "first_seen": a.get("first_seen", ""),
        })
    return buf.getvalue()


def render_index(weeks: dict[str, list[dict]]) -> str:
    rows = []
    for week, arts in weeks.items():
        rows.append(f'<tr><td><a href="{week}.html">{week}</a></td>'
                    f"<td>{escape(_fmt_range(week))}</td>"
                    f'<td class="n">{len(arts)}</td><td><a href="{week}.csv">CSV</a></td></tr>')
    latest = max((x.get("first_seen", "") for arts in weeks.values() for x in arts), default="")
    updated = f"Newest article archived {escape(_fmt_dt(latest))}." if latest else "No articles yet."
    body = ("<h1>The Atlantic, week by week</h1>"
            f'<p class="sub">{updated}</p>'
            "<table><thead><tr><th>Week</th><th>Dates</th><th class=\"n\">Articles</th><th></th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table>")
    return _page("The Atlantic, week by week", body)


def build_site(weeks: dict[str, list[dict]], site_dir: Path) -> int:
    """Write every page; only touches files whose content changed. Returns files written."""
    site_dir.mkdir(parents=True, exist_ok=True)
    keys = list(weeks)  # newest first
    files = {"index.html": render_index(weeks), ".nojekyll": ""}
    for i, week in enumerate(keys):
        older = keys[i + 1] if i + 1 < len(keys) else None
        newer = keys[i - 1] if i > 0 else None
        files[f"{week}.html"] = render_week(week, weeks[week], older, newer)
        files[f"{week}.csv"] = render_csv(week, weeks[week])
    written = 0
    for name, text in files.items():
        path = site_dir / name
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            tmp = path.with_name(name + ".tmp")
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, path)
            written += 1
    for path in site_dir.glob("*-W*.*"):  # week removed from data
        if path.name not in files:
            path.unlink()
            written += 1
    return written
