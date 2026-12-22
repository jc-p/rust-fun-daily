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

# (标签, 正则, 权重)
FUN_RULES = [
    ("游戏/引擎", r"\b(game|gamedev|game engine|emulator|pixel|sprite|voxel|minecraft|roguelike)\b", 3),
    ("图形/渲染", r"\b(webgpu|wgpu|graphics|renderer|shader|raytrac\w*|3d|opengl|vulkan|canvas)\b", 3),
    ("终端/TUI", r"\b(tui|terminal|console|shell|neovim|vim)\b", 2),
    ("桌面/系统", r"\b(desktop|gpui|gui|widget|file explorer|browser|fences|window manager|kernel)\b", 2),
    ("创意/音视频", r"\b(creative|music|synth|audio|video|voice|live coding|notepad)\b", 2),
    ("WASM/模拟", r"\b(wasm|webassembly|simulation|sandbox|virtual machine)\b", 2),
    ("AI/Agent", r"\b(ai|agent|llm|copilot|assistant)\b", 1),
]


def fetch_html(url: str) -> str:
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; RustFunDaily/1.0)",
        "Accept": "text/html,application/xhtml+xml",
    })
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="replace")


def match_tags(text: str):
    tags = []
    score = 0
    for label, pattern, weight in FUN_RULES:
        if re.search(pattern, text, re.I):
            tags.append(label)
            score += weight * 50
    return tags, score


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

        tags, tag_score = match_tags(f"{full_name} {description}")
        fun_score = tag_score + stars_today

        repos.append({
            "full_name": full_name,
            "url": f"https://github.com/{full_name}",
            "description": description,
            "stars_today": stars_today,
            "total_stars": total_stars,
            "forks": forks,
            "is_fun": bool(tags),
            "fun_tags": tags,
            "fun_score": fun_score,
        })

    if not repos:
        raise RuntimeError("Trending 页面解析结果为空，可能页面结构变化或被限流")

    repos.sort(key=lambda x: (x["fun_score"], x["stars_today"]), reverse=True)
    return repos


def render_markdown(data) -> str:
    lines = [
        f"# 🦀 Rust 好玩榜（{data['fetched_at']}）",
        "",
        f"> 数据源：{data['source']} · 今日共抓取 **{data['count']}** 个项目",
        "",
        "| 排名 | 项目 | 今日新增 | 总 Star | 好玩标签 | 简介 |",
        "|---:|---|---:|---:|---|---|",
    ]

    for idx, r in enumerate(data["repos"], 1):
        tags = " / ".join(r["fun_tags"]) if r["fun_tags"] else "—"
        desc = r["description"].replace("|", "\\|")
        lines.append(
            f"| {idx} | [{r['full_name']}]({r['url']}) | +{r['stars_today']} | "
            f"{r['total_stars']} | {tags} | {desc} |"
        )

    lines += [
        "",
        "---",
        "",
        "由 GitHub Actions 每天 UTC 02:00（北京时间 10:00）自动更新。",
    ]
    return "\n".join(lines) + "\n"


def update_readme(md_body: str):
    start = "<!-- RUST_FUN_START -->"
    end = "<!-- RUST_FUN_END -->"
    block = f"{start}\n\n{md_body}\n{end}"

    if os.path.exists("README.md"):
        old = open("README.md", encoding="utf-8").read()
        if start in old and end in old:
            new = re.sub(
                re.escape(start) + r".*?" + re.escape(end),
                lambda _: block,
                old,
                flags=re.S,
            )
        else:
            new = old.rstrip() + "\n\n" + block + "\n"
    else:
        new = "# Rust 好玩榜\n\n" + block + "\n"

    with open("README.md", "w", encoding="utf-8") as f:
        f.write(new)


def write_outputs(data):
    os.makedirs(OUT_DIR, exist_ok=True)

    with open(JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    md = render_markdown(data)
    with open(MD_PATH, "w", encoding="utf-8") as f:
        f.write(md)

    update_readme(md)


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
        print(f"成功写入 {len(data['repos'])} 个仓库 -> README.md, {MD_PATH}, {JSON_PATH}")
    except Exception as e:
        print(f"抓取失败: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
