"""LinkedIn carousel visuals (1080x1350) for FinGuard AML, from measured project results."""

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

OUT = Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)

INK, MUTED, LINE = "#0f172a", "#64748b", "#cbd5e1"
BLUE, RED, AMBER, GREEN, PURPLE, TEAL = (
    "#2563eb",
    "#dc2626",
    "#d97706",
    "#16a34a",
    "#7c3aed",
    "#0d9488",
)
BG = "#ffffff"
plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "text.color": INK,
        "axes.labelcolor": INK,
        "xtick.color": MUTED,
        "ytick.color": MUTED,
        "axes.edgecolor": LINE,
    }
)


def canvas():
    fig = plt.figure(figsize=(10.8, 13.5), dpi=100, facecolor=BG)
    return fig


def header(fig, kicker, title, subtitle=None):
    fig.text(0.07, 0.945, kicker.upper(), fontsize=15, color=BLUE, weight="bold")
    fig.text(0.07, 0.905, title, fontsize=30, weight="bold", va="top")
    if subtitle:
        fig.text(0.07, 0.808, subtitle, fontsize=16, color=MUTED, va="top", linespacing=1.5)


def footer(fig, page):
    fig.text(
        0.07, 0.03, "FinGuard AML  ·  github.com/chihebHS/finguard-aml", fontsize=12, color=MUTED
    )
    fig.text(0.93, 0.03, f"{page}/5", fontsize=12, color=MUTED, ha="right")


def box(ax, x, y, w, h, title, lines, color):
    ax.add_patch(
        FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0.008,rounding_size=0.018",
            fc=color + "14",
            ec=color,
            lw=2,
        )
    )
    ax.text(x + 0.02, y + h - 0.03, title, fontsize=15, weight="bold", color=color, va="top")
    ax.text(
        x + 0.02,
        y + h - 0.075,
        "\n".join(lines),
        fontsize=12.2,
        color=INK,
        va="top",
        linespacing=1.55,
    )


def arrow(ax, x1, y1, x2, y2):
    ax.annotate(
        "", xy=(x2, y2), xytext=(x1, y1), arrowprops=dict(arrowstyle="-|>", color=MUTED, lw=2)
    )


# 1. Cover / architecture -------------------------------------------------------------------
fig = canvas()
header(
    fig,
    "Portfolio project · data + ML + GenAI",
    "An end-to-end anti-money-\nlaundering platform",
    "From 5 million raw payments to explained alerts and\nLLM-drafted suspicious activity reports, deployed on Azure.",
)
ax = fig.add_axes([0.05, 0.08, 0.9, 0.68])
ax.axis("off")
ax.set_xlim(0, 1)
ax.set_ylim(0, 1)
box(
    ax,
    0.02,
    0.78,
    0.46,
    0.2,
    "1 · Ingestion",
    ["Batch CSV + Kafka stream", "Data contracts (ODCS), quarantine", "Idempotent, audited"],
    BLUE,
)
box(
    ax,
    0.52,
    0.78,
    0.46,
    0.2,
    "2 · Lakehouse",
    [
        "Delta Lake Bronze → Silver → Gold",
        "Reconciliation checks, Dagster",
        "OpenLineage lineage (Marquez)",
    ],
    TEAL,
)
box(
    ax,
    0.52,
    0.53,
    0.46,
    0.2,
    "3 · Machine learning",
    [
        "59 point-in-time graph features",
        "LightGBM vs scenario rules",
        "MLflow champion / challenger",
    ],
    PURPLE,
)
box(
    ax,
    0.02,
    0.53,
    0.46,
    0.2,
    "4 · Alerting",
    ["Daily 0.5 % alert budget", "SHAP reasons per alert, FastAPI", "PSI drift monitoring"],
    AMBER,
)
box(
    ax,
    0.02,
    0.28,
    0.46,
    0.2,
    "5 · GenAI SAR copilot",
    [
        "LangGraph + RAG, pseudonymised facts",
        "Validator: no invented amounts",
        "Golden-set LLM evaluation",
    ],
    RED,
)
box(
    ax,
    0.52,
    0.28,
    0.46,
    0.2,
    "6 · Cloud & MLOps",
    [
        "Terraform on Azure, managed identity",
        "GitHub Actions, OIDC, Trivy scans",
        "Budget guardrails: < 1 USD / demo",
    ],
    GREEN,
)
arrow(ax, 0.48, 0.88, 0.52, 0.88)
arrow(ax, 0.75, 0.78, 0.75, 0.73)
arrow(ax, 0.52, 0.63, 0.48, 0.63)
arrow(ax, 0.25, 0.53, 0.25, 0.48)
stats = [
    ("5.1 M", "payments processed"),
    ("74", "automated tests"),
    ("2.4×", "PR-AUC vs rules"),
    ("100 %", "LLM guardrails passed"),
]
for i, (v, l) in enumerate(stats):
    x = 0.02 + i * 0.245
    ax.text(x + 0.11, 0.13, v, fontsize=28, weight="bold", color=BLUE, ha="center")
    ax.text(x + 0.11, 0.07, l, fontsize=12, color=MUTED, ha="center")
