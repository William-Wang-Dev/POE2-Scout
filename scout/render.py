"""Self-contained dark mobile-first HTML renderer for checked path cards."""

from __future__ import annotations

import html
import json
from collections import defaultdict, deque
from typing import Any, Mapping, Sequence

from scout.check import load_entity_catalog
from scout.evidence import verified


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val), quote=True)


def _safe_json_for_script(obj: Any) -> str:
    """Serialize JSON safe for embedding inside a <script> tag."""
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    return (
        raw.replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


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


def _entity_group(kind: str) -> str:
    k = (kind or "").strip().lower()
    if k.startswith("unique:") or k == "unique":
        return "unique"
    if k.startswith("skill:") or k == "skill":
        return "skill"
    if k.startswith("support:") or k == "support":
        return "support"
    if k == "notable":
        return "notable"
    if k == "keystone":
        return "keystone"
    if k.startswith("asc:") or k == "ascendancy":
        return "ascendancy"
    return "other"


def _short_kind(kind: str) -> str:
    if not kind:
        return ""
    if kind.startswith("unique:"):
        return f"unique {kind.split(':', 1)[1]}"
    if kind.startswith("skill:"):
        return "skill"
    if kind.startswith("support:"):
        return "support"
    if kind.startswith("asc:"):
        return kind.split(":", 1)[1]
    return kind


def _wrap_svg_label(text: str, max_chars: int = 24, max_lines: int = 2) -> list[str]:
    """Wrap a piece name into at most `max_lines` lines, shortening with ellipsis if needed."""
    cleaned = " ".join((text or "").split())
    if not cleaned:
        return [""]
    words = cleaned.split(" ")
    lines: list[str] = []
    cur = ""
    i = 0
    while i < len(words):
        word = words[i]
        if not cur:
            if len(word) <= max_chars:
                cur = word
                i += 1
            else:
                if len(lines) + 1 >= max_lines:
                    cur = word[: max(1, max_chars - 1)] + "\u2026"
                    i += 1
                    break
                lines.append(word[:max_chars])
                words[i] = word[max_chars:]
        elif len(cur) + 1 + len(word) <= max_chars:
            cur = cur + " " + word
            i += 1
        else:
            lines.append(cur)
            cur = ""
            if len(lines) >= max_lines:
                break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    # If unconsumed words remain, add ellipsis to final line.
    if i < len(words) and lines:
        last = lines[-1]
        if not last.endswith("\u2026"):
            if len(last) >= max_chars:
                last = last[: max(1, max_chars - 1)].rstrip()
            lines[-1] = last + "\u2026"
    return lines or [cleaned[: max(1, max_chars - 1)] + "\u2026"]


def _order_map_nodes(
    node_uids: Sequence[str],
    edges: Sequence[tuple[str, str, str]],
) -> list[str]:
    """Order nodes top-to-bottom following directed links while preserving piece order on ties."""
    if len(node_uids) <= 1:
        return list(node_uids)

    index_of = {u: idx for idx, u in enumerate(node_uids)}
    outgoing: dict[str, list[str]] = defaultdict(list)
    indeg: dict[str, int] = {u: 0 for u in node_uids}

    for fr, to, _etype in edges:
        if fr == to or fr not in index_of or to not in index_of:
            continue
        if to not in outgoing[fr]:
            outgoing[fr].append(to)
            indeg[to] += 1

    ordered: list[str] = []
    seen: set[str] = set()
    q: deque[str] = deque(u for u in node_uids if indeg[u] == 0)
    if not q:
        q.append(node_uids[0])

    while len(ordered) < len(node_uids):
        while q:
            u = q.popleft()
            if u in seen:
                continue
            seen.add(u)
            ordered.append(u)
            nexts = sorted(outgoing.get(u, ()), key=lambda x: index_of[x])
            for nxt in nexts:
                indeg[nxt] -= 1
                if indeg[nxt] <= 0 and nxt not in seen:
                    q.append(nxt)
        if len(ordered) < len(node_uids):
            # Break cycle or start next disconnected component by original order.
            for u in node_uids:
                if u not in seen:
                    q.append(u)
                    break

    return ordered


_GROUP_COLORS: dict[str, str] = {
    "unique": "#d97736",
    "skill": "#2dd4bf",
    "support": "#60a5fa",
    "notable": "#eab308",
    "keystone": "#eab308",
    "ascendancy": "#eab308",
    "other": "#94a3b8",
}


def _render_link_map(
    card: Mapping[str, Any],
    by_uid: Mapping[str, Mapping[str, Any]],
    wearer_by_uid: Mapping[str, str],
    card_idx: int,
) -> str:
    """Build a compact vertical inline SVG link map readable at 390 px."""
    raw_nodes: list[str] = []
    seen_nodes: set[str] = set()
    for p in card.get("pieces") or ():
        if isinstance(p, Mapping):
            u = str(p.get("uid", ""))
            if u and u not in seen_nodes:
                seen_nodes.add(u)
                raw_nodes.append(u)

    raw_edges: list[tuple[str, str, str]] = []
    for edge in card.get("chain") or ():
        if not isinstance(edge, Mapping):
            continue
        fr = str(edge.get("from", ""))
        to = str(edge.get("to", ""))
        etype = str(edge.get("type", "") or "link")
        if fr and fr not in seen_nodes:
            seen_nodes.add(fr)
            raw_nodes.append(fr)
        if to and to not in seen_nodes:
            seen_nodes.add(to)
            raw_nodes.append(to)
        if fr and to:
            raw_edges.append((fr, to, etype))

    if not raw_nodes:
        return ""

    nodes = _order_map_nodes(raw_nodes, raw_edges)
    row_of = {u: idx for idx, u in enumerate(nodes)}

    spine_edges: list[tuple[int, int, str]] = []
    lane_edges: list[tuple[int, int, str]] = []
    used_spine_pairs: set[tuple[int, int]] = set()
    for fr, to, etype in raw_edges:
        r1, r2 = row_of[fr], row_of[to]
        if r2 == r1 + 1 and (r1, r2) not in used_spine_pairs:
            used_spine_pairs.add((r1, r2))
            spine_edges.append((r1, r2, etype))
        else:
            lane_edges.append((r1, r2, etype))

    # Greedy interval packing for side-routed edges.
    lane_intervals: list[list[tuple[int, int]]] = []
    edge_lanes: list[int] = []
    for r1, r2, _etype in lane_edges:
        lo, hi = (r1, r2) if r1 <= r2 else (r2, r1)
        assigned = -1
        for l_idx, intervals in enumerate(lane_intervals):
            if all(hi < a or lo > b for a, b in intervals):
                intervals.append((lo, hi))
                assigned = l_idx
                break
        if assigned == -1:
            assigned = len(lane_intervals)
            lane_intervals.append([(lo, hi)])
        edge_lanes.append(assigned)

    num_lanes = len(lane_intervals)
    lane_step = 74
    if num_lanes == 0:
        node_w = 248
        node_x = 46
        svg_w = 340
    else:
        node_w = 212
        node_x = 12
        svg_w = max(340, node_x + node_w + 40 + num_lanes * lane_step + 6)

    max_chars = 24 if node_w >= 240 else 20
    pad_y = 12
    row_gap = 46

    node_meta: list[dict[str, Any]] = []
    y = pad_y
    for u in nodes:
        name, kind = _display_name(u, by_uid)
        group = _entity_group(kind)
        wearer = "ally" if wearer_by_uid.get(u) == "ally" else "player"
        lines = _wrap_svg_label(name, max_chars=max_chars, max_lines=2)
        nh = 48 if len(lines) == 1 else 64
        node_meta.append(
            {
                "uid": u,
                "name": name,
                "kind": kind,
                "short_kind": _short_kind(kind),
                "group": group,
                "wearer": wearer,
                "lines": lines,
                "y": y,
                "h": nh,
            }
        )
        y += nh + row_gap

    svg_h = y - row_gap + pad_y
    cx = node_x + node_w // 2
    marker_id = f"arr-{card_idx}"

    parts: list[str] = [
        f'<svg class="link-map" viewBox="0 0 {svg_w} {svg_h}" '
        f'role="img" aria-label="Link map for {_esc(card.get("title", "build path"))}">',
        "<defs>"
        f'<marker id="{marker_id}" viewBox="0 0 10 10" refX="8" refY="5" '
        f'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        '<path d="M 1 1.5 L 8.5 5 L 1 8.5 z" fill="#8ab4f8"/>'
        "</marker>"
        "</defs>",
    ]

    # Draw straight downward spine edges first (under nodes).
    for r1, r2, etype in spine_edges:
        n1 = node_meta[r1]
        n2 = node_meta[r2]
        y1 = n1["y"] + n1["h"]
        y2 = n2["y"]
        mid_y = (y1 + y2) / 2
        pill_w = max(58, len(etype) * 7 + 16)
        pill_x = cx - pill_w / 2
        parts.append(
            f'<g class="map-edge">'
            f'<line x1="{cx}" y1="{y1}" x2="{cx}" y2="{y2 - 3}" '
            f'stroke="#7ca8e8" stroke-width="2" marker-end="url(#{marker_id})"/>'
            f'<rect x="{pill_x:.1f}" y="{mid_y - 10:.1f}" width="{pill_w}" height="20" '
            f'rx="10" fill="#131e2e" stroke="#4a6c99" stroke-width="1"/>'
            f'<text x="{cx}" y="{mid_y + 4:.1f}" text-anchor="middle" '
            f'fill="#e2ecff" font-size="11" font-weight="600">{_esc(etype)}</text>'
            f"</g>"
        )

    # Draw side-routed skip/back/parallel edges.
    right_x = node_x + node_w
    port_offsets: dict[int, int] = defaultdict(int)
    for (r1, r2, etype), lane in zip(lane_edges, edge_lanes):
        n1 = node_meta[r1]
        n2 = node_meta[r2]
        lane_x = right_x + 40 + lane * lane_step

        if r1 == r2:
            y_top = n1["y"] + 12
            y_bot = n1["y"] + n1["h"] - 12
            mid_y = (y_top + y_bot) / 2
            d = (
                f"M {right_x} {y_top} H {lane_x - 8} Q {lane_x} {y_top} {lane_x} {y_top + 8} "
                f"V {y_bot - 8} Q {lane_x} {y_bot} {lane_x - 8} {y_bot} H {right_x + 4}"
            )
        else:
            p1 = port_offsets[r1]
            port_offsets[r1] += 1
            p2 = port_offsets[r2]
            port_offsets[r2] += 1
            y1 = n1["y"] + min(n1["h"] - 10, max(10, n1["h"] // 2 + (p1 % 3 - 1) * 8))
            y2 = n2["y"] + min(n2["h"] - 10, max(10, n2["h"] // 2 + (p2 % 3 - 1) * 8))
            mid_y = (y1 + y2) / 2
            rad = 10 if abs(y2 - y1) >= 24 else 4
            s_dir = 1 if y2 > y1 else -1
            d = (
                f"M {right_x} {y1} H {lane_x - rad} "
                f"Q {lane_x} {y1} {lane_x} {y1 + s_dir * rad} "
                f"V {y2 - s_dir * rad} "
                f"Q {lane_x} {y2} {lane_x - rad} {y2} "
                f"H {right_x + 4}"
            )

        pill_w = max(52, len(etype) * 6.5 + 14)
        pill_x = lane_x - pill_w / 2
        if pill_x + pill_w > svg_w - 4:
            pill_x = svg_w - pill_w - 4
        text_x = pill_x + pill_w / 2
        parts.append(
            f'<g class="map-edge">'
            f'<path d="{d}" fill="none" stroke="#7ca8e8" stroke-width="1.8" '
            f'marker-end="url(#{marker_id})"/>'
            f'<rect x="{pill_x:.1f}" y="{mid_y - 10:.1f}" width="{pill_w:.1f}" height="20" '
            f'rx="10" fill="#131e2e" stroke="#4a6c99" stroke-width="1"/>'
            f'<text x="{text_x:.1f}" y="{mid_y + 4:.1f}" text-anchor="middle" '
            f'fill="#e2ecff" font-size="10.5" font-weight="600">{_esc(etype)}</text>'
            f"</g>"
        )

    # Draw piece nodes on top.
    for m in node_meta:
        ny = m["y"]
        nh = m["h"]
        wearer = m["wearer"]
        group = m["group"]
        is_ally = wearer == "ally"
        bg = "#25163b" if is_ally else "#11243d"
        stroke = "#a855f7" if is_ally else "#3b82f6"
        title_fill = "#f5edff" if is_ally else "#eef5ff"
        sub_fill = "#dfbeff" if is_ally else "#a9cffd"
        accent = _GROUP_COLORS.get(group, "#94a3b8")
        sub_label = f"{wearer} \u00b7 {m['short_kind']}" if m["short_kind"] else wearer
        aria = f"{m['name']} ({sub_label})"

        if len(m["lines"]) == 1:
            name_svg = (
                f'<text x="{node_x + 15}" y="{ny + 21}" fill="{title_fill}" '
                f'font-size="13" font-weight="700">{_esc(m["lines"][0])}</text>'
            )
            sub_y = ny + 38
        else:
            name_svg = (
                f'<text x="{node_x + 15}" y="{ny + 20}" fill="{title_fill}" '
                f'font-size="12.5" font-weight="700">'
                f'<tspan x="{node_x + 15}" dy="0">{_esc(m["lines"][0])}</tspan>'
                f'<tspan x="{node_x + 15}" dy="15">{_esc(m["lines"][1])}</tspan>'
                f"</text>"
            )
            sub_y = ny + 54

        parts.append(
            f'<g class="map-node map-node-{wearer}" tabindex="0" role="button" '
            f'data-uid="{_esc(m["uid"])}" aria-label="{_esc(aria)}">'
            f"<title>{_esc(aria)}</title>"
            f'<rect class="map-node-bg" x="{node_x}" y="{ny}" width="{node_w}" height="{nh}" '
            f'rx="10" fill="{bg}" stroke="{stroke}" stroke-width="1.5"/>'
            f'<rect x="{node_x + 1}" y="{ny + 6}" width="4" height="{nh - 12}" rx="2" fill="{accent}"/>'
            f"{name_svg}"
            f'<text x="{node_x + 15}" y="{sub_y}" fill="{sub_fill}" '
            f'font-size="10.5" font-weight="600">{_esc(sub_label)}</text>'
            f"</g>"
        )

    parts.append("</svg>")
    return "".join(parts)


def _render_piece_button(
    uid: str,
    by_uid: Mapping[str, Mapping[str, Any]],
    wearer: str,
    *,
    inline: bool = False,
    on_uid: str | None = None,
) -> str:
    name, kind = _display_name(uid, by_uid)
    group = _entity_group(kind)
    w = "ally" if wearer == "ally" else "player"
    cls = f"piece-btn piece-wearer-{w}" + (" piece-inline" if inline else "")
    on_html = ""
    if on_uid and not inline:
        on_name, _ = _display_name(on_uid, by_uid)
        on_html = f'<span class="piece-btn-on">on {_esc(on_name)}</span>'
    who_html = "" if inline else f'<span class="piece-btn-who">{_esc(w)}</span>'
    return (
        f'<button type="button" class="{cls}" data-uid="{_esc(uid)}" data-group="{_esc(group)}">'
        f'<span class="piece-dot" aria-hidden="true"></span>'
        f'<span class="piece-btn-name">{_esc(name)}</span>'
        f"{on_html}"
        f"{who_html}"
        f"</button>"
    )


def _collect_card_quotes(card: Mapping[str, Any]) -> dict[str, list[str]]:
    quotes: dict[str, list[str]] = {}
    for edge in card.get("chain") or ():
        if not isinstance(edge, Mapping):
            continue
        for uid_key, q_key in (("from", "from_quote"), ("to", "to_quote")):
            uid = edge.get(uid_key)
            q = edge.get(q_key)
            if isinstance(uid, str) and uid and isinstance(q, str) and q.strip():
                lst = quotes.setdefault(uid, [])
                if q not in lst:
                    lst.append(q)
    return quotes


_CSS = """
:root {
  --bg: #0d1117;
  --surface: #161b22;
  --surface-2: #1f2630;
  --border: #303947;
  --text: #e6edf3;
  --muted: #a8b5c2;
  --safe: #2ea043;
  --odd: #d29922;
  --wild: #c678dd;
  --test-bg: #0d2924;
  --test-border: #2dd4bf;
  --test-accent: #5eead4;
  --doubt-bg: #2c1618;
  --doubt-border: #f87171;
  --quote-bg: #11161d;
  --link-accent: #93c5fd;
  --player-bg: #12233b;
  --player-border: #3b82f6;
  --player-text: #bfdbfe;
  --ally-bg: #26163a;
  --ally-border: #a855f7;
  --ally-text: #e9d5ff;
  --grp-unique: #d97736;
  --grp-skill: #2dd4bf;
  --grp-support: #60a5fa;
  --grp-gold: #eab308;
  --grp-other: #94a3b8;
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
  padding: 14px 12px 64px;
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
  background: #2b220d;
  border-color: #b58900;
  color: #fde68a;
  text-transform: uppercase;
}
.pill-risk-safe { background: #102a18; border-color: var(--safe); color: #86efac; text-transform: uppercase; }
.pill-risk-odd { background: #2b210b; border-color: var(--odd); color: #fde047; text-transform: uppercase; }
.pill-risk-wild { background: #271535; border-color: var(--wild); color: #e9d5ff; text-transform: uppercase; }
.pill-wearer-player { background: var(--player-bg); border-color: var(--player-border); color: var(--player-text); }
.pill-wearer-ally { background: var(--ally-bg); border-color: var(--ally-border); color: var(--ally-text); }
.pill-actor-enemy { background: #341519; border-color: #ef4444; color: #fecaca; }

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
  margin: 0 0 12px;
  color: #d2dce6;
  font-size: 0.96rem;
}

.map-area {
  background: #0f141c;
  border: 1px solid var(--border);
  border-radius: 11px;
  padding: 10px 10px 12px;
  margin-bottom: 12px;
}
.map-legend {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px 10px;
  font-size: 0.76rem;
  color: var(--muted);
  margin-bottom: 8px;
}
.map-legend-keys {
  display: inline-flex;
  align-items: center;
  gap: 10px;
}
.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  color: var(--text);
  font-weight: 600;
}
.legend-swatch {
  width: 10px;
  height: 10px;
  border-radius: 3px;
  display: inline-block;
}
.legend-swatch-player { background: #1d4ed8; border: 1px solid #60a5fa; }
.legend-swatch-ally { background: #7e22ce; border: 1px solid #c084fc; }
.map-svg-wrap {
  display: flex;
  justify-content: center;
  overflow-x: auto;
}
svg.link-map {
  width: 100%;
  max-width: 440px;
  height: auto;
  display: block;
}
.map-node {
  cursor: pointer;
  outline: none;
}
.map-node .map-node-bg {
  transition: filter 120ms ease, stroke-width 120ms ease;
}
.map-node:hover .map-node-bg,
.map-node:focus-visible .map-node-bg {
  filter: brightness(1.18);
  stroke-width: 2.4;
}
.map-node:focus-visible .map-node-bg {
  stroke: #fef08a;
}

.map-pieces {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px solid #222b38;
}
.piece-btn {
  appearance: none;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 100%;
  padding: 5px 9px;
  min-height: 32px;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text);
  font: inherit;
  font-size: 0.84rem;
  font-weight: 600;
  line-height: 1.25;
  cursor: pointer;
  text-align: left;
  transition: background-color 120ms ease, border-color 120ms ease, transform 120ms ease;
}
.piece-btn-name {
  overflow-wrap: anywhere;
}
.piece-btn.piece-wearer-player {
  background: var(--player-bg);
  border-color: var(--player-border);
  color: var(--player-text);
}
.piece-btn.piece-wearer-ally {
  background: var(--ally-bg);
  border-color: var(--ally-border);
  color: var(--ally-text);
}
.piece-btn:hover {
  filter: brightness(1.15);
}
.piece-btn:focus-visible {
  outline: 2px solid #fef08a;
  outline-offset: 2px;
}
.piece-inline {
  min-height: 28px;
  padding: 3px 8px;
  font-size: 0.86rem;
}
.piece-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex: 0 0 auto;
  background: var(--grp-other);
}
.piece-btn[data-group="unique"] .piece-dot { background: var(--grp-unique); }
.piece-btn[data-group="skill"] .piece-dot { background: var(--grp-skill); }
.piece-btn[data-group="support"] .piece-dot { background: var(--grp-support); }
.piece-btn[data-group="notable"] .piece-dot,
.piece-btn[data-group="keystone"] .piece-dot,
.piece-btn[data-group="ascendancy"] .piece-dot { background: var(--grp-gold); }
.piece-btn-on {
  font-size: 0.72rem;
  font-weight: 500;
  opacity: 0.9;
  padding-left: 4px;
  border-left: 1px solid currentColor;
}
.piece-btn-who {
  font-size: 0.7rem;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  opacity: 0.9;
  padding-left: 4px;
  border-left: 1px solid currentColor;
}

.test-box {
  margin-top: 10px;
  padding: 11px 13px;
  background: var(--test-bg);
  border: 2px solid var(--test-border);
  border-radius: 10px;
  font-size: 0.94rem;
}
.test-box strong {
  display: block;
  color: var(--test-accent);
  font-size: 0.78rem;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  margin-bottom: 4px;
}
.doubt-box {
  margin-top: 10px;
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
.warn-box {
  margin-top: 10px;
  padding: 10px 12px;
  background: #2b210b;
  border: 1px solid var(--odd);
  border-radius: 10px;
  font-size: 0.88rem;
}
.warn-box strong {
  display: block;
  color: #fde047;
  font-size: 0.78rem;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  margin-bottom: 4px;
}
.warn-list {
  margin: 0;
  padding-left: 18px;
  color: #fef3c7;
}
.warn-list li { margin-bottom: 3px; }

details.evidence-details {
  margin-top: 12px;
  background: #121720;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 9px 12px;
}
details.evidence-details > summary {
  cursor: pointer;
  font-weight: 700;
  font-size: 0.88rem;
  color: #cbd5e1;
  list-style-position: inside;
  padding: 2px 0;
}
details.evidence-details > summary:focus-visible {
  outline: 2px solid #fef08a;
  outline-offset: 2px;
  border-radius: 4px;
}
.section-label {
  font-size: 0.74rem;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--muted);
  font-weight: 700;
  margin: 14px 0 8px;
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
  gap: 5px;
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
  color: #d2dce6;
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
  color: #d2dce6;
  font-size: 0.9rem;
}
ul.assumptions li { margin-bottom: 4px; }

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
  color: #cbd5e1;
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

/* Shared game-style item card tooltip & touch bottom sheet */
.tip-backdrop {
  position: fixed;
  inset: 0;
  background: rgba(5, 8, 13, 0.65);
  z-index: 990;
}
.tip-backdrop[hidden] { display: none; }

.item-tip {
  --tip-hdr-bg: #1f2630;
  --tip-accent: #94a3b8;
  --tip-name: #f1f5f9;
  --tip-kind: #cbd5e1;
  position: fixed;
  z-index: 1000;
  width: 320px;
  max-width: calc(100vw - 16px);
  max-height: calc(100vh - 16px);
  overflow-y: auto;
  background: #0d1118;
  border: 1.5px solid var(--tip-accent);
  border-radius: 10px;
  box-shadow: 0 14px 36px rgba(0, 0, 0, 0.72), inset 0 0 0 1px rgba(255, 255, 255, 0.06);
  color: var(--text);
  font-size: 0.86rem;
  line-height: 1.45;
  transition: opacity 110ms ease, transform 110ms ease;
}
.item-tip[hidden] { display: none; }

.item-tip[data-group="unique"] {
  --tip-hdr-bg: #3d1e0c;
  --tip-accent: #d97736;
  --tip-name: #ffd7ba;
  --tip-kind: #f6be98;
}
.item-tip[data-group="skill"] {
  --tip-hdr-bg: #0b2e30;
  --tip-accent: #2dd4bf;
  --tip-name: #ccfbf1;
  --tip-kind: #99f6e4;
}
.item-tip[data-group="support"] {
  --tip-hdr-bg: #102647;
  --tip-accent: #60a5fa;
  --tip-name: #dbeafe;
  --tip-kind: #bfdbfe;
}
.item-tip[data-group="notable"],
.item-tip[data-group="keystone"],
.item-tip[data-group="ascendancy"] {
  --tip-hdr-bg: #36280a;
  --tip-accent: #eab308;
  --tip-name: #fef08a;
  --tip-kind: #fde047;
}

.tip-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
  padding: 10px 12px 9px;
  background: var(--tip-hdr-bg);
  border-bottom: 2px solid var(--tip-accent);
  box-shadow: inset 0 -1px 0 rgba(0, 0, 0, 0.45);
}
.tip-header-main {
  flex: 1 1 auto;
  min-width: 0;
  text-align: center;
}
.tip-name {
  font-size: 0.98rem;
  font-weight: 700;
  color: var(--tip-name);
  letter-spacing: 0.01em;
  overflow-wrap: anywhere;
}
.tip-kind {
  margin-top: 2px;
  font-size: 0.74rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.06em;
  color: var(--tip-kind);
}
.tip-close {
  appearance: none;
  display: none;
  flex: 0 0 auto;
  width: 28px;
  height: 28px;
  border-radius: 6px;
  border: 1px solid rgba(255, 255, 255, 0.25);
  background: rgba(0, 0, 0, 0.35);
  color: var(--tip-name);
  font-size: 1.15rem;
  line-height: 1;
  cursor: pointer;
}
.tip-close:focus-visible {
  outline: 2px solid #fef08a;
  outline-offset: 1px;
}

.tip-body {
  padding: 10px 12px 12px;
}
.tip-weapons {
  margin-bottom: 9px;
  padding: 6px 8px;
  background: #131922;
  border: 1px solid #283344;
  border-radius: 6px;
  font-size: 0.78rem;
  color: #cbd5e1;
}
.tip-weapons-label {
  font-weight: 700;
  color: #e2e8f0;
}
.tip-lines {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.tip-line {
  padding: 3px 6px;
  border-radius: 5px;
  color: #e6edf3;
  overflow-wrap: anywhere;
}
.tip-line-quoted {
  background: #1b2838;
  border-left: 3px solid var(--tip-accent);
  color: #ffffff;
  font-weight: 600;
}
.tip-quote-mark {
  background: #3b2f0b;
  color: #fef08a;
  padding: 0 2px;
  border-radius: 3px;
}
.tip-line-empty {
  color: var(--muted);
  font-style: italic;
}

.item-tip.is-sheet {
  left: 8px;
  right: 8px;
  bottom: 8px;
  top: auto;
  width: auto;
  max-width: none;
  max-height: 75vh;
  border-radius: 14px;
  padding-bottom: env(safe-area-inset-bottom, 0px);
}
.item-tip.is-sheet .tip-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.item-tip.is-sheet .tip-header-main {
  text-align: left;
}

@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after {
    animation-duration: 0.01ms !important;
    animation-iteration-count: 1 !important;
    transition-duration: 0.01ms !important;
    scroll-behavior: auto !important;
  }
}
"""


_JS = r"""
(function () {
  "use strict";
  var dataEl = document.getElementById("entities");
  var ENTITIES = {};
  if (dataEl && dataEl.textContent) {
    try { ENTITIES = JSON.parse(dataEl.textContent); } catch (err) { ENTITIES = {}; }
  }

  var tip = document.getElementById("item-tip");
  var backdrop = document.getElementById("tip-backdrop");
  if (!tip || !backdrop) return;

  var nameEl = tip.querySelector(".tip-name");
  var kindEl = tip.querySelector(".tip-kind");
  var weaponsEl = tip.querySelector(".tip-weapons");
  var linesEl = tip.querySelector(".tip-lines");
  var closeBtn = tip.querySelector(".tip-close");

  var activeTrigger = null;
  var mode = null;
  var openTimer = null;
  var closeTimer = null;
  var lastPointerType = "mouse";
  var suppressFocus = false;
  var suppressFocusTimer = null;

  function clearTimers() {
    if (openTimer) { clearTimeout(openTimer); openTimer = null; }
    if (closeTimer) { clearTimeout(closeTimer); closeTimer = null; }
  }

  function titleCase(s) {
    return s.replace(/(^|\s|_)([a-z])/g, function (_, p, c) {
      return (p === "_" ? " " : p) + c.toUpperCase();
    });
  }

  function formatKind(kind, group) {
    if (!kind) return titleCase(group || "piece");
    var idx = kind.indexOf(":");
    if (idx !== -1) {
      var prefix = kind.slice(0, idx);
      var rest = kind.slice(idx + 1);
      if (prefix === "unique") return "Unique \u00b7 " + titleCase(rest);
      if (prefix === "asc") return "Ascendancy \u00b7 " + rest;
      if (prefix === "skill") {
        if (rest.indexOf("str") !== -1) return "Skill \u00b7 STR";
        if (rest.indexOf("dex") !== -1) return "Skill \u00b7 DEX";
        if (rest.indexOf("int") !== -1) return "Skill \u00b7 INT";
        return "Skill";
      }
      if (prefix === "support") {
        if (rest.indexOf("str") !== -1) return "Support \u00b7 STR";
        if (rest.indexOf("dex") !== -1) return "Support \u00b7 DEX";
        if (rest.indexOf("int") !== -1) return "Support \u00b7 INT";
        return "Support";
      }
      return titleCase(prefix) + " \u00b7 " + rest;
    }
    if (kind === "notable") return "Notable Passive";
    if (kind === "keystone") return "Keystone Passive";
    return titleCase(kind);
  }

  function getCardQuotes(trigger, uid) {
    var card = trigger && trigger.closest ? trigger.closest("article.card") : null;
    if (!card) return [];
    if (!card._quotesMap) {
      var raw = card.getAttribute("data-quotes");
      try { card._quotesMap = raw ? JSON.parse(raw) : {}; } catch (err) { card._quotesMap = {}; }
    }
    var list = card._quotesMap[uid];
    return Array.isArray(list) ? list : [];
  }

  function renderLine(li, text, quotes) {
    var matches = [];
    for (var i = 0; i < quotes.length; i++) {
      var q = quotes[i];
      if (!q || typeof q !== "string") continue;
      var pos = text.indexOf(q);
      while (pos !== -1) {
        matches.push({ start: pos, end: pos + q.length });
        pos = text.indexOf(q, pos + q.length);
      }
    }
    if (!matches.length) {
      li.textContent = text;
      return;
    }
    matches.sort(function (a, b) {
      return a.start - b.start || b.end - a.end;
    });
    var merged = [];
    for (var j = 0; j < matches.length; j++) {
      var m = matches[j];
      if (!merged.length || m.start >= merged[merged.length - 1].end) {
        merged.push({ start: m.start, end: m.end });
      } else if (m.end > merged[merged.length - 1].end) {
        merged[merged.length - 1].end = m.end;
      }
    }
    li.classList.add("tip-line-quoted");
    var cursor = 0;
    for (var k = 0; k < merged.length; k++) {
      var seg = merged[k];
      if (seg.start > cursor) {
        li.appendChild(document.createTextNode(text.slice(cursor, seg.start)));
      }
      var mk = document.createElement("mark");
      mk.className = "tip-quote-mark";
      mk.textContent = text.slice(seg.start, seg.end);
      li.appendChild(mk);
      cursor = seg.end;
    }
    if (cursor < text.length) {
      li.appendChild(document.createTextNode(text.slice(cursor)));
    }
  }

  function populateTip(uid, trigger) {
    var ent = ENTITIES[uid];
    if (!ent) return false;
    tip.setAttribute("data-group", ent.group || "other");
    nameEl.textContent = ent.name || uid;
    kindEl.textContent = formatKind(ent.kind || "", ent.group || "");

    weaponsEl.textContent = "";
    if (Array.isArray(ent.weapons) && ent.weapons.length) {
      var lbl = document.createElement("span");
      lbl.className = "tip-weapons-label";
      lbl.textContent = "Weapons: ";
      weaponsEl.appendChild(lbl);
      weaponsEl.appendChild(document.createTextNode(ent.weapons.join(", ")));
      weaponsEl.hidden = false;
    } else {
      weaponsEl.hidden = true;
    }

    linesEl.textContent = "";
    var quotes = getCardQuotes(trigger, uid);
    var lines = Array.isArray(ent.text) ? ent.text : [];
    if (lines.length) {
      for (var i = 0; i < lines.length; i++) {
        var li = document.createElement("li");
        li.className = "tip-line";
        renderLine(li, String(lines[i]), quotes);
        linesEl.appendChild(li);
      }
    } else {
      var emptyLi = document.createElement("li");
      emptyLi.className = "tip-line tip-line-empty";
      emptyLi.textContent = "No game text available.";
      linesEl.appendChild(emptyLi);
    }
    return true;
  }

  function positionFloating(trigger) {
    tip.classList.remove("is-sheet");
    backdrop.hidden = true;
    tip.style.left = "";
    tip.style.top = "";
    tip.style.visibility = "hidden";
    tip.hidden = false;

    var pad = 8;
    var vw = document.documentElement.clientWidth || window.innerWidth;
    var vh = window.innerHeight;
    var tr = trigger.getBoundingClientRect();
    var pr = tip.getBoundingClientRect();

    var left = tr.left + tr.width / 2 - pr.width / 2;
    if (left + pr.width > vw - pad) left = vw - pr.width - pad;
    if (left < pad) left = pad;

    var top = tr.bottom + 8;
    if (top + pr.height > vh - pad) {
      var above = tr.top - pr.height - 8;
      if (above >= pad) {
        top = above;
      } else {
        top = Math.max(pad, vh - pr.height - pad);
      }
    }
    if (top < pad) top = pad;

    tip.style.left = Math.round(left) + "px";
    tip.style.top = Math.round(top) + "px";
    tip.style.visibility = "";
  }

  function openTip(trigger, newMode) {
    clearTimers();
    var uid = trigger.getAttribute("data-uid");
    if (!uid || !populateTip(uid, trigger)) return;

    if (activeTrigger && activeTrigger !== trigger) {
      activeTrigger.removeAttribute("aria-describedby");
    }
    activeTrigger = trigger;
    mode = newMode;
    trigger.setAttribute("aria-describedby", "item-tip");

    if (newMode === "sheet") {
      tip.style.left = "";
      tip.style.top = "";
      tip.style.visibility = "";
      tip.classList.add("is-sheet");
      backdrop.hidden = false;
      tip.hidden = false;
    } else {
      positionFloating(trigger);
    }
  }

  function closeTip(restoreFocus) {
    clearTimers();
    var prev = activeTrigger;
    if (prev) prev.removeAttribute("aria-describedby");
    activeTrigger = null;
    mode = null;
    tip.hidden = true;
    tip.classList.remove("is-sheet");
    backdrop.hidden = true;
    if (restoreFocus && prev && typeof prev.focus === "function") {
      prev.focus();
    }
  }

  function scheduleClose() {
    if (closeTimer) clearTimeout(closeTimer);
    closeTimer = setTimeout(function () {
      closeTip(false);
    }, 180);
  }

  function findTrigger(el) {
    return el && el.closest ? el.closest("[data-uid]") : null;
  }

  document.addEventListener("pointerdown", function (event) {
    if (event.pointerType) lastPointerType = event.pointerType;
    var trig = findTrigger(event.target);
    if (trig) {
      suppressFocus = true;
      if (suppressFocusTimer) clearTimeout(suppressFocusTimer);
      suppressFocusTimer = setTimeout(function () { suppressFocus = false; }, 400);
      return;
    }
    if (event.target === backdrop) return;
    if (!tip.hidden && !tip.contains(event.target)) {
      closeTip(false);
    }
  }, true);

  document.addEventListener("pointerover", function (event) {
    if (event.pointerType !== "mouse") return;
    var trig = findTrigger(event.target);
    if (!trig) return;
    if (event.relatedTarget && trig.contains(event.relatedTarget)) return;
    if (mode === "sheet") return;
    if (closeTimer) { clearTimeout(closeTimer); closeTimer = null; }
    if (openTimer) { clearTimeout(openTimer); openTimer = null; }
    if (trig === activeTrigger && !tip.hidden) return;
    var delay = activeTrigger && !tip.hidden ? 60 : 120;
    openTimer = setTimeout(function () {
      openTip(trig, "hover");
    }, delay);
  });

  document.addEventListener("pointerout", function (event) {
    if (event.pointerType !== "mouse") return;
    var trig = findTrigger(event.target);
    if (!trig) return;
    if (event.relatedTarget && trig.contains(event.relatedTarget)) return;
    if (openTimer) { clearTimeout(openTimer); openTimer = null; }
    if (event.relatedTarget && tip.contains(event.relatedTarget)) return;
    if (mode === "hover") scheduleClose();
  });

  tip.addEventListener("pointerenter", function (event) {
    if (event.pointerType !== "mouse") return;
    if (closeTimer) { clearTimeout(closeTimer); closeTimer = null; }
  });

  tip.addEventListener("pointerleave", function (event) {
    if (event.pointerType !== "mouse") return;
    if (mode === "hover") scheduleClose();
  });

  document.addEventListener("click", function (event) {
    var trig = findTrigger(event.target);
    if (!trig) return;
    if (event.detail === 0 && !event.pointerType) {
      openTip(trig, "focus");
      return;
    }
    var pt = event.pointerType || lastPointerType;
    if (pt === "touch" || pt === "pen") {
      if (activeTrigger === trig && mode === "sheet" && !tip.hidden) {
        closeTip(false);
      } else {
        openTip(trig, "sheet");
      }
    } else if (pt === "mouse") {
      openTip(trig, "hover");
    } else {
      openTip(trig, "focus");
    }
  });

  document.addEventListener("focusin", function (event) {
    var trig = findTrigger(event.target);
    if (!trig) return;
    if (suppressFocus) {
      suppressFocus = false;
      return;
    }
    openTip(trig, "focus");
  });

  document.addEventListener("focusout", function () {
    if (mode !== "focus") return;
    setTimeout(function () {
      if (mode !== "focus") return;
      var cur = document.activeElement;
      if (cur && (cur === activeTrigger || tip.contains(cur))) return;
      closeTip(false);
    }, 0);
  });

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && !tip.hidden) {
      event.preventDefault();
      closeTip(tip.contains(document.activeElement));
      return;
    }
    if (event.key === "Enter" || event.key === " ") {
      var trig = findTrigger(event.target);
      if (trig && trig.tagName.toLowerCase() !== "button") {
        event.preventDefault();
        openTip(trig, "focus");
      }
    }
  });

  backdrop.addEventListener("click", function (event) {
    event.preventDefault();
    event.stopPropagation();
    closeTip(false);
  });

  if (closeBtn) {
    closeBtn.addEventListener("click", function () {
      closeTip(true);
    });
  }

  function repositionIfOpen() {
    if (!tip.hidden && mode !== "sheet" && activeTrigger) {
      var tr = activeTrigger.getBoundingClientRect();
      if (tr.width === 0 && tr.height === 0) {
        closeTip(false);
        return;
      }
      positionFloating(activeTrigger);
    }
  }
  window.addEventListener("resize", repositionIfOpen);
  window.addEventListener("scroll", repositionIfOpen, { passive: true });
})();
"""


def _render_card(
    card: Mapping[str, Any],
    by_uid: Mapping[str, Mapping[str, Any]],
    card_idx: int,
    warnings: Sequence[str] = (),
    measured: bool = False,
) -> str:
    title = _esc(card.get("title", "Untitled Idea"))
    risk_raw = str(card.get("risk", "odd")).lower()
    risk_cls = risk_raw if risk_raw in ("safe", "odd", "wild") else "odd"
    summary = _esc(card.get("summary", ""))

    wearer_by_uid: dict[str, str] = {}
    piece_buttons: list[str] = []
    seen_piece_uids: set[str] = set()
    for p in card.get("pieces") or ():
        if not isinstance(p, Mapping):
            continue
        uid = str(p.get("uid", ""))
        if not uid:
            continue
        used_by = "ally" if str(p.get("used_by", "player")) == "ally" else "player"
        on_uid = str(p.get("on", "")).strip() or None
        wearer_by_uid[uid] = used_by
        if uid not in seen_piece_uids:
            seen_piece_uids.add(uid)
            piece_buttons.append(_render_piece_button(uid, by_uid, used_by, inline=False, on_uid=on_uid))

    # Include any chain-referenced piece not explicitly in card["pieces"] in the map buttons too.
    for edge in card.get("chain") or ():
        if not isinstance(edge, Mapping):
            continue
        for key in ("from", "to"):
            u = str(edge.get(key, ""))
            if u and u not in seen_piece_uids:
                seen_piece_uids.add(u)
                wearer_by_uid.setdefault(u, "player")
                piece_buttons.append(_render_piece_button(u, by_uid, wearer_by_uid[u], inline=False))

    svg_map = _render_link_map(card, by_uid, wearer_by_uid, card_idx)

    chain_steps: list[str] = []
    for edge in card.get("chain") or ():
        if not isinstance(edge, Mapping):
            continue
        fr = str(edge.get("from", ""))
        to = str(edge.get("to", ""))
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

        fr_btn = _render_piece_button(fr, by_uid, fr_who, inline=True)
        to_btn = _render_piece_button(to, by_uid, to_who, inline=True)

        chain_steps.append(
            f'<div class="chain-step">'
            f'  <div class="chain-node">'
            f'    <div class="chain-node-head">{fr_btn}'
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
            f'    <div class="chain-node-head">{to_btn}'
            f'      <span class="pill {to_w_cls}">used by: {_esc(to_who)}</span></div>'
            f'    <blockquote class="quote">{_esc(edge.get("to_quote", ""))}</blockquote>'
            f'  </div>'
            f'</div>'
        )

    assumptions = [a for a in (card.get("assumptions") or ()) if isinstance(a, str)]
    assumptions_html = "".join(f"<li>{_esc(a)}</li>" for a in assumptions)
    doubt = _esc(card.get("biggest_doubt", ""))
    cheapest = _esc(card.get("cheapest_test", ""))
    quotes_json = _esc(json.dumps(_collect_card_quotes(card), ensure_ascii=False, separators=(",", ":")))

    link_word = "link" if len(chain_steps) == 1 else "links"
    asmp_word = "assumption" if len(assumptions) == 1 else "assumptions"

    warn_items = [w for w in warnings if isinstance(w, str) and w.strip()]
    warn_html = ""
    if warn_items:
        warn_li = "".join(f"<li>{_esc(w)}</li>" for w in warn_items)
        warn_html = f'  <div class="warn-box"><strong>Warnings</strong><ul class="warn-list">{warn_li}</ul></div>'

    return (
        f'<article class="card" data-quotes="{quotes_json}">'
        f'  <div class="card-head">'
        f'    <h2 class="card-title">{title}</h2>'
        f'    <span class="pill pill-risk-{risk_cls}">{_esc(risk_raw)}</span>'
        f'    <span class="pill pill-untested">Untested idea</span>'
        f'    <span class="pill">{"MEASURED" if measured else "UNMEASURED"}</span>'
        f'  </div>'
        f'  <p class="card-summary">{summary}</p>'
        f'  <div class="map-area">'
        f'    <div class="map-legend">'
        f'      <span class="map-legend-keys">'
        f'        <span class="legend-item"><span class="legend-swatch legend-swatch-player"></span>Player</span>'
        f'        <span class="legend-item"><span class="legend-swatch legend-swatch-ally"></span>Ally</span>'
        f'      </span>'
        f'      <span>Hover or tap a piece for details</span>'
        f'    </div>'
        f'    <div class="map-svg-wrap">{svg_map}</div>'
        f'    <div class="map-pieces" aria-label="Pieces in this path">{"".join(piece_buttons)}</div>'
        f'  </div>'
        f'  <div class="test-box"><strong>Try this first</strong><div>{cheapest}</div></div>'
        f'  <div class="doubt-box"><strong>Biggest doubt</strong><div>{doubt}</div></div>'
        f'{warn_html}'
        f'  <details class="evidence-details">'
        f'    <summary>Evidence &amp; assumptions ({len(chain_steps)} {link_word}, {len(assumptions)} {asmp_word})</summary>'
        f'    <div class="section-label">Evidence Chain</div>'
        f'    <div class="chain">{"".join(chain_steps)}</div>'
        f'    <div class="section-label">Assumptions</div>'
        f'    <ul class="assumptions">{assumptions_html}</ul>'
        f'  </details>'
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
            f'    <span class="pill">UNMEASURED</span>'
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


def _collect_used_entities(
    accepted: Sequence[Mapping[str, Any]],
    by_uid: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    used_uids: list[str] = []
    seen: set[str] = set()
    for res in accepted:
        card = res["card"]
        for p in card.get("pieces") or ():
            if isinstance(p, Mapping):
                u = str(p.get("uid", ""))
                if u and u not in seen:
                    seen.add(u)
                    used_uids.append(u)
        for edge in card.get("chain") or ():
            if isinstance(edge, Mapping):
                for key in ("from", "to"):
                    u = str(edge.get(key, ""))
                    if u and u not in seen:
                        seen.add(u)
                        used_uids.append(u)

    entities: dict[str, dict[str, Any]] = {}
    for uid in used_uids:
        ent = by_uid.get(uid)
        name, kind = _display_name(uid, by_uid)
        text = [str(t) for t in (ent.get("text") or ()) if t is not None] if ent else []
        weapons = [str(w) for w in (ent.get("weapons") or ()) if w is not None] if ent else []
        entities[uid] = {
            "name": name,
            "kind": kind,
            "group": _entity_group(kind),
            "text": text,
            "weapons": weapons,
        }
    return entities


def render(pack: Mapping[str, Any], results: Sequence[Mapping[str, Any]], *, allow_unmeasured=False) -> str:
    """Render checked build cards into a self-contained mobile-first dark HTML document."""
    by_uid, _ = load_entity_catalog(pack)
    pack_count = sum(
        1 for e in (pack.get("entities") or ()) if isinstance(e, Mapping) and e.get("uid")
    )
    seed_uid = str(pack.get("seed", ""))
    seed_name, _ = _display_name(seed_uid, by_uid)
    asc = str(pack.get("ascendancy", ""))

    accepted = [r for r in results if isinstance(r, Mapping) and r.get("ok") and isinstance(r.get("card"), Mapping)]
    rejected = [r for r in results if not (isinstance(r, Mapping) and r.get("ok") and isinstance(r.get("card"), Mapping))]

    measured = [verified(r["card"], pack) for r in accepted]
    if allow_unmeasured is not True and (rejected or not all(measured)):
        raise ValueError("UNMEASURED card. Supply linked measure and cycle evidence or set allow_unmeasured=true.")
    if accepted:
        cards_html = "".join(
            _render_card(r["card"], by_uid, idx, warnings=r.get("warnings") or (), measured=measured[idx])
            for idx, r in enumerate(accepted)
        )
    else:
        cards_html = '<div class="empty-note">No build cards passed the checks to show.</div>'

    rejected_html = _render_rejected(rejected)
    entities_json = _safe_json_for_script(_collect_used_entities(accepted, by_uid))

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
      <span class="pill">{pack_count} pack entities</span>
      <span class="pill pill-untested">Untested ideas</span>
    </div>
  </header>
  {cards_html}
  {rejected_html}
</main>
<div id="tip-backdrop" class="tip-backdrop" hidden></div>
<div id="item-tip" class="item-tip" role="tooltip" aria-live="polite" hidden>
  <div class="tip-header">
    <div class="tip-header-main">
      <div class="tip-name"></div>
      <div class="tip-kind"></div>
    </div>
    <button type="button" class="tip-close" aria-label="Close item details">&times;</button>
  </div>
  <div class="tip-body">
    <div class="tip-weapons" hidden></div>
    <ul class="tip-lines"></ul>
  </div>
</div>
<script type="application/json" id="entities">{entities_json}</script>
<script>{_JS}</script>
</body>
</html>
"""
