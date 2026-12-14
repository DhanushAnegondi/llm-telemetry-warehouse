"""Small SVG kit for the internal figures: flat pastel cards, numbered badges, rounded arrows."""

INK, MUTED, WHITE = "#2D3142", "#5F6675", "#FFFFFF"
FAM = {  # fill, stroke per component family
    "blue": ("#DCEBFA", "#6C9BC8"),
    "green": ("#DDF1E4", "#6AAE86"),
    "amber": ("#FCEFCB", "#C9A23A"),
    "lilac": ("#E9E2F7", "#9179C2"),
    "rose": ("#FADBD8", "#CC6F6A"),
    "peach": ("#FDE3D3", "#D68A5C"),
    "grey": ("#F1F2F4", "#A8AEB8"),
}
SANS = "Geist, Inter, 'DejaVu Sans', sans-serif"
MONO = "'JetBrains Mono', 'DejaVu Sans Mono', monospace"


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, size=15, weight=400, fill=INK, anchor="start", mono=False, halo=False):
    fam = MONO if mono else SANS
    h = (
        f' stroke="{WHITE}" stroke-width="5" paint-order="stroke" stroke-linejoin="round"'
        if halo
        else ""
    )
    lig = ' style="font-variant-ligatures:none"' if mono else ""
    return (
        f'<text x="{x}" y="{y}" font-family="{fam}" font-size="{size}" font-weight="{weight}" '
        f'fill="{fill}" text-anchor="{anchor}"{lig}{h}>{esc(s)}</text>'
    )


def rect(x, y, w, h, fam, dashed=False, sw=2):
    fill, stroke = FAM[fam]
    d = ' stroke-dasharray="7 5"' if dashed else ""
    return (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{fill}" '
        f'stroke="{stroke}" stroke-width="{sw}"{d}/>'
    )


def badge(cx, cy, s, fam="blue"):
    stroke = FAM[fam][1]
    return f'<circle cx="{cx}" cy="{cy}" r="16" fill="{stroke}"/>' + text(
        cx, cy + 6, s, 17, 700, WHITE, "middle"
    )


def card(x, y, w, h, fam, title, lines=(), mono=(), num=None, dashed=False, sans_size=15):
    out = [rect(x, y, w, h, fam, dashed)]
    tx = x + 20
    if num is not None:
        out.append(badge(x + 34, y + 34, str(num), fam))
        tx = x + 62
    out.append(text(tx, y + 40, title, 20, 700))
    ty = y + 78
    for ln in lines:
        out.append(text(x + 22, ty, ln, sans_size))
        ty += 24
    ty += 4
    for ln in mono:
        out.append(text(x + 22, ty, ln, 14, 500, MUTED, mono=True))
        ty += 22
    return "".join(out)


def path(points, r=10, dashed=False, color=MUTED, arrow=True, sw=2.2):
    """Polyline through points with rounded corners of radius r."""
    d = f"M{points[0][0]} {points[0][1]}"
    for i in range(1, len(points) - 1):
        (x0, y0), (x1, y1), (x2, y2) = points[i - 1], points[i], points[i + 1]

        def toward(ax, ay, bx, by):
            dx, dy = bx - ax, by - ay
            n = max(abs(dx), abs(dy)) or 1
            return ax + dx / n * min(r, n), ay + dy / n * min(r, n)

        sx, sy = toward(x1, y1, x0, y0)
        ex, ey = toward(x1, y1, x2, y2)
        d += f" L{sx:.1f} {sy:.1f} Q{x1} {y1} {ex:.1f} {ey:.1f}"
    d += f" L{points[-1][0]} {points[-1][1]}"
    da = ' stroke-dasharray="7 5"' if dashed else ""
    m = ' marker-end="url(#ah)"' if arrow else ""
    return (
        f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}" '
        f'stroke-linecap="round"{da}{m}/>'
    )


def svg(w, h, title, desc, body):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
        f'role="img" aria-labelledby="t d"><title id="t">{esc(title)}</title>'
        f'<desc id="d">{esc(desc)}</desc>'
        f'<defs><marker id="ah" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" '
        f'markerHeight="7" orient="auto"><path d="M0 0 L10 5 L0 10 z" fill="{MUTED}"/></marker>'
        "</defs>"
        f'<rect width="{w}" height="{h}" fill="{WHITE}"/>{body}</svg>'
    )


def heading(title, sub):
    return text(40, 50, title, 28, 700) + text(40, 80, sub, 16, 400, MUTED)
