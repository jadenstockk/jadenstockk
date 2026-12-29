#!/usr/bin/env python3
"""Redraws the profile images from every repository I work on.

Runs daily in .github/workflows/stats.yml. To run it by hand, sign in to the
GitHub CLI and use: python3 scripts/update.py

Action logs are public, so this only ever prints totals, never repository names.
"""
import base64
import collections
import datetime as dt
import json
import math
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

ROOT = pathlib.Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
# Each account's repository list, and the secret holding a read-only token for it
SOURCES = {
    "user/repos?affiliation=owner": "STATS_TOKEN",
    "orgs/Puddle-South-Africa/repos?type=all": "STATS_TOKEN_PUDDLE",
    "orgs/Ticket-Brew/repos?type=all": "STATS_TOKEN_TICKET_BREW",
}
NAMES = {"jaden stock", "jadenstockk"}
THEMES = {
    "dark": dict(fg="#f0f6fc", muted="#9198a1", quiet="#3d444d", accent="#4493f8", mid="#1f4f8f"),
    "light": dict(fg="#1f2328", muted="#59636e", quiet="#d1d9e0", accent="#0969da", mid="#80b8f5"),
}


def token_for(secret):
    if os.environ.get("GITHUB_ACTIONS"):
        return os.environ[secret]
    return subprocess.run(["gh", "auth", "token"], check=True, capture_output=True, text=True).stdout.strip()


def list_repos(path, token):
    repos, page = [], 1
    while True:
        request = urllib.request.Request(
            f"https://api.github.com/{path}&per_page=100&page={page}",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            batch = json.load(response)
        repos += [(r["full_name"], r["visibility"], r["owner"]["type"], token) for r in batch]
        if len(batch) < 100:
            return repos
        page += 1


def history(index, repo, folder):
    name, _, _, token = repo
    path = str(folder / str(index))
    login = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    env = os.environ | {
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
        "GIT_CONFIG_VALUE_0": f"Authorization: Basic {login}",
    }
    # Commits only: no files are downloaded
    for command in (
        ["git", "clone", "-q", "--bare", "--filter=tree:0", f"https://github.com/{name}.git", path],
        ["git", "-C", path, "log", "--branches", "--format=%aI|%an"],
    ):
        result = subprocess.run(command, capture_output=True, text=True, env=env, timeout=300)
        if result.returncode:
            raise RuntimeError("a repository could not be read")
    return result.stdout.splitlines()


def collect():
    repos = []
    for path, secret in SOURCES.items():
        try:
            found = list_repos(path, token_for(secret))
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"GitHub rejected {secret} ({error.code}), so it may have expired") from None
        if all(visibility == "public" for _, visibility, _, _ in found):
            raise RuntimeError(f"{secret} cannot see any private repositories")
        repos += found

    commits, kinds = set(), collections.Counter()
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(8) as pool:
        logs = pool.map(lambda item: history(*item, pathlib.Path(tmp)), enumerate(repos))
        for (_, visibility, owner, _), log in zip(repos, logs):
            mine = {stamp for stamp, author in (line.split("|", 1) for line in log) if author.lower() in NAMES}
            if mine:
                kinds["public" if visibility == "public" else "company" if owner == "Organization" else "private"] += 1
            # Keyed by time, so copied or rewritten commits count once
            commits |= mine
    return sorted(dt.date.fromisoformat(stamp[:10]) for stamp in commits), kinds


