"""Self-contained dark mobile-first HTML renderer for quotes checked path cards."""

from __future__ import annotations

import html
from typing import Any, Mapping, Sequence


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val), quote=True)


def _display_name(uid: str, by_uid: Mapping[str, Mapping[str, Any]]) -> tuple[str, str]:
    ent = by_uid.get(uid)
    if ent:
        name = str(ent.get("name") or uid)
        kind = str(ent.get("kind") or "")
        return name, kind
    if "/" in uid:
        kind, name = uid.split("/", 1)
        return name, kind
    return uid, ""


_CSS = """
:root {
  --bg: #0d1117;
  --surface: #161b22;
  --surface-2: #1f2630;
  --border: #303947;
  --text: #e6edf3;
  --muted: #9aa6b2;
  --safe: #2ea043;
  --odd: #d29922;
  --wild: #c678dd;
  --test-bg: #0f2924;
  --test-border: #2dd4bf;
  --test-accent: #5eead4;
  --doubt-bg: #2a1819;
  --doubt-border: #f87171;
  --quote-bg: #11161d;
  --link-accent: #60a5fa;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  padding: 0;
  background: var(--bg);
  color: var(--text);
  font-family: system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  font-size: 15px;
  line-height: 1.5;
  -webkit-font-smoothing: antialiased;
}
.wrap {
  max-width: 680px;
  margin: 0 auto;
  padding: 14px 12px 48px;
}
header.hero {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 14px 16px;
  margin-bottom: 16px;
}
header.hero h1 {
  margin: 0 0 6px;
  font-size: 1.2rem;
  line-height: 1.3;
}
.meta-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}
.pill {
  display: inline-block;
  font-size: 0.74rem;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text);
  letter-spacing: 0.02em;
}
.pill-untested {
  background: #2b2310;
  border-color: #b58900;
  color: #f6d365;
  text-transform: uppercase;
}
.pill-risk-safe { background: #122b1a; border-color: var(--safe); color: #7ee787; text-transform: uppercase; }
.pill-risk-odd { background: #2c220c; border-color: var(--odd); color: #f2cc60; text-transform: uppercase; }
.pill-risk-wild { background: #281633; border-color: var(--wild); color: #e2b8f5; text-transform: uppercase; }
.pill-wearer-player { background: #132338; border-color: #3b82f6; color: #93c5fd; }
.pill-wearer-ally { background: #261838; border-color: #a855f7; color: #d8b4fe; }
.pill-actor-enemy { background: #31171a; border-color: #ef4444; color: #fca5a5; }

article.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 16px 14px;
  margin-bottom: 18px;
}
.card-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.card-title {
  margin: 0;
  font-size: 1.12rem;
  font-weight: 700;
  flex: 1 1 100%;
}
.card-summary {
  margin: 0 0 14px;
  color: #cfd8e3;
  font-size: 0.96rem;
}
.section-label {
  font-size: 0.74rem;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--muted);
  font-weight: 700;
  margin: 14px 0 8px;
}
.pieces-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.piece-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 5px 8px;
  font-size: 0.84rem;
}
.piece-kind {
  color: var(--muted);
  font-size: 0.75rem;
}
.chain {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.chain-step {
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 10px;
}
.chain-node {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.chain-node-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  font-weight: 600;
  font-size: 0.9rem;
}
.quote {
  margin: 2px 0 0;
  padding: 6px 9px;
  background: var(--quote-bg);
  border-left: 3px solid var(--border);
  border-radius: 4px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.8rem;
  color: #c9d5e2;
  overflow-wrap: anywhere;
}
.chain-link {
  margin: 8px 0;
  padding: 7px 10px;
  border-left: 3px solid var(--link-accent);
  background: #131c29;
  border-radius: 0 6px 6px 0;
  font-size: 0.86rem;
}
.chain-link-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  margin-bottom: 3px;
}
.edge-type {
  font-weight: 700;
  color: var(--link-accent);
  text-transform: uppercase;
  font-size: 0.74rem;
}
ul.assumptions {
  margin: 0;
  padding-left: 18px;
  color: #cfd8e3;
  font-size: 0.9rem;
}
ul.assumptions li { margin-bottom: 4px; }
.doubt-box {
  margin-top: 12px;
  padding: 10px 12px;
  background: var(--doubt-bg);
  border: 1px solid var(--doubt-border);
  border-radius: 10px;
  font-size: 0.9rem;
}
.doubt-box strong {
  display: block;
  color: #fca5a5;
  font-size: 0.78rem;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  margin-bottom: 3px;
}
.test-box {
  margin-top: 12px;
  padding: 12px 14px;
  background: var(--test-bg);
  border: 2px solid var(--test-border);
  border-radius: 10px;
  font-size: 0.94rem;
}
.test-box strong {
  display: block;
  color: var(--test-accent);
  font-size: 0.8rem;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  margin-bottom: 4px;
}
details.rejected {
  margin-top: 22px;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 10px 14px;
}
details.rejected > summary {
  cursor: pointer;
  font-weight: 700;
  color: var(--muted);
  list-style-position: inside;
}
.rejected-item {
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px solid var(--border);
}
.error-list {
  margin: 6px 0 0;
  padding-left: 18px;
  color: #fca5a5;
  font-size: 0.85rem;
}
.empty-note {
  background: var(--surface);
  border: 1px dashed var(--border);
  border-radius: 12px;
  padding: 18px;
  text-align: center;
  color: var(--muted);
}
"""