footer(fig, 1)
fig.savefig(OUT / "1_architecture.png", facecolor=BG)
plt.close(fig)

# 2. Model vs rules ---------------------------------------------------------------------------
fig = canvas()
header(
    fig,
    "Results · test days never seen in training",
    "The model beats legacy\nscenario rules where it matters",
    "Analysts only review the top of the queue, so precision and\nrecall within a fixed alert budget are what count.",
)
ax = fig.add_axes([0.1, 0.42, 0.82, 0.32])
labels = ["PR-AUC", "Precision\n(top 0.1 % alerted)", "Recall\n(0.5 % budget per day)"]
model, rules = [0.343, 0.415, 0.546], [0.145, 0.114, 0.430]
xs = range(len(labels))
w = 0.36
b1 = ax.bar([x - w / 2 for x in xs], model, w, color=BLUE, label="LightGBM + graph features")
b2 = ax.bar([x + w / 2 for x in xs], rules, w, color=LINE, label="Scenario rules (baseline)")
for i, (m, r) in enumerate(zip(model, rules)):
    ax.text(
        i - w / 2,
        m + 0.012,
        f"{m:.1%}" if i else f"{m:.3f}",
        ha="center",
        fontsize=14,
        weight="bold",
        color=BLUE,
    )
    ax.text(
        i + w / 2, r + 0.012, f"{r:.1%}" if i else f"{r:.3f}", ha="center", fontsize=14, color=MUTED
    )
ax.set_xticks(list(xs))
ax.set_xticklabels(labels, fontsize=13, color=INK)
ax.set_ylim(0, 0.65)
ax.set_yticks([])
ax.spines[["top", "right", "left"]].set_visible(False)
ax.legend(frameon=False, fontsize=13, loc="upper left")
ax2 = fig.add_axes([0.32, 0.1, 0.6, 0.24])
typ = [
    "FAN-OUT",
    "FAN-IN",
    "CYCLE",
    "GATHER-SCATTER",
    "SCATTER-GATHER",
    "STACK",
    "BIPARTITE",
    "RANDOM",
]
rec = [0.89, 0.82, 0.82, 0.79, 0.78, 0.73, 0.66, 0.58]
ax2.barh(typ[::-1], rec[::-1], color=PURPLE)
for i, v in enumerate(rec[::-1]):
    ax2.text(v + 0.01, i, f"{v:.0%}", va="center", fontsize=12)
ax2.set_xlim(0, 1)
ax2.set_xticks([])
ax2.spines[["top", "right", "bottom"]].set_visible(False)
ax2.tick_params(axis="y", labelsize=12, colors=INK)
fig.text(0.07, 0.355, "Recall per laundering typology (0.5 % budget)", fontsize=16, weight="bold")
footer(fig, 2)
fig.savefig(OUT / "2_model_vs_rules.png", facecolor=BG)
plt.close(fig)

# 3. Drift story -----------------------------------------------------------------------------
fig = canvas()
header(
    fig,
    "Monitoring · a real finding",
    "Monitoring caught a drift\nthe model could not see",
    "On 9 Sept, 4.8 % of scores exceeded the reference 99.5th percentile\n(0.5 % expected) and alert precision fell to 7.8 %.",
)
days = ["09-02", "09-03", "09-04", "09-05", "09-06", "09-07", "09-08", "09-09", "09-10"]
tail = [0.43, 1.09, 0.94, 0.49, 0.44, 0.38, 0.35, 4.77, 0.75]
status = ["watch", "watch", "watch", "ok", "ok", "watch", "watch", "alert", "watch"]
col = {"ok": GREEN, "watch": AMBER, "alert": RED}
ax = fig.add_axes([0.1, 0.42, 0.82, 0.3])
ax.bar(days, tail, color=[col[s] for s in status])
ax.axhline(0.5, ls="--", color=MUTED)
ax.text(-0.4, 0.62, "expected 0.5 %", color=MUTED, fontsize=12)
ax.annotate(
    "weekly payments\nnever seen in training",
    xy=(7, 4.77),
    xytext=(3.4, 3.6),
    fontsize=14,
    color=RED,
    weight="bold",
    arrowprops=dict(arrowstyle="-|>", color=RED, lw=2),
)
ax.set_ylabel("% of scores above reference p99.5", fontsize=13)
ax.spines[["top", "right"]].set_visible(False)
ax.tick_params(labelsize=12)
steps = [
    ("Symptom", "A fixed threshold would have alerted 6.2 % of the day instead of 0.5 %."),
    (
        "Root cause",
        "64k benign weekly payments: senders last paid exactly 7 days earlier.\nThe training window (< 7 days) contained that gap only for laundering.",
    ),
    (
        "Fix in place",
        "Daily alert budget instead of a fixed threshold + daily PSI / tail monitoring.",
    ),
    ("Next model", "Train on several weeks, add a payment-regularity feature."),
]
y = 0.34
for t, d in steps:
    fig.text(0.08, y, t, fontsize=15, weight="bold", color=BLUE, va="top")
    fig.text(0.3, y, d, fontsize=13.5, va="top", linespacing=1.5)
    y -= 0.07 if "\n" not in d else 0.085