def draw(dates, kinds, theme, mobile):
    c = THEMES[theme]
    width, height = (400, 336) if mobile else (840, 278)
    step = 28 if mobile else 14
    start = dates[0]
    buckets = collections.Counter((d - start).days // step for d in dates)
    count = max(buckets) + 1
    pitch, mid, amp = width / count, (104 if mobile else 102), (28 if mobile else 34)
    peak = math.sqrt(max(buckets.values()))
    out = []

    def text(x, y, value, size, color, extra=""):
        space = f" {extra}" if extra else ""
        out.append(f'<text x="{x:g}" y="{y:g}" font-size="{size}" fill="{color}"{space}>{value}</text>')

    bold = 'font-weight="600" letter-spacing="-0.02em"'
    text(0, 25, "I build things for the web.", 21 if mobile else 25, c["fg"], bold)
    subtitle = (
        "Full-stack developer &amp; CS student at Stellenbosch"
        if mobile
        else "Full-stack developer and Computer Science student at Stellenbosch University"
    )
    text(0, 46, subtitle, 13 if mobile else 14.5, c["muted"])

    for i in range(count):
        # Square root scale, so quiet years stay visible next to busy ones
        half = max(1, amp * math.sqrt(buckets[i]) / peak)
        year = (start + dt.timedelta(days=i * step)).year
        color = c["quiet"] if not buckets[i] else c["accent"] if year == dates[-1].year else c["mid"]
        out.append(
            f'<rect class="b" style="animation-delay:{i / count * 0.9:.2f}s" x="{i * pitch:.2f}" y="{mid - half:.2f}" '
            f'width="{pitch * .58:.2f}" height="{half * 2:.2f}" rx="{pitch * .29:.2f}" fill="{color}"/>'
        )
    axis = mid + amp + 19
    for year in range(start.year + 1, dates[-1].year + 1):
        text((dt.date(year, 1, 1) - start).days / step * pitch, axis, year, 11.5, c["muted"])

    total = sum(kinds.values())
    years = (dates[-1] - start).days // 365
    stats = [
        (f"{len(dates):,}", "commits"),
        (f"{len(set(dates))}", "days with commits"),
        (f"{total}", "repositories"),
        (f"{years}", "years of building"),
    ]
    top = axis + 42
    for i, (number, label) in enumerate(stats):
        x, y = ((i % 2) * 200, top + (i // 2) * 56) if mobile else (i * 210, top)
        text(x, y, number, 23, c["fg"], bold)
        text(x, y + 18, label, 12.5, c["muted"])

    # One square per repository
    y = top + (56 if mobile else 0) + 38
    colors = {"public": c["accent"], "company": c["mid"], "private": c["quiet"]}
    order = [k for k in colors for _ in range(kinds[k])]
    per_row = math.ceil(total / 2) if mobile else total
    gap = (width - 8.5) / (per_row - 1)
    for i, kind in enumerate(order):
        out.append(
            f'<rect x="{i % per_row * gap:.2f}" y="{y + i // per_row * 12:.2f}" '
            f'width="8.5" height="8.5" rx="2.2" fill="{colors[kind]}"/>'
        )
    y += math.ceil(total / per_row) * 12 + 15
    x = 0
    for kind in colors:
        label = f"{kinds[kind]} {kind}"
        out.append(f'<circle cx="{x + 3.5}" cy="{y - 3.8:.2f}" r="3.5" fill="{colors[kind]}"/>')
        text(x + 12, y, label, 12, c["muted"])
        x += 88 if mobile else 96
    text(width, y, dates[-1].strftime("%b %Y"), 12, c["muted"], 'text-anchor="end"')

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        'font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',\'Noto Sans\',Helvetica,Arial,sans-serif">'
        "<style>@media(prefers-reduced-motion:no-preference){"
        ".b{transform-box:fill-box;transform-origin:center;animation:g .6s cubic-bezier(.2,.8,.2,1) both}}"
        "@keyframes g{from{transform:scaleY(.35)}}</style>"
        + "".join(out) + "</svg>\n"
    )


def main():
    dates, kinds = collect()
    summary = (
        f"{len(dates):,} commits on {len(set(dates))} days across {sum(kinds.values())} repositories since "
        f"{dates[0].year}: {kinds['public']} public, {kinds['company']} company and {kinds['private']} private."
    )
    readme = README.read_text()
    pattern = r"([\d,]+) commits on .*? private\."
    previous = int(re.search(pattern, readme)[1].replace(",", ""))
    if len(dates) < previous * 0.9:
        raise RuntimeError(f"commits fell from {previous:,} to {len(dates):,}, so nothing was changed")

    README.write_text(re.sub(pattern, summary, readme, count=1))
    for theme in THEMES:
        for mobile in (False, True):
            name = f"profile-{theme}{'-mobile' if mobile else ''}.svg"
            (ROOT / "assets" / name).write_text(draw(dates, kinds, theme, mobile))
    print(summary)


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as error:
        sys.exit(f"Stats not updated: {error}")
    except Exception as error:
        # Details could include private names, so only the type is shown
        sys.exit(f"Stats not updated: {type(error).__name__}")