def _render_card(
    card: Mapping[str, Any],
    by_uid: Mapping[str, Mapping[str, Any]],
) -> str:
    title = _esc(card.get("title", "Untitled Idea"))
    risk_raw = str(card.get("risk", "odd")).lower()
    risk_cls = risk_raw if risk_raw in ("safe", "odd", "wild") else "odd"
    summary = _esc(card.get("summary", ""))

    wearer_by_uid: dict[str, str] = {}
    piece_chips: list[str] = []
    for p in card.get("pieces") or ():
        if not isinstance(p, Mapping):
            continue
        uid = str(p.get("uid", ""))
        used_by = str(p.get("used_by", "player"))
        wearer_by_uid[uid] = used_by
        name, kind = _display_name(uid, by_uid)
        w_cls = "pill-wearer-ally" if used_by == "ally" else "pill-wearer-player"
        piece_chips.append(
            f'<div class="piece-chip">'
            f'<span>{_esc(name)}</span>'
            f'<span class="piece-kind">{_esc(kind)}</span>'
            f'<span class="pill {w_cls}">{_esc(used_by)}</span>'
            f'</div>'
        )

    chain_steps: list[str] = []
    for edge in card.get("chain") or ():
        if not isinstance(edge, Mapping):
            continue
        fr = str(edge.get("from", ""))
        to = str(edge.get("to", ""))
        fr_name, _ = _display_name(fr, by_uid)
        to_name, _ = _display_name(to, by_uid)
        fr_who = wearer_by_uid.get(fr, "player")
        to_who = wearer_by_uid.get(to, "player")
        etype = str(edge.get("type", ""))
        actor = str(edge.get("actor", "player"))
        a_cls = (
            "pill-wearer-ally" if actor == "ally"
            else ("pill-actor-enemy" if actor == "enemy" else "pill-wearer-player")
        )
        fr_w_cls = "pill-wearer-ally" if fr_who == "ally" else "pill-wearer-player"
        to_w_cls = "pill-wearer-ally" if to_who == "ally" else "pill-wearer-player"

        chain_steps.append(
            f'<div class="chain-step">'
            f'  <div class="chain-node">'
            f'    <div class="chain-node-head"><span>{_esc(fr_name)}</span>'
            f'      <span class="pill {fr_w_cls}">used by: {_esc(fr_who)}</span></div>'
            f'    <blockquote class="quote">{_esc(edge.get("from_quote", ""))}</blockquote>'
            f'  </div>'
            f'  <div class="chain-link">'
            f'    <div class="chain-link-meta">'
            f'      <span class="edge-type">&#8595; {_esc(etype)}</span>'
            f'      <span class="pill {a_cls}">actor: {_esc(actor)}</span>'
            f'    </div>'
            f'    <div>{_esc(edge.get("why", ""))}</div>'
            f'  </div>'
            f'  <div class="chain-node">'
            f'    <div class="chain-node-head"><span>{_esc(to_name)}</span>'
            f'      <span class="pill {to_w_cls}">used by: {_esc(to_who)}</span></div>'
            f'    <blockquote class="quote">{_esc(edge.get("to_quote", ""))}</blockquote>'
            f'  </div>'
            f'</div>'
        )

    assumptions_html = "".join(
        f"<li>{_esc(a)}</li>"
        for a in (card.get("assumptions") or ())
        if isinstance(a, str)
    )
    doubt = _esc(card.get("biggest_doubt", ""))
    cheapest = _esc(card.get("cheapest_test", ""))

    return (
        f'<article class="card">'
        f'  <div class="card-head">'
        f'    <h2 class="card-title">{title}</h2>'
        f'    <span class="pill pill-risk-{risk_cls}">{_esc(risk_raw)}</span>'
        f'    <span class="pill pill-untested">Untested idea</span>'
        f'  </div>'
        f'  <p class="card-summary">{summary}</p>'
        f'  <div class="section-label">Pieces &amp; Wearers</div>'
        f'  <div class="pieces-grid">{"".join(piece_chips)}</div>'
        f'  <div class="section-label">Evidence Chain</div>'
        f'  <div class="chain">{"".join(chain_steps)}</div>'
        f'  <div class="section-label">Assumptions</div>'
        f'  <ul class="assumptions">{assumptions_html}</ul>'
        f'  <div class="doubt-box"><strong>Biggest Doubt</strong><div>{doubt}</div></div>'
        f'  <div class="test-box"><strong>Cheapest Test (Run First)</strong><div>{cheapest}</div></div>'
        f'</article>'
    )


