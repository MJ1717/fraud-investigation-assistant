
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

import config
from src import data, split

LEGIT, PHISH = "#2a78d6", "#eb6834"
INK, INK_2, GRID = "#0b0b0b", "#52514e", "#e4e3df"
FIG_DIR = config.ROOT / "reports" / "figures"

plt.rcParams.update({
    "font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": INK_2,
    "xtick.color": INK_2, "ytick.color": INK_2, "axes.spines.top": False,
    "axes.spines.right": False, "axes.titlesize": 11, "axes.titleweight": "bold",
    "axes.titlecolor": INK, "figure.facecolor": "white",
})

pool, _test = data.load_track06()
train, valid = split.make_validation_split(pool)
split.check_split(train, valid, *split.default_columns())

# ---- Plot 1: class distribution -------------------------------------------
counts = train["is_phishing"].value_counts().sort_index()
n = len(train)
fig, ax = plt.subplots(figsize=(4.4, 2.7))
bars = ax.bar(["Legitimate", "Phishing"], counts.values, color=[LEGIT, PHISH], width=0.55)
for b, c in zip(bars, counts.values):
    ax.text(b.get_x() + b.get_width() / 2, c, f"{c:,}\n({c / n:.1%})",
            ha="center", va="bottom", fontsize=9, color=INK)
ax.set_ylim(0, counts.max() * 1.25)
ax.set_ylabel("Hostnames")
ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v / 1000:.0f}k"))
ax.grid(axis="y", color=GRID, linewidth=0.8)
ax.set_axisbelow(True)
ax.set_title(f"Class distribution (train, n = {n:,})", loc="left")
fig.tight_layout()
fig.savefig(FIG_DIR / "class_distribution.png", dpi=200)

# ---- Plot 2: how phishing hostnames differ ---------------------------------
h = train["hostname"]
length = h.str.len()
y = train["is_phishing"] == 1

fig, a1 = plt.subplots(figsize=(4.6, 2.8))
bins = np.arange(0, 61, 2)
for mask, color, label in [(~y, LEGIT, "Legitimate"), (y, PHISH, "Phishing")]:
    a1.hist(length[mask].clip(upper=60), bins=bins, density=True, histtype="step",
            linewidth=2, color=color, label=label)
a1.set_xlabel("Hostname length (characters, capped at 60)")
a1.set_ylabel("Share of class")
a1.set_title("Phishing hostnames run longer", loc="left")
a1.legend(frameon=False)
a1.grid(axis="y", color=GRID, linewidth=0.8)
a1.set_axisbelow(True)

fig.tight_layout()
fig.savefig(FIG_DIR / "hostname_patterns.png", dpi=200)

# ---- Numbers for the report ------------------------------------------------
print(f"train {len(train):,}  valid {len(valid):,}  test {len(_test):,}")
for name, part in [("train", train), ("valid", valid), ("test", _test)]:
    print(f"  {name}: {part['is_phishing'].mean():.2%} phishing")
print(f"median length: legit {length[~y].median():.0f}, phishing {length[y].median():.0f}")