footer(fig, 3)
fig.savefig(OUT / "3_drift_story.png", facecolor=BG)
plt.close(fig)

# 4. Copilot evaluation ------------------------------------------------------------------------
fig = canvas()
header(
    fig,
    "GenAI · measured on a golden set (dev)",
    "An LLM copilot that drafts\nSARs, with guardrails",
    "Facts are pseudonymised before any LLM call. Every statement must cite\na fact; a deterministic validator rejects invented amounts.",
)
ax = fig.add_axes([0.1, 0.42, 0.82, 0.27])
metrics = ["Correct decision", "Laundering\nescalated", "Guardrails\npassed"]
template, v1, v2 = [0.625, 0.5625, 1.0], [0.375, 0.1875, 1.0], [0.708, 0.875, 1.0]
xs = range(3)
w = 0.26
for off, vals, c, lab in (
    (-w, template, LINE, "Template baseline"),
    (0, v1, AMBER, "LLM · prompt v1"),
    (w, v2, BLUE, "LLM · prompt v2"),
):
    bars = ax.bar([x + off for x in xs], vals, w, color=c, label=lab)
    for b in bars:
        ax.text(
            b.get_x() + b.get_width() / 2,
            b.get_height() + 0.015,
            f"{b.get_height():.0%}",
            ha="center",
            fontsize=12.5,
        )
ax.set_xticks(list(xs))
ax.set_xticklabels(metrics, fontsize=13, color=INK)
ax.set_ylim(0, 1.18)
ax.set_yticks([])
ax.spines[["top", "right", "left"]].set_visible(False)
ax.legend(frameon=False, fontsize=12.5, ncols=3, loc="upper center", bbox_to_anchor=(0.5, 1.16))
notes = [
    ("Prompt v1 failed", "Passed every guardrail but closed 6 of 16 laundering cases as benign."),
    (
        "Prompt v2",
        "Benign needs positive evidence. Confirmed on a holdout golden set\n(75 % correct decisions, 18/18 on completed drafts).",
    ),
    (
        "Stack",
        "LangGraph · RAG on a curated AML knowledge base\ngpt-oss-120b (Groq) · LLM judge · MLflow by prompt version",
    ),
    ("Cost", "≈ 0.001 USD and ≈ 20 s per draft. Always reviewed by a human."),
]
y = 0.35
for t, d in notes:
    fig.text(0.08, y, t, fontsize=15, weight="bold", color=BLUE, va="top")
    fig.text(0.3, y, d, fontsize=13.5, va="top", linespacing=1.5)
    y -= 0.085 if "\n" in d else 0.065
footer(fig, 4)
fig.savefig(OUT / "4_copilot_eval.png", facecolor=BG)
plt.close(fig)
print("written:", sorted(p.name for p in OUT.glob("*.png")))

# 5. Analyst console -------------------------------------------------------------------------
import matplotlib.image as mpimg

shots = OUT / "screens"
fig = canvas()
header(
    fig,
    "Product · analyst console",
    "From alert to SAR draft\nin one screen",
    "Next.js 16 front (server components, server actions) on the FastAPI\nservice deployed to Azure Container Apps. The API key never reaches the browser.",
)
panels = [
    (
        "web_dashboard.jpg",
        (142, 8, 782, 352),
        "Monitoring dashboard · score drift and alert precision",
    ),
    (
        "web_copilot.jpg",
        (152, 62, 782, 312),
        "SAR copilot · validated draft, every claim cites a fact [F1]…",
    ),
]
top = 0.735
for name, (x0, y0, x1, y1), caption in panels:
    img = mpimg.imread(shots / name)[y0:y1, x0:x1]
    h = 0.29
    w = min(0.86, h * 13.5 / 10.8 * (x1 - x0) / (y1 - y0))
    h = w * 10.8 / 13.5 * (y1 - y0) / (x1 - x0)
    fig.text(0.07, top - 0.005, caption, fontsize=14, weight="bold", color=INK, va="top")
    ax = fig.add_axes([0.5 - w / 2, top - 0.03 - h, w, h])
    ax.imshow(img)
    ax.set_xticks([])
    ax.set_yticks([])
    for sp in ax.spines.values():
        sp.set_edgecolor(LINE)
        sp.set_linewidth(1.5)
    top -= h + 0.065
footer(fig, 5)
fig.savefig(OUT / "5_console.png", facecolor=BG)
plt.close(fig)
print("slide 5 written")
