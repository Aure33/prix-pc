"""Graphique joint au récap : totaux des configs et petits multiples par pièce (30 jours).

Palette : 3 premiers emplacements catégoriels du thème de référence (mode sombre),
validés tous-couples ; texte et axes en encres neutres, jamais à la couleur des séries."""
import io
from datetime import date, timedelta

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.dates import DateFormatter, DayLocator  # noqa: E402
from matplotlib.ticker import FuncFormatter, MaxNLocator  # noqa: E402
from matplotlib.transforms import offset_copy  # noqa: E402

SURFACE = "#1a1a19"
INK, INK_2, MUTED = "#ffffff", "#c3c2b7", "#898781"
GRID, AXIS = "#2c2c2a", "#383835"
SERIES = ["#3987e5", "#d95926", "#199e70"]  # bleu, orange, aqua (ordre fixe = ordre des configs)
DAYS = 30


def _euros(v, _pos=None):
    return f"{v:,.0f} €".replace(",", " ")


def _style(ax):
    ax.set_facecolor(SURFACE)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.tick_params(colors=MUTED, labelsize=9, length=0)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.yaxis.set_major_formatter(FuncFormatter(_euros))
    ax.yaxis.set_major_locator(MaxNLocator(4, integer=True))


def _window(series, today):
    start = (date.fromisoformat(today) - timedelta(days=DAYS - 1)).isoformat()
    pts = sorted((d, v) for d, v in series.items() if d >= start and v is not None)
    return [date.fromisoformat(d) for d, _ in pts], [v for _, v in pts]


def _spread(ys, gap):
    """Écarte verticalement des étiquettes de fin de ligne trop proches (ordre conservé)."""
    order = sorted(range(len(ys)), key=lambda i: ys[i])
    out = list(ys)
    for a, b in zip(order, order[1:]):
        if out[b] - out[a] < gap:
            out[b] = out[a] + gap
    return out


def _date_axis(ax, xs):
    span = (max(xs) - min(xs)).days
    ax.set_xlim(min(xs) - timedelta(hours=12), max(xs) + timedelta(hours=12))
    ax.xaxis.set_major_locator(DayLocator(interval=max(1, -(-(span + 1) // 5))))
    ax.xaxis.set_major_formatter(DateFormatter("%d/%m"))


def render(rep):
    """PNG (octets) ou None s'il n'y a pas encore 2 jours d'historique."""
    if rep["history_days"] < 2:
        return None
    today = rep["today"]
    parts = list(rep["parts"].values())
    cols = 4
    rows = -(-len(parts) // cols)
    fig = plt.figure(figsize=(12, 4.6 + 2.2 * rows), dpi=110, facecolor=SURFACE)
    grid = fig.add_gridspec(1 + rows, cols, height_ratios=[2.6] + [1] * rows, hspace=0.75, wspace=0.32)

    # totaux des configs + budget
    ax = fig.add_subplot(grid[0, :])
    _style(ax)
    ends = []
    all_x = []
    for i, b in enumerate(rep["builds"]):
        xs, ys = _window(b["series"], today)
        if not xs:
            continue
        all_x += xs
        color = SERIES[i % len(SERIES)]
        ax.plot(xs, ys, color=color, linewidth=2, label=b["title"], solid_capstyle="round")
        ax.plot(xs[-1], ys[-1], "o", markersize=8, color=color, markeredgecolor=SURFACE, markeredgewidth=2)
        ends.append((xs[-1], ys[-1], b["name"]))
    budget = rep["builds"][0]["budget"]
    ax.axhline(budget, color=MUTED, linewidth=1.2, linestyle=(0, (4, 3)))
    if all_x:
        _date_axis(ax, all_x)
        lo, hi = ax.get_ylim()
        lo, hi = min(lo, budget - 50), max(hi, budget + 50)
        ax.set_ylim(lo, hi)
        ax.text(max(all_x), budget, f"budget {_euros(budget)} ", color=MUTED, fontsize=9, va="bottom", ha="right")
        # étiquettes directes en fin de ligne, en encre neutre (la pastille porte la couleur)
        labels_y = _spread([y for _, y, _ in ends], (hi - lo) * 0.07)
        shifted = offset_copy(ax.transData, fig=fig, x=12, y=0, units="points")
        for (x, y, name), ly in zip(ends, labels_y):
            ax.text(x, ly, f"{name}  {_euros(y)}", transform=shifted, color=INK, fontsize=10,
                    va="center", clip_on=False)
    ax.set_title("Total des configs (30 jours)", color=INK, fontsize=13, loc="left", pad=28)
    leg = ax.legend(loc="lower left", bbox_to_anchor=(0, 1.0), ncol=3, frameon=False, fontsize=9.5,
                    handlelength=1.6, borderaxespad=0.2)
    for t in leg.get_texts():
        t.set_color(INK_2)

    # petits multiples : une pièce par case, son plus bas marqué
    for k, p in enumerate(parts):
        ax = fig.add_subplot(grid[1 + k // cols, k % cols])
        _style(ax)
        ax.tick_params(labelsize=8)
        xs, ys = _window(p["series"], today)
        title = f"{p['slot']} · {p['best']['product'] if p['best'] else p['label']}"
        ax.set_title(title if len(title) <= 30 else title[:29] + "…", color=INK_2, fontsize=9.5, loc="left")
        if not xs:
            continue
        ax.plot(xs, ys, color=SERIES[0], linewidth=2, solid_capstyle="round")
        i_low = min(range(len(ys)), key=lambda i: (ys[i], -i))
        ax.plot(xs[i_low], ys[i_low], "o", markersize=8, markerfacecolor=SURFACE,
                markeredgecolor=SERIES[0], markeredgewidth=2)
        ax.annotate(_euros(ys[-1]), (xs[-1], ys[-1]), xytext=(0, 7), textcoords="offset points",
                    color=INK, fontsize=8.5, ha="right")
        _date_axis(ax, xs)
        lo, hi = min(ys), max(ys)
        pad = max((hi - lo) * 0.25, hi * 0.02, 1)
        ax.set_ylim(lo - pad, hi + pad * 1.6)

    fig.text(0.01, 0.005, "○ = plus bas des 30 jours · prix = meilleure offre en stock du jour",
             color=MUTED, fontsize=8.5)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=SURFACE, bbox_inches="tight", pad_inches=0.25)
    plt.close(fig)
    return buf.getvalue()
