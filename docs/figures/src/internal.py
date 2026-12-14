"""Write the five internal figures as SVG into the output directory (argv[1]).

Rules come from docs/design.md sections 6-10 and the code (telemetry.modeler, telemetry.lander,
evals.gate). Times and token counts marked "example" are arithmetic, not captured runs.
"""

import sys
from pathlib import Path

from kit import FAM, INK, MUTED, WHITE, badge, card, heading, path, rect, svg, text


def span_journey():
    b = [
        heading(
            "A span's journey: event time to mart rows",
            "One replayed WildChat turn, source traffic. Example values; rules are the modeler's.",
        )
    ]
    xs, y1, y2, w, h = (40, 430, 820), 100, 345, 340, 185
    cards = [
        (
            xs[0],
            y1,
            "blue",
            "Event time",
            ["Start and end are set by the", "producer. Replay: the turn time."],
            ["start = 2024-02-17T03:08:36Z"],
        ),
        (
            xs[1],
            y1,
            "blue",
            "Hour",
            ["UTC hour of the span start picks", "the file and later the mart hour."],
            ["event_date=2024-02-17/hour=03"],
        ),
        (
            xs[2],
            y1,
            "amber",
            "Watermark",
            ["W = max(wm_end_ns), per source,", "end clamped to landed_at + 300 s."],
            ["no now() in watermarks"],
        ),
        (
            xs[2],
            y2,
            "amber",
            "Close",
            [
                "Trace closes when",
                "W >= last_end + 180 s, or when the",
                "source is idle (end marker).",
            ],
            ["close_after = 3 min event time"],
        ),
        (
            xs[1],
            y2,
            "green",
            "Point-in-time price",
            ["Price row valid at call start, largest", "min_prompt_tokens <= input tokens."],
            ["(1200 x $1.50 + 414 x $2.00) / 1M", "= $0.002628 (gpt-3.5-turbo-0613)"],
        ),
        (
            xs[0],
            y2,
            "lilac",
            "Mart rows",
            [
                "mart.trace: one row per trace.",
                "mart.cost_hourly: touched hours",
                "rebuilt from closed traces.",
            ],
            ["hour 2024-02-17 03:00, traffic"],
        ),
    ]
    mid1, mid2 = y1 + h // 2, y2 + h // 2
    b += [
        path([(xs[0] + w, mid1), (xs[1], mid1)]),
        path([(xs[1] + w, mid1), (xs[2], mid1)]),
        path([(xs[2] + w // 2, y1 + h), (xs[2] + w // 2, y2)]),
        path([(xs[2], mid2), (xs[1] + w, mid2)]),
        path([(xs[1], mid2), (xs[0] + w, mid2)]),
    ]
    for n, (x, y, fam, t, ln, mo) in enumerate(cards, 1):
        n = {1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6}[n]
        b.append(card(x, y, w, h, fam, t, ln, mo, num=n))
    return svg(1200, 560, "A span's journey", "Six steps from event time to mart rows.", "".join(b))


def late_span():
    T0, PX = 170, 95  # x of 13:58:00, pixels per minute

    def x(m, s=0):  # minutes and seconds after 13:58
        return round(T0 + (m + s / 60) * PX)

    sub = "Live trace; the root span lands after the trace closed. Times are examples. "
    b = [
        heading("Trace close and late-span restatement", sub + "Boxes start when they land or run.")
    ]
    amber = FAM["amber"][1]
    b.append(f'<line x1="{T0}" y1="128" x2="{x(10)}" y2="128" stroke="{MUTED}" stroke-width="2"/>')
    for i in range(11):
        hh, mm = (13, 58 + i) if 58 + i < 60 else (14, 58 + i - 60)
        b.append(
            f'<line x1="{x(i)}" y1="122" x2="{x(i)}" y2="134" stroke="{MUTED}" stroke-width="2"/>'
        )
        b.append(text(x(i), 114, f"{hh}:{mm:02d}", 14, 400, MUTED, "middle", mono=True))
    b.append(
        f'<line x1="{x(2)}" y1="140" x2="{x(2)}" y2="500" stroke="{MUTED}" stroke-dasharray="3 5"/>'
    )
    b.append(text(x(2), 160, "hour 13 | hour 14", 14, 600, MUTED, "middle", mono=True, halo=True))
    for lab, y in (("Spans", 252), ("Files", 372), ("Modeler", 462)):
        b.append(text(40, y, lab, 16, 700, INK))
    bars = [
        ("invoke_agent (root, lands late)", x(1, 50), x(3, 12), 200, "rose", True),
        ("chat 1", x(2, 1), x(2, 30), 246, "blue", False),
        ("chat 2", x(2, 35), x(3, 10), 292, "blue", False),
    ]
    for t, x0, x1, y, fam, dashed in bars:
        b.append(rect(x0, y - 16, x1 - x0, 32, fam, dashed).replace('rx="12"', 'rx="6"'))
        b.append(text(x1 + 10, y + 5, t, 15, 500))
    le, cx = x(3, 10), x(6, 10)
    b.append(
        f'<line x1="{le}" y1="140" x2="{le}" y2="500" stroke="{amber}" stroke-dasharray="3 5"/>'
    )
    b.append(text(le + 8, 160, "last_end", 14, 600, MUTED, "start", mono=True, halo=True))
    b.append(f'<line x1="{cx}" y1="140" x2="{cx}" y2="500" stroke="{amber}" stroke-width="3"/>')
    b.append(path([(le + 4, 172), (cx - 4, 172)], color=amber))
    b.append(text(cx + 10, 177, "close: W >= last_end + 3 min", 14, 600, INK, mono=True))
    box = lambda x0, y0, w, fam, dashed, s: (  # noqa: E731
        rect(x0, y0, w, 40, fam, dashed).replace('rx="12"', 'rx="8"')
        + text(x0 + w // 2, y0 + 26, s, 15, 600, INK, "middle")
    )
    fa, fb, p1, p2 = x(3, 15), x(8), cx + 10, x(8, 40)
    b.append(box(fa, 340, 190, "green", False, "file A: chat 1, chat 2"))
    b.append(box(fb, 340, 150, "rose", True, "file B: root"))
    b.append(box(p1, 440, 180, "amber", False, "close: revision 1"))
    b.append(box(p2, 440, 190, "lilac", False, "restate: revision 2"))
    b.append(path([(fa + 95, 380), (fa + 95, 410), (p1 + 90, 410), (p1 + 90, 438)]))
    b.append(path([(fb + 75, 380), (fb + 75, 410), (p2 + 95, 410), (p2 + 95, 438)]))
    b.append(path([(p1 + 180, 462), (p2, 462)]))
    b.append(
        card(
            40,
            530,
            490,
            130,
            "amber",
            "mart.trace, revision 1",
            ["No root yet: hour 14, start 14:00:01.", "orphan_spans 2, n_calls 2."],
        )
    )
    b.append(
        card(
            670,
            530,
            490,
            130,
            "lilac",
            "mart.trace, revision 2",
            ["Root found: hour 13, start 13:59:50.", "orphan_spans 0; hours 14 and 13 rebuilt."],
        )
    )
    b.append(path([(530, 595), (670, 595)]))
    b.append(text(600, 584, "late span", 14, 600, MUTED, "middle", mono=True, halo=True))
    return svg(
        1200,
        690,
        "Trace close and late-span restatement",
        "Timeline: spans, three-minute close, a late root, revision 2.",
        "".join(b),
    )


def exactly_once():
    sub = "Offsets in the file name, a fenced ledger commit, then the ack. One lander instance."
    b = [heading("Exactly-once landing", sub)]
    xs, w, y, h = (40, 330, 620, 910), 250, 100, 230
    top = [
        (
            "blue",
            "Consume",
            ["Every delivery carries its", "offset in x-stream-offset."],
            ["from next_offset"],
        ),
        (
            "green",
            "Write files",
            ["One file per flush, kind,", "source and event hour."],
            ["otlp_spans-{first}-{last}", ".tmp, then os.replace"],
        ),
        (
            "amber",
            "Commit",
            [
                "One transaction: fenced insert",
                "in ops.stream_commit, then the",
                "ops.landing_file rows.",
            ],
            ["0 rows inserted: exit 4"],
        ),
        (
            "lilac",
            "Ack",
            ["Credit only, after the commit.", "Unacked offsets come again."],
            ["stream keeps 7 d"],
        ),
    ]
    for i, (fam, t, ln, mo) in enumerate(top):
        b.append(card(xs[i], y, w, h, fam, t, ln, mo, num=i + 1))
        if i:
            b.append(path([(xs[i - 1] + w, y + 115), (xs[i], y + 115)]))
    for letter, xx in zip("ABCD", xs, strict=True):
        b.append(badge(xx + w // 2, y + h, letter, "rose"))
    crash = [
        (
            "A",
            "Two instances",
            [
                "Session advisory lock: the",
                "second exits 4. A zombie fails",
                "the fence on its insert.",
            ],
            ["no double landing"],
        ),
        (
            "B",
            "Crash mid-write",
            [
                "Left: a .tmp file.",
                "Readers ignore it. Nothing was",
                "committed: offsets read again.",
            ],
            ["no loss"],
        ),
        (
            "C",
            "Crash pre-commit",
            [
                "Files are not in the manifest;",
                "readers use the manifest only.",
                "Offsets read again, new files.",
            ],
            ["no loss, no double"],
        ),
        (
            "D",
            "Crash pre-ack",
            [
                "Committed, not acked. The",
                "next run starts at next_offset;",
                "old redeliveries are skipped.",
            ],
            ["no loss, no double"],
        ),
    ]
    for i, (letter, t, ln, mo) in enumerate(crash):
        b.append(card(xs[i], 390, w, 200, "rose", t, ln, mo, num=letter))
    return svg(
        1200,
        620,
        "Exactly-once landing",
        "Offsets in file names, fenced commit, ack, and four crash points.",
        "".join(b),
    )


def eval_loop():
    sub = "Two tracks meet at the gate: the frozen dataset and the calibrated judge."
    b = [heading("The eval loop", sub)]
    xs, w, y1, h1 = (40, 330, 620, 910), 250, 100, 215
    row1 = [
        (
            "blue",
            "Sample",
            ["Strata: feature, model, turn", "depth, long output, flags."],
            ["floor 10 per stratum", "seed = dataset + version"],
        ),
        (
            "blue",
            "Redact",
            ["The shared email and phone", "patterns run once more."],
            ["leak scan must say 0"],
        ),
        (
            "green",
            "MinHash",
            ["Word 3-gram shingles of the", "user text; earliest item kept."],
            ["128 perms, LSH 0.8"],
        ),
        (
            "green",
            "Freeze version",
            [
                "Written once: items.parquet",
                "and manifest.json, then one",
                "eval.dataset_version row.",
            ],
            ["sha256, immutable v{n}"],
        ),
    ]
    for i, (fam, t, ln, mo) in enumerate(row1):
        b.append(card(xs[i], y1, w, h1, fam, t, ln, mo, num=i + 1))
        if i:
            b.append(path([(xs[i - 1] + w, y1 + 108), (xs[i], y1 + 108)]))
    y2, h2 = 380, 270
    b.append(
        card(
            40,
            y2,
            w,
            h2,
            "amber",
            "Judge F",
            ["Claude Sonnet 5.5 scores each", "response on 3 binary items."],
            ["F = sha256(model id,", "  prompt, rubric, params)", "model mismatch: exit 3"],
            num=5,
        )
    )
    b.append(
        card(
            330,
            y2,
            w,
            h2,
            "lilac",
            "Calibrate",
            ["300 HelpSteer2 rows; human", "label is attribute >= 3."],
            ["Cohen kappa per item", "95% bootstrap CI", "target kappa >= 0.7"],
            num=6,
        )
    )
    gx, gw = 620, 540
    b.append(
        card(
            gx,
            y2,
            gw,
            h2,
            "peach",
            "Gate, rule D-010",
            [
                "Dataset V runs with prompt v1 and v2, both",
                "judged by fingerprint F. Gated items:",
                "kappa >= 0.7 under F. Per item: delta =",
                "pass(v2) - pass(v1), paired bootstrap, 2,000",
                "resamples, 95% CI.",
            ],
            [],
            num=7,
        )
    )
    rx = gx + 22
    b.append(rect(rx, y2 + 192, 496, 64, "grey").replace('fill="#F1F2F4"', f'fill="{WHITE}"'))
    b.append(
        text(rx + 16, y2 + 218, "fail if a gated item has ci_high < 0", 15, 600, INK, mono=True)
    )
    b.append(
        text(rx + 16, y2 + 242, "and delta <= -0.03, or no item is gated", 15, 600, INK, mono=True)
    )
    b.append(path([(910 + w // 2, y1 + h1), (910 + w // 2, y2)]))
    b.append(text(1045, 352, "dataset V", 14, 600, MUTED, mono=True, halo=True))
    b.append(path([(40 + w, y2 + h2 // 2), (330, y2 + h2 // 2)]))
    b.append(path([(330 + w, y2 + h2 // 2), (gx, y2 + h2 // 2)]))
    return svg(
        1200,
        680,
        "The eval loop",
        "Dataset track and calibrated-judge track meet at gate rule D-010.",
        "".join(b),
    )


def reconcile():
    b = [
        heading(
            "Hourly vs daily: two paths, one pure core",
            "Both read the same span files and call telemetry.trace.build per trace.",
        )
    ]
    A, Bn = 130, 390  # lane centre lines

    def tile(x0, y0, w, fam, t, sub, tsz=18):
        cx = x0 + w // 2
        return (
            rect(x0, y0, w, 90, fam)
            + text(cx, y0 + 40, t, tsz, 700, INK, "middle")
            + text(cx, y0 + 66, sub, 14, 400, MUTED, "middle")
        )

    b.append(
        rect(40, 210, 170, 100, "green")
        + text(125, 252, "Span files", 18, 700, INK, "middle")
        + text(125, 278, "Parquet lake", 15, 400, MUTED, "middle")
    )
    b.append(
        text(290, 66, "Hourly path", 16, 700, MUTED) + text(290, 326, "Daily path", 16, 700, MUTED)
    )
    b.append(tile(290, 85, 190, "amber", "modeler", "pass every 30 s"))
    b.append(tile(290, 345, 190, "amber", "Spark daily", "per day, per trace"))
    b.append(path([(210, 240), (250, 240), (250, A), (290, A)]))
    b.append(path([(210, 280), (270, 280), (270, Bn), (290, Bn)]))
    b.append(rect(540, 60, 230, 400, "peach", sw=3))
    b.append(text(655, 200, "telemetry.trace.build", 16, 700, INK, "middle", mono=True))
    for i, ln in enumerate(
        [
            "pure function:",
            "dedup by lowest offset,",
            "root and orphans,",
            "leaf-only cost,",
            "point-in-time price",
        ]
    ):
        b.append(text(655, 240 + i * 24, ln, 15, 400, INK, "middle"))
    b.append(path([(480, A), (540, A)]) + path([(770, A), (820, A)]) + path([(480, Bn), (540, Bn)]))
    b.append(tile(820, 85, 130, "lilac", "mart.trace", "closed traces", 16))
    b.append(tile(990, 85, 170, "lilac", "mart.cost_hourly", "touched hours rebuilt", 16))
    b.append(path([(950, A), (990, A)]))
    b.append(path([(770, Bn), (820, Bn)]))
    b.append(tile(820, 345, 130, "green", "Gold", "llm_calls", 16))
    b.append(tile(990, 345, 170, "lilac", "mart.cost_daily", "via load-daily", 16))
    b.append(path([(950, Bn), (990, Bn)]))
    b.append(rect(990, 211, 170, 98, "rose", sw=3))
    b.append(text(1075, 242, "Parity check", 17, 700, INK, "middle"))
    b.append(text(1075, 264, "hourly_vs_daily", 14, 500, MUTED, "middle", mono=True))
    b.append(text(1075, 286, "sum of hourly rows", 14, 400, INK, "middle"))
    b.append(text(1075, 303, "= the daily row", 14, 400, INK, "middle"))
    b.append(path([(1075, 175), (1075, 209)]) + path([(1075, 345), (1075, 311)]))
    b.append(
        text(
            40,
            510,
            "trace_vs_gold: per trace, mart.trace cost equals the sum of the gold cost "
            "of its calls.",
            15,
            400,
            MUTED,
        )
    )
    body = b[0] + '<g transform="translate(0,40)">' + "".join(b[1:]) + "</g>"
    return svg(
        1200,
        580,
        "Hourly vs daily reconciliation",
        "Two paths over the same files share telemetry.trace.build and meet in a parity check.",
        body,
    )


FIGS = {
    "span-journey": span_journey,
    "late-span": late_span,
    "exactly-once": exactly_once,
    "eval-loop": eval_loop,
    "reconcile": reconcile,
}

if __name__ == "__main__":
    out = Path(sys.argv[1])
    for name, fn in FIGS.items():
        (out / f"{name}.svg").write_text(fn())