def _render_rejected(rejected: Sequence[Mapping[str, Any]]) -> str:
    if not rejected:
        return ""
    items: list[str] = []
    for idx, res in enumerate(rejected, start=1):
        card = res.get("card")
        title = card.get("title") if isinstance(card, Mapping) else None
        summary = card.get("summary") if isinstance(card, Mapping) else None
        errs = res.get("errors") or ()
        err_li = "".join(f"<li>{_esc(e)}</li>" for e in errs)
        items.append(
            f'<div class="rejected-item">'
            f'  <div class="card-head">'
            f'    <strong>{_esc(title or f"Rejected card #{idx}")}</strong>'
            f'    <span class="pill pill-untested">Untested idea</span>'
            f'  </div>'
            + (f'  <p class="card-summary">{_esc(summary)}</p>' if summary else "")
            + f'  <ul class="error-list">{err_li}</ul>'
            f'</div>'
        )
    return (
        f'<details class="rejected">'
        f'  <summary>Rejected cards ({len(rejected)})</summary>'
        f'  {"".join(items)}'
        f'</details>'
    )


def render(pack: Mapping[str, Any], results: Sequence[Mapping[str, Any]]) -> str:
    """Render checked build cards into a self-contained mobile-first dark HTML document."""
    by_uid: dict[str, Mapping[str, Any]] = {
        str(e["uid"]): e
        for e in (pack.get("entities") or ())
        if isinstance(e, Mapping) and e.get("uid")
    }
    seed_uid = str(pack.get("seed", ""))
    seed_name, _ = _display_name(seed_uid, by_uid)
    asc = str(pack.get("ascendancy", ""))

    accepted = [r for r in results if isinstance(r, Mapping) and r.get("ok") and isinstance(r.get("card"), Mapping)]
    rejected = [r for r in results if not (isinstance(r, Mapping) and r.get("ok") and isinstance(r.get("card"), Mapping))]

    if accepted:
        cards_html = "".join(_render_card(r["card"], by_uid) for r in accepted)
    else:
        cards_html = '<div class="empty-note">No quotes checked build cards to show.</div>'

    rejected_html = _render_rejected(rejected)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>poe2-scout: {_esc(seed_name)} ({_esc(asc)})</title>
<style>{_CSS}</style>
</head>
<body>
<main class="wrap">
  <header class="hero">
    <h1>{_esc(seed_name)} &middot; {_esc(asc)}</h1>
    <div class="meta-row">
      <span class="pill">{len(accepted)} quotes checked</span>
      <span class="pill">{len(rejected)} rejected</span>
      <span class="pill">{len(by_uid)} pack entities</span>
      <span class="pill pill-untested">Untested ideas</span>
    </div>
  </header>
  {cards_html}
  {rejected_html}
</main>
</body>
</html>
"""
