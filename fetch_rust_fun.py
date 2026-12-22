import os
import re
import json
import sys
import urllib.request
from datetime import datetime, timezone, timedelta

from bs4 import BeautifulSoup

URL = "https://github.com/trending/rust?since=daily"
OUT_DIR = "data"
JSON_PATH = os.path.join(OUT_DIR, "rust-trending.json")
MD_PATH = os.path.join(OUT_DIR, "rust-fun-daily.md")

FUN_KEYWORDS = [
    "game", "gamedev", "emulator", "tui", "terminal", "wasm", "webgpu",
    "graphics", "renderer", "engine", "pixel", "creative", "art", "music",
    "synth", "simulation", "toy", "experiment", "visual", "3d", "cli",
    "compiler", "os", "kernel", "bot", "ai", "raytracing", "shader"
]


def fetch_html(url: str) -> str:
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; RustFunDaily/1.0)",
        "Accept": "text/html,application/xhtml+xml",
    })
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="replace")


def parse_trending(html: str):
    soup = BeautifulSoup(html, "html.parser")
    repos = []

    for article in soup.select("article.Box-row"):
        link = article.select_one("h2 a")
        if not link or not link.get("href"):
            continue

        full_name = link["href"].strip("/")
        desc_el = article.select_one("p")
        description = desc_el.get_text(" ", strip=True) if desc_el else ""

        text = article.get_text(" ", strip=True)

        star_today_m = re.search(r"([\d,]+)\s+stars\s+today", text)
        stars_today = int(star_today_m.group(1).replace(",", "")) if star_today_m else 0

        total_stars = 0
        star_link = article.select_one('a[href$="/stargazers"]')
        if star_link:
            m = re.search(r"([\d,]+)", star_link.get_text(" ", strip=True))
            if m:
                total_stars = int(m.group(1).replace(",", ""))

        forks = 0
        fork_link = article.select_one('a[href$="/forks"]')
        if fork_link:
            m = re.search(r"([\d,]+)", fork_link.get_text(" ", strip=True))
            if m:
                forks = int(m.group(1).replace(",", ""))

        lower_text = f"{full_name} {description}".lower()
        reasons = [kw for kw in FUN_KEYWORDS if kw in lower_text]
        fun_score = len(reasons) * 100 + stars_today

        repos.append({
            "full_name": full_name,
            "url": f"https://github.com/{full_name}",
            "description": description,
            "stars_today": stars_today,
            "total_stars": total_stars,
            "forks": forks,
            "is_fun": bool(reasons),
            "fun_reasons": reasons,
            "fun_score": fun_score,
        })

    if not repos:
        raise RuntimeError("Trending 页面解析结果为空，可能是页面结构变了或被限流")

    repos.sort(key=lambda x: (x["fun_score"], x["stars_today"]), reverse=True)
    return repos


def write_outputs(data):
    os.makedirs(OUT_DIR, exist_ok=True)

    with open(JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    lines = [
        f"# Rust 好玩榜（{data['fetched_at']}）",
        "",
        "| 排名 | 项目 | 今日新增 | 总 Star | 好玩信号 | 简介 |",
        "|---:|---|---:|---:|---|---|",
    ]

    for idx, r in enumerate(data["repos"][:30], 1):
        reasons = ", ".join(r["fun_reasons"]) if r["fun_reasons"] else "-"
        desc = r["description"].replace("|", "\\|")
        lines.append(
            f"| {idx} | [{r['full_name']}]({r['url']}) | {r['stars_today']} | "
            f"{r['total_stars']} | {reasons} | {desc} |"
        )

    with open(MD_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main():
    try:
        html = fetch_html(URL)
        repos = parse_trending(html)
        now = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M %Z")
        data = {
            "fetched_at": now,
            "source": URL,
            "count": len(repos),
            "repos": repos[:50],
        }
        write_outputs(data)
        print(f"成功写入 {len(data['repos'])} 个仓库 -> {JSON_PATH}, {MD_PATH}")
    except Exception as e:
        print(f"抓取失败: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
