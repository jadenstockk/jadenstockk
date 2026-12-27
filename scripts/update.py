#!/usr/bin/env python3
"""Redraws the profile images from every repository I can access.

Run: python3 scripts/update.py   (needs git and a signed-in GitHub CLI)

Only totals end up in the images. Private repository names are never saved here.
"""
import argparse
import collections
import datetime as dt
import math
import pathlib
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

NAMES = {"jaden stock", "jadenstockk"}
OUT = pathlib.Path(__file__).resolve().parent.parent / "assets"
THEMES = {
    "dark": dict(fg="#f0f6fc", muted="#9198a1", quiet="#3d444d", accent="#4493f8", mid="#1f4f8f"),
    "light": dict(fg="#1f2328", muted="#59636e", quiet="#d1d9e0", accent="#0969da", mid="#80b8f5"),
}


def run(*cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def collect(cache):
    jq = ".[] | [.full_name, .visibility, .owner.type] | @tsv"
    url = "user/repos?per_page=100&affiliation=owner,collaborator,organization_member"
    repos = [line.split("\t") for line in run("gh", "api", "--paginate", url, "--jq", jq).splitlines()]

    def history(repo):
        path = cache / repo[0].replace("/", "_")
        if not path.exists():
            # Commits only: no files are downloaded
            run("git", "clone", "-q", "--bare", "--filter=tree:0", f"https://github.com/{repo[0]}.git", str(path))
        return repo, run("git", "-C", str(path), "log", "--branches", "--format=%H|%aI|%an").splitlines()

    commits, kinds = {}, collections.Counter()
    with ThreadPoolExecutor(8) as pool:
        for (_, visibility, owner), log in pool.map(history, repos):
            mine = [line.split("|", 2) for line in log if line.split("|", 2)[2].lower() in NAMES]
            if mine:
                kinds["public" if visibility == "public" else "company" if owner == "Organization" else "private"] += 1
            # Keyed by time, so copied or rewritten commits count once
            commits.update({stamp: sha for sha, stamp, _ in mine})
    return sorted(dt.date.fromisoformat(stamp[:10]) for stamp in commits), kinds


def draw(dates, kinds, theme, mobile):
    c = THEMES[theme]
    width, height = (400, 458) if mobile else (840, 372)
    step = 28 if mobile else 14
    start = dates[0]
    buckets = collections.Counter((d - start).days // step for d in dates)
    count = max(buckets) + 1
    pitch, mid, amp = width / count, (150 if mobile else 142), (42 if mobile else 54)
    peak = math.sqrt(max(buckets.values()))
    out = []

    def text(x, y, value, size, color, extra=""):
        out.append(f'<text x="{x:g}" y="{y:g}" font-size="{size}" fill="{color}" {extra}>{value}</text>')

    bold = 'font-weight="600" letter-spacing="-0.02em"'
    text(0, 32, "I build things for the web.", 28 if mobile else 34, c["fg"], bold)
    text(0, 58, "Full-stack developer and student in South Africa", 15 if mobile else 16, c["muted"])

    for i in range(count):
        # Square root scale, so quiet years stay visible next to busy ones
        half = max(1, amp * math.sqrt(buckets[i]) / peak)
        year = (start + dt.timedelta(days=i * step)).year
        color = c["quiet"] if not buckets[i] else c["accent"] if year == dates[-1].year else c["mid"]
        out.append(
            f'<rect class="b" style="animation-delay:{i / count * 1.1:.2f}s" x="{i * pitch:.2f}" y="{mid - half:.2f}" '
            f'width="{pitch * .58:.2f}" height="{half * 2:.2f}" rx="{pitch * .29:.2f}" fill="{color}"/>'
        )
    axis = mid + amp + 22
    for year in range(start.year + 1, dates[-1].year + 1):
        text((dt.date(year, 1, 1) - start).days / step * pitch, axis, year, 12, c["muted"])

    total = sum(kinds.values())
    years = (dates[-1] - start).days // 365
    stats = [
        (f"{len(dates):,}", "commits"),
        (f"{len(set(dates))}", "days with commits"),
        (f"{total}", "repositories"),
        (f"{years}", "years of building"),
    ]
    top = axis + 54
    for i, (number, label) in enumerate(stats):
        x, y = ((i % 2) * 200, top + (i // 2) * 68) if mobile else (i * 210, top)
        text(x, y, number, 30, c["fg"], bold)
        text(x, y + 22, label, 14, c["muted"])

    # One square per repository
    y = top + (68 if mobile else 0) + 48
    colors = {"public": c["accent"], "company": c["mid"], "private": c["quiet"]}
    order = [k for k in colors for _ in range(kinds[k])]
    per_row = math.ceil(total / 2) if mobile else total
    gap = (width - 9.5) / (per_row - 1)
    for i, kind in enumerate(order):
        out.append(f'<rect x="{i % per_row * gap:.2f}" y="{y + i // per_row * 13.5:.2f}" '
                   f'width="9.5" height="9.5" rx="2.5" fill="{colors[kind]}"/>')
    y += math.ceil(total / per_row) * 13.5 + 17
    x = 0
    for kind in colors:
        label = f"{kinds[kind]} {kind}"
        out.append(f'<circle cx="{x + 4}" cy="{y - 4:.2f}" r="4" fill="{colors[kind]}"/>')
        text(x + 14, y, label, 13, c["muted"])
        x += 92 if mobile else 100
    text(width, y, dates[-1].strftime("%b %Y"), 13, c["muted"], 'text-anchor="end"')

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        'font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',\'Noto Sans\',Helvetica,Arial,sans-serif">'
        "<style>.b{transform-box:fill-box;transform-origin:center;animation:g .6s cubic-bezier(.2,.8,.2,1) both}"
        "@keyframes g{from{transform:scaleY(.35)}}@media(prefers-reduced-motion:reduce){.b{animation:none}}</style>"
        + "".join(out) + "</svg>\n"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=pathlib.Path, help="folder of existing clones to reuse")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        dates, kinds = collect(args.cache or pathlib.Path(tmp))
    OUT.mkdir(exist_ok=True)
    for theme in THEMES:
        for mobile in (False, True):
            name = f"profile-{theme}{'-mobile' if mobile else ''}.svg"
            (OUT / name).write_text(draw(dates, kinds, theme, mobile))
    print(f"{len(dates):,} commits, {len(set(dates))} days, {dict(kinds)}")


if __name__ == "__main__":
    main()
