"""Self-contained, zero-CDN offline interactive HTML spread graph & timeline report."""

from __future__ import annotations

import json
from pathlib import Path

from .models import ScanReport


def _safe_json_for_script(data: object) -> str:
    """Serialize JSON safely for inline <script> injection (prevents </script> breakouts)."""
    raw = json.dumps(data, ensure_ascii=False)
    return raw.replace("</", "<\\/")


def render_html_report(report: ScanReport) -> str:
    """Generate a standalone interactive HTML dashboard (Spread Graph + Timeline + Traffic + Table)."""
    payload_json = _safe_json_for_script(report.to_dict())
    repo_name = report.target.full_name

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>ExposureTracer — {repo_name}</title>
<style>
  :root {{
    --bg: #070b12;
    --panel: #0d1320;
    --panel-2: #121a2b;
    --border: #1e293b;
    --text: #e2e8f0;
    --muted: #94a3b8;
    --accent: #38bdf8;
    --gold: #f59e0b;
    --green: #22c55e;
    --red: #f43f5e;
    --purple: #a855f7;
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: "Segoe UI", system-ui, -apple-system, Roboto, sans-serif;
    line-height: 1.45;
  }}
  a {{ color: var(--accent); text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
  header {{
    padding: 18px 24px;
    border-bottom: 1px solid var(--border);
    background: linear-gradient(180deg, #0c1424 0%, var(--bg) 100%);
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }}
  .brand {{
    display: flex;
    align-items: center;
    gap: 12px;
  }}
  .brand-dot {{
    width: 12px; height: 12px; border-radius: 50%;
    background: var(--accent);
    box-shadow: 0 0 14px var(--accent);
  }}
  .brand h1 {{
    margin: 0;
    font-size: 19px;
    font-weight: 700;
    letter-spacing: 0.3px;
  }}
  .brand .sub {{
    font-size: 13px;
    color: var(--muted);
  }}
  .meta-pill {{
    font-size: 12px;
    color: var(--muted);
    background: var(--panel);
    border: 1px solid var(--border);
    padding: 6px 12px;
    border-radius: 999px;
  }}
  .container {{
    max-width: 1460px;
    margin: 0 auto;
    padding: 18px 24px 40px;
  }}
  .index-strip {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 10px 14px;
    margin-bottom: 14px;
    font-size: 12px;
  }}
  .idx-badge {{
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 4px 10px;
    border-radius: 8px;
    border: 1px solid var(--border);
    font-weight: 600;
  }}
  .idx-yes {{ background: #052e16; border-color: #166534; color: #4ade80; }}
  .idx-no {{ background: #2c0b16; border-color: #881337; color: #fb7185; }}
  .idx-unk {{ background: #2d1a04; border-color: #92400e; color: #fbbf24; }}
  .kpis {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
    gap: 12px;
    margin-bottom: 18px;
  }}
  .kpi {{
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 14px 16px;
  }}
  .kpi-label {{
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.8px;
    color: var(--muted);
  }}
  .kpi-val {{
    font-size: 24px;
    font-weight: 700;
    margin-top: 4px;
  }}
  .kpi-sub {{
    font-size: 12px;
    color: var(--muted);
    margin-top: 2px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .grid-main {{
    display: grid;
    grid-template-columns: 1fr 340px;
    gap: 16px;
    margin-bottom: 18px;
  }}
  @media (max-width: 1020px) {{
    .grid-main {{ grid-template-columns: 1fr; }}
  }}
  .card {{
    background: var(--panel);
    border: 1px solid var(--border);
    border-radius: 12px;
    overflow: hidden;
  }}
  .card-head {{
    padding: 12px 16px;
    border-bottom: 1px solid var(--border);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    background: var(--panel-2);
  }}
  .card-head h2 {{
    margin: 0;
    font-size: 14px;
    font-weight: 600;
    letter-spacing: 0.2px;
  }}
  .controls {{
    display: flex;
    gap: 8px;
    align-items: center;
    flex-wrap: wrap;
  }}
  button, select, input {{
    background: var(--bg);
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 5px 10px;
    font-size: 12px;
  }}
  button {{ cursor: pointer; }}
  button:hover {{ border-color: var(--accent); }}
  #graphWrap {{
    position: relative;
    height: 520px;
    background: radial-gradient(circle at 50% 45%, #0f192d 0%, #070b12 75%);
  }}
  #graphCanvas {{
    width: 100%;
    height: 100%;
    display: block;
    cursor: grab;
  }}
  #graphCanvas:active {{ cursor: grabbing; }}
  .legend {{
    position: absolute;
    left: 12px;
    bottom: 12px;
    background: rgba(7, 11, 18, 0.86);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 10px;
    font-size: 11px;
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    max-width: 85%;
  }}
  .legend-item {{ display: inline-flex; align-items: center; gap: 5px; color: var(--muted); }}
  .swatch {{ width: 9px; height: 9px; border-radius: 50%; display: inline-block; }}
  #inspector {{
    padding: 14px 16px;
    font-size: 13px;
    height: 520px;
    overflow-y: auto;
  }}
  .pill {{
    display: inline-block;
    padding: 2px 8px;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 600;
    background: #172554;
    color: #93c5fd;
    margin-right: 4px;
  }}
  .pill-p0 {{ background: rgba(245, 158, 11, 0.18); color: #fbbf24; border: 1px solid rgba(245, 158, 11, 0.4); }}
  .pill-high {{ background: rgba(34, 197, 94, 0.16); color: #4ade80; }}
  .pill-med {{ background: rgba(56, 189, 248, 0.16); color: #38bdf8; }}
  .pill-low {{ background: rgba(148, 163, 184, 0.16); color: #cbd5e1; }}
  .grid-2 {{
    display: grid;
    grid-template-columns: 1.3fr 1fr;
    gap: 16px;
    margin-bottom: 18px;
  }}
  @media (max-width: 960px) {{
    .grid-2 {{ grid-template-columns: 1fr; }}
  }}
  #timelineCanvas {{
    width: 100%;
    height: 240px;
    display: block;
  }}
  .traffic-list {{
    padding: 14px 16px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }}
  .traffic-row {{
    display: grid;
    grid-template-columns: 105px 1fr 56px;
    gap: 10px;
    align-items: center;
    font-size: 12px;
  }}
  .bar-bg {{
    height: 9px;
    background: #111b2e;
    border-radius: 999px;
    overflow: hidden;
  }}
  .bar-fill {{
    height: 100%;
    border-radius: 999px;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 12.5px;
  }}
  th, td {{
    padding: 9px 12px;
    border-bottom: 1px solid var(--border);
    text-align: left;
    vertical-align: top;
  }}
  th {{
    font-size: 11px;
    text-transform: uppercase;
    letter-spacing: 0.6px;
    color: var(--muted);
    background: var(--panel-2);
    position: sticky;
    top: 0;
  }}
  tr:hover td {{ background: rgba(56, 189, 248, 0.04); }}
  .table-wrap {{ max-height: 460px; overflow-y: auto; }}
  .snippet {{ color: var(--muted); font-size: 11.5px; margin-top: 3px; }}
  .kv {{ margin: 8px 0; }}
  .kv b {{ color: var(--muted); font-weight: 600; font-size: 11px; text-transform: uppercase; display: block; }}
</style>
</head>
<body>
<header>
  <div class="brand">
    <div class="brand-dot"></div>
    <div>
      <h1>ExposureTracer &middot; <a id="repoLink" target="_blank" rel="noopener"></a></h1>
      <div class="sub" id="repoDesc"></div>
    </div>
  </div>
  <div class="meta-pill" id="scanMeta"></div>
</header>

<div class="container">
  <div class="index-strip" id="indexStrip" style="display:none;"></div>
  <div class="kpis" id="kpiGrid"></div>

  <div class="grid-main">
    <div class="card">
      <div class="card-head">
        <h2>Interactive Exposure Spread Graph</h2>
        <div class="controls">
          <button id="btnResetZoom">Reset View</button>
          <button id="btnRelayout">Re-settle</button>
        </div>
      </div>
      <div id="graphWrap">
        <canvas id="graphCanvas"></canvas>
        <div class="legend" id="graphLegend"></div>
      </div>
    </div>

    <div class="card">
      <div class="card-head">
        <h2>Node Inspector</h2>
        <span style="font-size:11px;color:var(--muted)">Click any node</span>
      </div>
      <div id="inspector">
        <p style="color:var(--muted)">Select a node on the spread graph or a row in the timeline table to inspect engagement, outbound/resolved links, confidence signals, and repost chain connections.</p>
      </div>
    </div>
  </div>

  <div class="grid-2">
    <div class="card">
      <div class="card-head">
        <h2>Exposure Timeline &amp; GitHub Star Velocity</h2>
        <span style="font-size:11px;color:var(--muted)" id="spikeNote"></span>
      </div>
      <div style="padding:10px 14px;">
        <canvas id="timelineCanvas"></canvas>
      </div>
    </div>

    <div class="card">
      <div class="card-head">
        <h2>Likely Traffic Sources</h2>
        <span style="font-size:11px;color:var(--muted)">Weighted exposure share</span>
      </div>
      <div class="traffic-list" id="trafficList"></div>
    </div>
  </div>

  <div class="card">
    <div class="card-head">
      <h2>All Discovered Mentions</h2>
      <div class="controls">
        <input id="searchBox" type="search" placeholder="Filter title, author, URL..." />
        <select id="platformFilter"><option value="">All platforms</option></select>
        <select id="sortBy">
          <option value="time">Sort: Chronological</option>
          <option value="score">Sort: Exposure Score</option>
          <option value="eng">Sort: Engagement</option>
        </select>
      </div>
    </div>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Date (UTC)</th>
            <th>Platform</th>
            <th>Score</th>
            <th>Engagement</th>
            <th>Author</th>
            <th>Mention &amp; Context</th>
          </tr>
        </thead>
        <tbody id="mentionsTbody"></tbody>
      </table>
    </div>
  </div>
</div>

<script>
const REPORT = {payload_json};

const PLATFORM_COLORS = {{
  hackernews: "#ff6600",
  reddit: "#ff4500",
  x: "#e2e8f0",
  linkedin: "#0a66c2",
  bluesky: "#38bdf8",
  github: "#a855f7",
  devto: "#22c55e",
  lobsters: "#ef4444",
  telegram: "#06b6d4",
  youtube: "#f43f5e",
  medium: "#94a3b8",
  substack: "#fb923c",
  habr: "#60a5fa",
  rss: "#eab308",
  web: "#64748b"
}};

const EDGE_COLORS = {{
  direct_citation: "#22c55e",
  crosspost: "#38bdf8",
  text_echo: "#a855f7",
  probable_cascade: "#475569"
}};

function esc(s) {{
  return String(s ?? "").replace(/[&<>"]/g, c => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}})[c]);
}}

// Header
const repoLink = document.getElementById("repoLink");
repoLink.textContent = REPORT.target.full_name;
repoLink.href = REPORT.target.canonical_url;
document.getElementById("repoDesc").textContent = REPORT.target.description || "GitHub Repository Exposure Trace";
document.getElementById("scanMeta").textContent = "Scanned " + REPORT.scanned_at + " | Stars: " + REPORT.target.stars;

// Indexation Strip (inline SVG check / cross / alert)
const idxList = REPORT.indexation || [];
if (idxList.length) {{
  const strip = document.getElementById("indexStrip");
  strip.style.display = "flex";
  const svgCheck = '<svg width="13" height="13" viewBox="0 0 16 16" fill="none"><path d="M3 8.5L6.5 12L13 4.5" stroke="#22c55e" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const svgCross = '<svg width="13" height="13" viewBox="0 0 16 16" fill="none"><path d="M4 4L12 12M12 4L4 12" stroke="#f43f5e" stroke-width="2.2" stroke-linecap="round"/></svg>';
  const svgUnk = '<svg width="13" height="13" viewBox="0 0 16 16" fill="none"><circle cx="8" cy="8" r="6" stroke="#f59e0b" stroke-width="1.8"/><path d="M8 5V8.5M8 11H8.01" stroke="#f59e0b" stroke-width="1.8" stroke-linecap="round"/></svg>';
  strip.innerHTML = '<span style="color:var(--muted);font-weight:600;margin-right:4px;">Repo Indexed:</span>' + idxList.map(i => {{
    const cls = i.status === "indexed" ? "idx-yes" : (i.status === "not_indexed" ? "idx-no" : "idx-unk");
    const icon = i.status === "indexed" ? svgCheck : (i.status === "not_indexed" ? svgCross : svgUnk);
    return `<span class="idx-badge ${{cls}}" title="${{esc(i.detail || i.status)}}">${{icon}}${{esc(i.label)}}</span>`;
  }}).join("");
}}

// KPIs
const summary = REPORT.summary;
const pz = REPORT.patient_zero;
const kpis = [
  {{ label: "Verified Mentions", val: summary.total_mentions, sub: "Noise filtered: " + summary.rejected_noise }},
  {{ label: "Total Exposure Score", val: Number(summary.total_exposure_score || 0).toFixed(1), sub: "Across " + summary.platforms_count + " platform(s)" }},
  {{ label: "Patient Zero", val: pz ? pz.platform.toUpperCase() : "N/A", sub: pz ? ((pz.published_at || "undated").slice(0,16) + " · " + (pz.author || "unknown")) : "No mentions yet" }},
  {{ label: "Repost Chains", val: summary.repost_edges_count, sub: "Duplicate clusters: " + summary.clusters_count }},
  {{ label: "GitHub Stars", val: REPORT.target.stars, sub: "Star spikes detected: " + (REPORT.star_spikes || []).length }}
];
document.getElementById("kpiGrid").innerHTML = kpis.map(k => `
  <div class="kpi">
    <div class="kpi-label">${{esc(k.label)}}</div>
    <div class="kpi-val">${{esc(k.val)}}</div>
    <div class="kpi-sub">${{esc(k.sub)}}</div>
  </div>
`).join("");

// Inspector
function showInspector(m) {{
  const el = document.getElementById("inspector");
  if (!m) return;
  const confClass = m.confidence === "high" ? "pill-high" : (m.confidence === "medium" ? "pill-med" : "pill-low");
  const p0Badge = m.is_patient_zero ? '<span class="pill pill-p0">PATIENT ZERO</span>' : '';
  const clBadge = m.cluster_id ? `<span class="pill">${{esc(m.cluster_id)}}</span>` : '';
  const links = [...(m.outbound_links || []), ...(m.resolved_links || [])].slice(0, 6);
  const edgesOut = (REPORT.repost_chains || []).filter(e => e.source === m.id);
  const edgesIn = (REPORT.repost_chains || []).filter(e => e.target === m.id);

  el.innerHTML = `
    <div style="margin-bottom:8px;">
      ${{p0Badge}}
      <span class="pill" style="background:${{PLATFORM_COLORS[m.platform] || '#334155'}}22;color:${{PLATFORM_COLORS[m.platform] || '#cbd5e1'}}">${{esc(m.platform.toUpperCase())}}</span>
      <span class="pill ${{confClass}}">${{esc(m.confidence)}}</span>
      ${{clBadge}}
    </div>
    <div style="font-weight:600;font-size:14px;margin-bottom:6px;">${{esc(m.title)}}</div>
    <div style="margin-bottom:10px;"><a href="${{esc(m.canonical_url)}}" target="_blank" rel="noopener">Open Original Source &nearr;</a></div>
    <div class="kv"><b>Published (UTC)</b>${{esc(m.published_at || "undated")}}</div>
    <div class="kv"><b>Author</b>${{esc(m.author || "unknown")}} ${{m.is_author_self_post ? "(Repo Owner)" : ""}}</div>
    <div class="kv"><b>Exposure &amp; Engagement</b>Score: ${{Number(m.exposure_score).toFixed(1)}} &middot; Likes: ${{m.likes}} &middot; Comments: ${{m.comments}} &middot; Reposts: ${{m.reposts}}${{m.views ? " &middot; Views: " + m.views : ""}}</div>
    <div class="kv"><b>Snippet</b><div style="color:#cbd5e1;font-size:12px;">${{esc(m.snippet || "(no snippet)")}}</div></div>
    <div class="kv"><b>Confidence Signals</b>${{esc((m.confidence_reasons || []).join(", ") || "-")}}</div>
    <div class="kv"><b>Propagation Links</b>Incoming: ${{edgesIn.length}} &middot; Outgoing: ${{edgesOut.length}}</div>
    ${{links.length ? `<div class="kv"><b>Extracted / Unshortened Links</b>${{links.map(u => `<div style="font-size:11px;word-break:break-all;"><a href="${{esc(u)}}" target="_blank" rel="noopener">${{esc(u)}}</a></div>`).join("")}}</div>` : ""}}
  `;
}}

// Traffic Sources
const trafficEl = document.getElementById("trafficList");
const sources = REPORT.traffic_sources || [];
if (!sources.length) {{
  trafficEl.innerHTML = '<div style="color:var(--muted);font-size:13px;">No traffic sources computed yet.</div>';
}} else {{
  trafficEl.innerHTML = sources.slice(0, 10).map(ts => `
    <div class="traffic-row">
      <div><strong style="color:${{PLATFORM_COLORS[ts.platform] || '#cbd5e1'}}">${{esc(ts.platform)}}</strong> <span style="color:var(--muted)">(${{ts.mention_count}})</span></div>
      <div class="bar-bg"><div class="bar-fill" style="width:${{Math.max(3, ts.share_percent)}}%;background:${{PLATFORM_COLORS[ts.platform] || '#38bdf8'}}"></div></div>
      <div style="text-align:right;font-variant-numeric:tabular-nums;">${{ts.share_percent.toFixed(1)}}%</div>
    </div>
  `).join("");
}}

// Mentions Table
const mentions = REPORT.mentions || [];
const platSelect = document.getElementById("platformFilter");
[...new Set(mentions.map(m => m.platform))].sort().forEach(p => {{
  const opt = document.createElement("option");
  opt.value = p; opt.textContent = p;
  platSelect.appendChild(opt);
}});

function renderTable() {{
  const q = document.getElementById("searchBox").value.trim().toLowerCase();
  const pf = platSelect.value;
  const sortMode = document.getElementById("sortBy").value;
  let list = mentions.filter(m => {{
    if (pf && m.platform !== pf) return false;
    if (q && !(m.title + " " + m.snippet + " " + m.author + " " + m.canonical_url).toLowerCase().includes(q)) return false;
    return true;
  }});
  if (sortMode === "score") list.sort((a,b) => b.exposure_score - a.exposure_score);
  else if (sortMode === "eng") list.sort((a,b) => (b.likes+b.comments+b.reposts) - (a.likes+a.comments+a.reposts));

  const tbody = document.getElementById("mentionsTbody");
  tbody.innerHTML = list.map((m, i) => `
    <tr data-id="${{esc(m.id)}}" style="cursor:pointer;">
      <td style="white-space:nowrap;color:var(--muted)">${{esc((m.published_at || "undated").slice(0,16).replace("T"," "))}}</td>
      <td><span class="swatch" style="background:${{PLATFORM_COLORS[m.platform] || '#64748b'}}"></span> ${{esc(m.platform)}}</td>
      <td style="font-weight:600;color:#fbbf24">${{Number(m.exposure_score).toFixed(1)}}</td>
      <td style="white-space:nowrap;color:var(--muted)">${{m.likes}}/${{m.comments}}/${{m.reposts}}</td>
      <td>${{esc(m.author || "-")}}</td>
      <td>
        ${{m.is_patient_zero ? '<span class="pill pill-p0">P0</span>' : ''}}
        ${{m.cluster_id ? `<span class="pill">${{esc(m.cluster_id)}}</span>` : ''}}
        <a href="${{esc(m.canonical_url)}}" target="_blank" rel="noopener">${{esc(m.title)}}</a>
        <div class="snippet">${{esc((m.snippet || "").slice(0, 160))}}</div>
      </td>
    </tr>
  `).join("");
  tbody.querySelectorAll("tr").forEach(tr => {{
    tr.addEventListener("click", () => {{
      const hit = mentions.find(x => x.id === tr.dataset.id);
      if (hit) showInspector(hit);
    }});
  }});
}}
document.getElementById("searchBox").addEventListener("input", renderTable);
platSelect.addEventListener("change", renderTable);
document.getElementById("sortBy").addEventListener("change", renderTable);
renderTable();

// Interactive Force-Directed Spread Graph (Zero-CDN Canvas)
const canvas = document.getElementById("graphCanvas");
const ctx = canvas.getContext("2d");
let width = 800, height = 520;
let zoom = 1, panX = 0, panY = 0;
let draggingNode = null, panning = false, lastMouse = null, selectedId = null;

const nodes = mentions.map((m, idx) => {{
  const angle = (idx / Math.max(1, mentions.length)) * Math.PI * 2;
  const rad = m.is_patient_zero ? 0 : 120 + (idx % 5) * 40;
  return {{
    id: m.id,
    data: m,
    x: Math.cos(angle) * rad,
    y: Math.sin(angle) * rad,
    vx: 0, vy: 0,
    r: Math.max(8, Math.min(26, 7 + Math.sqrt(Math.max(1, m.exposure_score)) * 1.6)),
    color: PLATFORM_COLORS[m.platform] || "#64748b"
  }};
}});
const nodeById = new Map(nodes.map(n => [n.id, n]));
const edges = (REPORT.repost_chains || [])
  .map(e => ({{ source: nodeById.get(e.source), target: nodeById.get(e.target), relation: e.relation, confidence: e.confidence }}))
  .filter(e => e.source && e.target);

// Legend
const usedPlatforms = [...new Set(mentions.map(m => m.platform))];
document.getElementById("graphLegend").innerHTML =
  '<span class="legend-item"><span class="swatch" style="background:#f59e0b;box-shadow:0 0 6px #f59e0b"></span>Patient Zero</span>' +
  usedPlatforms.map(p => `<span class="legend-item"><span class="swatch" style="background:${{PLATFORM_COLORS[p] || '#64748b'}}"></span>${{esc(p)}}</span>`).join("");

function resizeGraph() {{
  const rect = canvas.parentElement.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  width = rect.width; height = rect.height;
  canvas.width = width * dpr; canvas.height = height * dpr;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}}
window.addEventListener("resize", resizeGraph);
resizeGraph();

function stepPhysics() {{
  const repulse = 3200;
  for (let i = 0; i < nodes.length; i++) {{
    for (let j = i + 1; j < nodes.length; j++) {{
      const a = nodes[i], b = nodes[j];
      let dx = b.x - a.x, dy = b.y - a.y;
      let d2 = dx * dx + dy * dy + 25;
      let d = Math.sqrt(d2);
      let f = repulse / d2;
      let fx = (dx / d) * f, fy = (dy / d) * f;
      a.vx -= fx; a.vy -= fy;
      b.vx += fx; b.vy += fy;
    }}
  }}
  for (const e of edges) {{
    let dx = e.target.x - e.source.x, dy = e.target.y - e.source.y;
    let d = Math.sqrt(dx * dx + dy * dy) || 1;
    let targetLen = e.relation === "direct_citation" ? 95 : 135;
    let f = (d - targetLen) * 0.015;
    let fx = (dx / d) * f, fy = (dy / d) * f;
    e.source.vx += fx; e.source.vy += fy;
    e.target.vx -= fx; e.target.vy -= fy;
  }}
  for (const n of nodes) {{
    if (n === draggingNode) continue;
    n.vx -= n.x * 0.004;
    n.vy -= n.y * 0.004;
    n.vx *= 0.85; n.vy *= 0.85;
    n.x += n.vx; n.y += n.vy;
  }}
}}

function worldToScreen(x, y) {{
  return [x * zoom + width / 2 + panX, y * zoom + height / 2 + panY];
}}
function screenToWorld(sx, sy) {{
  return [(sx - width / 2 - panX) / zoom, (sy - height / 2 - panY) / zoom];
}}

function drawGraph() {{
  ctx.clearRect(0, 0, width, height);
  if (!nodes.length) {{
    ctx.fillStyle = "#94a3b8";
    ctx.font = "14px Segoe UI, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("No mentions found to graph yet.", width / 2, height / 2);
    return;
  }}

  ctx.save();
  ctx.translate(width / 2 + panX, height / 2 + panY);
  ctx.scale(zoom, zoom);

  // Edges with directional arrows
  for (const e of edges) {{
    ctx.beginPath();
    ctx.moveTo(e.source.x, e.source.y);
    ctx.lineTo(e.target.x, e.target.y);
    ctx.strokeStyle = EDGE_COLORS[e.relation] || "#475569";
    ctx.lineWidth = e.relation === "direct_citation" ? 2.2 : 1.3;
    ctx.setLineDash(e.relation === "probable_cascade" ? [4, 4] : []);
    ctx.stroke();
    ctx.setLineDash([]);

    const ang = Math.atan2(e.target.y - e.source.y, e.target.x - e.source.x);
    const tipX = e.target.x - Math.cos(ang) * (e.target.r + 4);
    const tipY = e.target.y - Math.sin(ang) * (e.target.r + 4);
    ctx.beginPath();
    ctx.moveTo(tipX, tipY);
    ctx.lineTo(tipX - 7 * Math.cos(ang - 0.45), tipY - 7 * Math.sin(ang - 0.45));
    ctx.lineTo(tipX - 7 * Math.cos(ang + 0.45), tipY - 7 * Math.sin(ang + 0.45));
    ctx.closePath();
    ctx.fillStyle = EDGE_COLORS[e.relation] || "#475569";
    ctx.fill();
  }}

  // Nodes
  for (const n of nodes) {{
    if (n.data.is_patient_zero) {{
      ctx.beginPath();
      ctx.arc(n.x, n.y, n.r + 7, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(245, 158, 11, 0.75)";
      ctx.lineWidth = 2.5;
      ctx.stroke();
    }}
    ctx.beginPath();
    ctx.arc(n.x, n.y, n.r, 0, Math.PI * 2);
    ctx.fillStyle = n.color;
    ctx.fill();
    ctx.lineWidth = n.id === selectedId ? 3 : 1.5;
    ctx.strokeStyle = n.id === selectedId ? "#ffffff" : "#070b12";
    ctx.stroke();

    ctx.fillStyle = "#e2e8f0";
    ctx.font = "11px Segoe UI, sans-serif";
    ctx.textAlign = "center";
    const lbl = (n.data.is_patient_zero ? "[P0] " : "") + n.data.platform;
    ctx.fillText(lbl, n.x, n.y + n.r + 13);
  }}
  ctx.restore();
}}

let physicsTicks = 220;
function animate() {{
  if (physicsTicks > 0 || draggingNode) {{
    stepPhysics();
    if (!draggingNode) physicsTicks--;
  }}
  drawGraph();
  requestAnimationFrame(animate);
}}
animate();

function hitNode(sx, sy) {{
  const [wx, wy] = screenToWorld(sx, sy);
  for (let i = nodes.length - 1; i >= 0; i--) {{
    const n = nodes[i];
    if (Math.hypot(wx - n.x, wy - n.y) <= n.r + 4) return n;
  }}
  return null;
}}

canvas.addEventListener("mousedown", ev => {{
  const rect = canvas.getBoundingClientRect();
  const sx = ev.clientX - rect.left, sy = ev.clientY - rect.top;
  const hit = hitNode(sx, sy);
  if (hit) {{
    draggingNode = hit;
    selectedId = hit.id;
    showInspector(hit.data);
  }} else {{
    panning = true;
  }}
  lastMouse = [sx, sy];
}});
window.addEventListener("mousemove", ev => {{
  if (!draggingNode && !panning) return;
  const rect = canvas.getBoundingClientRect();
  const sx = ev.clientX - rect.left, sy = ev.clientY - rect.top;
  if (draggingNode) {{
    const [wx, wy] = screenToWorld(sx, sy);
    draggingNode.x = wx; draggingNode.y = wy;
    draggingNode.vx = 0; draggingNode.vy = 0;
  }} else if (panning && lastMouse) {{
    panX += sx - lastMouse[0];
    panY += sy - lastMouse[1];
  }}
  lastMouse = [sx, sy];
}});
window.addEventListener("mouseup", () => {{ draggingNode = null; panning = false; }});
canvas.addEventListener("wheel", ev => {{
  ev.preventDefault();
  const factor = ev.deltaY < 0 ? 1.12 : 0.89;
  zoom = Math.max(0.25, Math.min(3.5, zoom * factor));
}}, {{ passive: false }});

document.getElementById("btnResetZoom").addEventListener("click", () => {{ zoom = 1; panX = 0; panY = 0; }});
document.getElementById("btnRelayout").addEventListener("click", () => {{ physicsTicks = 180; }});
if (pz) {{ selectedId = pz.id; showInspector(pz); }}

// Timeline + Star Velocity Chart
(function drawTimeline() {{
  const tc = document.getElementById("timelineCanvas");
  const tctx = tc.getContext("2d");
  const dpr = window.devicePixelRatio || 1;
  const rect = tc.getBoundingClientRect();
  const w = rect.width || 620, h = 240;
  tc.width = w * dpr; tc.height = h * dpr;
  tctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  const dayMap = new Map();
  for (const [d, s] of Object.entries(REPORT.star_history || {{}})) {{
    dayMap.set(d, {{ stars: s, exposure: 0, count: 0 }});
  }}
  for (const m of mentions) {{
    if (!m.published_at) continue;
    const d = m.published_at.slice(0, 10);
    const cur = dayMap.get(d) || {{ stars: 0, exposure: 0, count: 0 }};
    cur.exposure += m.exposure_score;
    cur.count += 1;
    dayMap.set(d, cur);
  }}
  const days = [...dayMap.keys()].sort();
  document.getElementById("spikeNote").textContent =
    (REPORT.star_spikes || []).length ? `${{REPORT.star_spikes.length}} star spike(s) correlated` : "Mentions & stars by UTC day";

  if (!days.length) {{
    tctx.fillStyle = "#94a3b8";
    tctx.font = "13px Segoe UI, sans-serif";
    tctx.fillText("No dated mentions or star history available for timeline chart.", 20, h / 2);
    return;
  }}

  const pad = {{ l: 38, r: 18, t: 18, b: 32 }};
  const cw = w - pad.l - pad.r, ch = h - pad.t - pad.b;
  const maxExp = Math.max(10, ...days.map(d => dayMap.get(d).exposure));
  const maxStars = Math.max(1, ...days.map(d => dayMap.get(d).stars));
  const step = cw / Math.max(1, days.length);

  // Baseline axis
  tctx.strokeStyle = "#1e293b";
  tctx.beginPath();
  tctx.moveTo(pad.l, h - pad.b);
  tctx.lineTo(w - pad.r, h - pad.b);
  tctx.stroke();

  // Bars for stars (amber) + exposure (cyan)
  days.forEach((d, i) => {{
    const row = dayMap.get(d);
    const x = pad.l + i * step + step * 0.15;
    const bw = Math.max(3, step * 0.32);

    if (row.stars > 0) {{
      const bh = (row.stars / maxStars) * ch;
      tctx.fillStyle = "rgba(245, 158, 11, 0.72)";
      tctx.fillRect(x, h - pad.b - bh, bw, bh);
    }}
    if (row.exposure > 0) {{
      const eh = (row.exposure / maxExp) * ch;
      tctx.fillStyle = "rgba(56, 189, 248, 0.85)";
      tctx.fillRect(x + bw + 2, h - pad.b - eh, bw, eh);
    }}
    if (days.length <= 12 || i % Math.ceil(days.length / 8) === 0) {{
      tctx.fillStyle = "#94a3b8";
      tctx.font = "10px Segoe UI, sans-serif";
      tctx.fillText(d.slice(5), x, h - 10);
    }}
  }});

  // Mini legend top-left
  tctx.fillStyle = "#38bdf8"; tctx.fillRect(pad.l, 4, 10, 8);
  tctx.fillStyle = "#cbd5e1"; tctx.font = "11px Segoe UI, sans-serif"; tctx.fillText("Exposure Score", pad.l + 15, 12);
  tctx.fillStyle = "#f59e0b"; tctx.fillRect(pad.l + 120, 4, 10, 8);
  tctx.fillStyle = "#cbd5e1"; tctx.fillText("GitHub Stars/day", pad.l + 135, 12);
}})();
</script>
</body>
</html>
"""


def export_html(report: ScanReport, output_path: str | Path) -> Path:
    """Write standalone offline interactive HTML dashboard to disk."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_html_report(report), encoding="utf-8")
    return path
