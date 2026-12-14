"""Generate docs/figures/src/stack.draft.html (stack-diagram template with %%ICON_x%% tokens).

Usage: python stack.py <stack-diagram skill dir> <out draft html>
Every node, edge and label below is a component of the repo: compose.yaml, collector/config.yaml,
src/telemetry, spark/daily.py, src/evals, src/dqkit, src/obskit, grafana/.
"""

import re
import sys
from pathlib import Path

W, H = 1264, 660
COLS = [114, 284, 454, 624, 794, 964, 1134]
A, B, C = 70, 250, 480  # tile tops of the three rows
DOCKER = {"collector", "rabbitmq", "lander", "modeler", "spark", "postgresql", "monitor", "grafana"}


def node(col, top, icon, name, role, key=None):
    badge = '<img class="dkr" src="%%ICON_docker%%" alt="">' if (key or icon) in DOCKER else ""
    return (
        f'<div class="node" style="left:{COLS[col] - 66}px;top:{top}px">'
        f'<div class="tile"><img src="%%ICON_{icon}%%" alt="">{badge}</div>'
        f'<div class="name"><span>{name}</span></div><div class="role"><span>{role}</span></div>'
        "</div>"
    )


def group(cls, x, y, w, h, icon, label):
    return (
        f'<div class="group {cls}" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px;">'
        f'<div class="g-label"><img src="%%ICON_{icon}%%" alt="">{label}</div></div>'
    )


def edge(d, cls="n", marker=True):
    m = ' marker-end="url(#ar)"' if marker else ""
    return f'<path class="{cls}" d="{d}"{m}/>'


def label(x, y, text, cls="el", anchor="middle"):
    return f'<text class="{cls}" x="{x}" y="{y}" text-anchor="{anchor}">{text}</text>'


GROUPS = [
    group("gb", 24, 10, 180, 390, "python", "Producers (host)"),
    group("gb", 704, 190, 520, 210, "spark", "Daily batch"),
    group("ga", 534, 420, 690, 210, "shield", "Quality"),
]

EDGES = [
    edge("M148 100 H250", "e"),
    label(199, 92, "OTLP", "el a"),
    edge("M148 280 H284 V174", "e"),
    label(216, 272, "OTLP", "el a"),
    edge("M318 100 H420", "e"),
    label(369, 92, "128 spans", "el a"),
    edge("M488 100 H590", "e"),
    label(539, 92, "otlp_spans", "el a"),
    edge("M658 100 H760", "e"),
    label(709, 92, "30 s flush", "el a"),
    edge("M828 100 H930", "e"),
    label(879, 92, "30 s pass", "el a"),
    edge("M998 100 H1100", "e"),
    label(1049, 92, "upsert", "el a"),
    edge("M624 174 V246"),
    label(634, 214, "payloads", "el", "start"),
    edge("M818 174 V246"),
    label(828, 214, "daily-inputs", "el", "start"),
    edge("M828 280 H930"),
    label(879, 272, "write"),
    edge("M998 280 H1100"),
    label(1049, 272, "read"),
    edge("M1134 246 V174"),
    label(1144, 214, "cost_daily", "el", "start"),
    edge("M114 354 V476"),
    label(124, 420, "messages", "el", "start"),
    edge("M612 354 V476"),
    label(620, 392, "sample", "el", "start"),
    edge("M148 510 H590"),
    label(369, 502, "judge"),
    edge("M1168 100 H1240 V410 H650", marker=False),
    *[edge(f"M{x} 410 V476", marker=False) for x in (650, 794, 964, 1134)],
    label(870, 438, "SQL: marts, ops, eval"),
]

NODES = [
    node(0, A, "python", "Replayer", "WildChat, 1,000x"),
    node(0, B, "python", "Live agent", "assistant, Haiku 5.5"),
    node(1, A, "otel", "OTel Collector", "redact, batch 128", "collector"),
    node(2, A, "rabbitmq", "RabbitMQ 4", "stream otlp_spans"),
    node(3, A, "python", "lander", "fenced ledger", "lander"),
    node(4, A, "lake", "Parquet lake", "hourly span files"),
    node(5, A, "python", "modeler", "30 s, close 3 min", "modeler"),
    node(6, A, "postgresql", "PostgreSQL 17", "mart, ops, ref, eval"),
    node(3, B, "lock", "Payload store", "restricted, 21 d"),
    node(4, B, "spark", "Spark daily", "Spark 4, on demand"),
    node(5, B, "lake", "Gold llm_calls", "Parquet, per call"),
    node(6, B, "python", "load-daily", "mart.cost_daily"),
    node(0, C, "claude", "Claude API", "agent and judge"),
    node(3, C, "python", "evals", "sample, judge, gate"),
    node(4, C, "python", "dqkit", "dq/checks, make dq"),
    node(5, C, "python", "monitor, obskit", "60 s, alerts", "monitor"),
    node(6, C, "grafana", "Grafana 12", "ltw-ai12 dashboard"),
]

EXTRA_CSS = """
.page { padding:24px; background:var(--color-paper); }
.canvas { width:__W__px; height:__H__px; }
svg.edges { width:__W__px; height:__H__px; }
.tile { position:relative; }
.tile img.dkr { position:absolute; right:-9px; bottom:-9px; width:22px; height:22px;
  background:#fff; border:1px solid var(--color-rule-2); border-radius:6px; padding:2px; }
.legend .sw { border-top:2px solid oklch(58% 0.20 256); }
.legend .sw.n { border-top-color:oklch(46% 0.015 255); }
.legend img { width:18px; height:18px; vertical-align:middle; margin-right:6px; }
""".replace("__W__", str(W)).replace("__H__", str(H))


def main(skill: Path, out: Path) -> None:
    tpl = (skill / "assets/template.html").read_text()
    head = tpl.split("<body>")[0].replace("<!-- TITLE -->", "AI-12 as-built stack")
    head = head.replace("</style>", EXTRA_CSS + "</style>")
    defs = re.search(r"<defs>.*?</defs>", tpl, re.S).group(0)
    body = f"""<body>
<div class="page">
  <header class="head">
    <div><div class="kicker">llm-telemetry-warehouse / as-built / 2026-12-14</div>
    <h1>LLM telemetry warehouse: as-built stack</h1></div>
    <p class="lede">Spans flow left to right in event time. Daily batch and quality checks
    run from the same files and marts.</p>
  </header>
  <div class="scroller"><div class="canvas">
    {"".join(GROUPS)}
    <svg class="edges" viewBox="0 0 {W} {H}" aria-hidden="true">{defs}{"".join(EDGES)}</svg>
    {"".join(NODES)}
  </div></div>
  <div class="legend">
    <span><span class="sw"></span>span path</span>
    <span><span class="sw n"></span>files, tables, SQL</span>
    <span><img src="%%ICON_docker%%" alt="">Docker Compose service</span>
    <span>host processes: replayer, live agent, evals, dqkit, load-daily</span>
  </div>
  <div class="foot">
    <span>sources: compose.yaml, collector/config.yaml, src/, spark/daily.py, grafana/</span>
    <span>icons: CNCF artwork / devicon / svgl / gilbarbara / Lucide</span>
  </div>
</div>
</body>
</html>
"""
    out.write_text(head + body)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
