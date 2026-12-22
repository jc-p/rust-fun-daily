import os
import re
import sys
import json
import time
import urllib.request
import urllib.parse
import urllib.error
from datetime import datetime, timezone, timedelta

from bs4 import BeautifulSoup

TRENDING_URL = "https://github.com/trending/rust?since=daily"
OUT_DIR = "data"
ARCHIVE_DIR = os.path.join(OUT_DIR, "archive")
JSON_PATH = os.path.join(OUT_DIR, "rust-trending.json")
MD_PATH = os.path.join(OUT_DIR, "rust-fun-daily.md")

# 模仿/替代型信号：命中后必须靠热度证明
IMITATION_PATTERNS = [
    r"\balternative\s+(?:to|for)\b",
    r"\bclone\b",
    r"\breplacement\s+for\b",
    r"\bdrop[- ]in\s+replacement\b",
    r"\breimplementation\b",
    r"\bport\s+of\b",
    r"\binspired\s+by\b",
    r"\bwrapper\s+for\b",
    r"\bgranola\b",
    r"\bstardock\s+fences\b",
    r"\bfences\s+alternative\b",
    r"\barc['’]?s?\s+sidebar\b",
    r"\bdia['’]?s?\s+polish\b",
]

# 新方向探索信号：(展示标签, 正则)
EXPLORATION_RULES = [
    (
        "新范式/实验",
        r"\b(from\s+scratch|experimental|research|novel|proof\s+of\s+concept|dsl|domain[- ]specific|"
        r"new\s+(?:paradigm|approach|model|protocol|language|os|engine))\b",
    ),
    (
        "游戏/引擎",
        r"\b(game|gamedev|game\s+engine|emulator|pixel|sprite|voxel|roguelike)\b",
    ),
    (
        "图形/渲染",
        r"\b(webgpu|wgpu|graphics|renderer|rendering|shader|raytrac\w*|vulkan|opengl|3d\s+engine)\b",
    ),
    ("终端/TUI", r"\b(tui|terminal\s+ui|console\s+app|neovim|shell)\b"),
    (
        "编译器/语言",
        r"\b(compiler|interpreter|parser|type\s+checker|bytecode|virtual\s+machine|programming\s+language)\b",
    ),
    (
        "系统/底层",
        r"\b(kernel|file\s+system|filesystem|hypervisor|driver|firmware|embedded|robotics|"
        r"protocol\s+stack|network\s+stack|database\s+engine)\b",
    ),
    (
        "创意/音视频",
        r"\b(creative\s+coding|synth(?:esizer)?|audio\s+engine|dsp|music|live\s+coding|generative\s+art)\b",
    ),
    ("WASM/模拟", r"\b(wasm|webassembly|simulator|simulation|physics\s+engine)\b"),
    ("新奇交互/桌面", r"\b(gpui|window\s+manager|spatial|e-ink|native\s+gui)\b"),
]

# 流水账 / 空泛包装信号
NEGATIVE_PATTERNS = [
    r"\bwrapper\b",
    r"\bboilerplate\b",
    r"\btemplate\b",
    r"\brevolutionary\b",
    r"\bnext[- ]gen\b",
    r"\bprompt\s+engineering\b",
    r"\ball[- ]in[- ]one\s+ai\b",
    r"\bai\s+slop\b",
]

# (来源标签, 查询模板, 条数)
SEARCH_QUERIES = [
    ("new-stars", "language:rust created:>{d90} stars:>30", 8),
    ("topic-game", "topic:game language:rust created:>{d120} stars:>15", 6),
    ("topic-emulator", "topic:emulator language:rust created:>{d180} stars:>15", 6),
    ("topic-compiler", "topic:compiler language:rust created:>{d180} stars:>15", 6),
    ("topic-graphics", "topic:graphics language:rust created:>{d120} stars:>15", 6),
    ("topic-tui", "topic:tui language:rust created:>{d120} stars:>15", 6),
    ("topic-embedded", "topic:embedded language:rust created:>{d180} stars:>15", 6),
    ("topic-wasm", "topic:wasm language:rust created:>{d120} stars:>15", 6),
    ("topic-audio", "topic:audio language:rust created:>{d180} stars:>10", 6),
    ("topic-creative-coding", "topic:creative-coding language:rust created:>{d180} stars:>10", 6),
]


def now_utc():
    return datetime.now(timezone.utc)


def days_ago_str(days: int) -> str:
    return (now_utc() - timedelta(days=days)).strftime("%Y-%m-%d")


def fetch_html(url: str) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; RustFunDaily/2.0)",
            "Accept": "text/html,application/xhtml+xml",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="replace")


def fetch_json(url: str):
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    headers = {
        "User-Agent": "RustFunDaily/2.0",
        "Accept": "application/vnd.github+json",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:300]
        print(f"GitHub API HTTP {e.code}: {body}", file=sys.stderr)
        return None
    except Exception as e:
        print(f"GitHub API 请求失败: {e}", file=sys.stderr)
        return None


def match_patterns(text: str, patterns):
    hits = []
    for p in patterns:
        if re.search(p, text, re.I):
            hits.append(p)
    return hits


def match_exploration(text: str):
    tags = []
    for label, pattern in EXPLORATION_RULES:
        if re.search(pattern, text, re.I):
            tags.append(label)
    return tags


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

        star_today_m = re.search(r"([\d,]+)\s+stars?\s+today", text)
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

        repos.append(
            {
                "full_name": full_name,
                "url": f"https://github.com/{full_name}",
                "description": description,
                "stars_today": stars_today,
                "total_stars": total_stars,
                "forks": forks,
                "created_at": None,
                "pushed_at": None,
                "topics": [],
                "sources": ["trending"],
                "from_trending": True,
            }
        )

    return repos


def fetch_search_repos():
    results = []
    query_templates = {
        "d90": days_ago_str(90),
        "d120": days_ago_str(120),
        "d180": days_ago_str(180),
    }

    for tag, tmpl, per_page in SEARCH_QUERIES:
        q = tmpl.format(**query_templates)
        params = urllib.parse.urlencode(
            {
                "q": q,
                "sort": "stars",
                "order": "desc",
                "per_page": per_page,
            }
        )
        url = f"https://api.github.com/search/repositories?{params}"

        data = fetch_json(url)
        if not data or "items" not in data:
            print(f"跳过搜索源 {tag}: 无有效返回", file=sys.stderr)
            continue

        for item in data["items"]:
            full_name = item.get("full_name")
            if not full_name:
                continue

            results.append(
                {
                    "full_name": full_name,
                    "url": item.get("html_url") or f"https://github.com/{full_name}",
                    "description": item.get("description") or "",
                    "stars_today": 0,
                    "total_stars": item.get("stargazers_count") or 0,
                    "forks": item.get("forks_count") or 0,
                    "created_at": item.get("created_at"),
                    "pushed_at": item.get("pushed_at"),
                    "topics": item.get("topics") or [],
                    "sources": [f"search:{tag}"],
                    "from_trending": False,
                }
            )

        time.sleep(1.5)

    return results


def merge_repos(repos):
    merged = {}
    for r in repos:
        key = r["full_name"].lower()
        if key not in merged:
            merged[key] = r
            continue

        cur = merged[key]
        for s in r.get("sources", []):
            if s not in cur["sources"]:
                cur["sources"].append(s)

        if r.get("from_trending"):
            cur["stars_today"] = r["stars_today"]
            cur["from_trending"] = True

        cur["total_stars"] = max(cur.get("total_stars", 0), r.get("total_stars", 0))
        cur["forks"] = max(cur.get("forks", 0), r.get("forks", 0))

        if not cur.get("description") and r.get("description"):
            cur["description"] = r["description"]
        if not cur.get("created_at") and r.get("created_at"):
            cur["created_at"] = r["created_at"]
        if not cur.get("pushed_at") and r.get("pushed_at"):
            cur["pushed_at"] = r["pushed_at"]
        if r.get("topics"):
            cur["topics"] = list({*cur.get("topics", []), *r["topics"]})

    return list(merged.values())


def calc_age_days(iso_str):
    if not iso_str:
        return None
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return max(0, (now_utc() - dt).days)
    except Exception:
        return None


def classify_and_filter(repos):
    kept = []

    for r in repos:
        text = " ".join(
            [
                r.get("full_name", ""),
                r.get("description", ""),
                " ".join(r.get("topics", [])),
            ]
        )

        imitation_hits = match_patterns(text, IMITATION_PATTERNS)
        exploration_tags = match_exploration(text)
        negative_hits = match_patterns(text, NEGATIVE_PATTERNS)

        age_days = calc_age_days(r.get("created_at"))
        push_age_days = calc_age_days(r.get("pushed_at"))

        stars_today = r.get("stars_today", 0) or 0
        total_stars = r.get("total_stars", 0) or 0
        from_trending = bool(r.get("from_trending"))

        is_imitation = bool(imitation_hits)
        is_exploration = bool(exploration_tags)
        is_noisy = bool(negative_hits) and not is_exploration

        tier = "filtered_out"
        keep = False

        # 非 Trending 的搜索候选，超过 180 天没 push 直接过滤
        stale_search = (
            (not from_trending)
            and push_age_days is not None
            and push_age_days > 180
        )

        if stale_search:
            tier = "filtered_out"

        elif is_imitation:
            # 模仿/替代：必须靠热度证明
            if from_trending:
                keep = stars_today >= 80 or (
                    total_stars >= 1500 and stars_today >= 30
                )
            else:
                keep = (
                    age_days is not None
                    and age_days <= 180
                    and total_stars >= 1500
                )
            tier = "mimic_hot" if keep else "filtered_out"

        elif is_noisy:
            tier = "filtered_out"

        elif is_exploration:
            # 新方向：低星也允许，重点看方向
            keep = (
                total_stars >= 20
                or stars_today >= 5
                or (age_days is not None and age_days <= 120)
            )
            tier = "new_direction" if keep else "filtered_out"

        else:
            # 常规项目：Trending 上必须当日够热；搜索来的必须是近期新项目
            if from_trending:
                keep = stars_today >= 50
            else:
                keep = (
                    age_days is not None
                    and age_days <= 180
                    and total_stars >= 500
                )
            tier = "hot_regular" if keep else "filtered_out"

        r["imitation_hits"] = imitation_hits
        r["exploration_tags"] = exploration_tags
        r["negative_hits"] = negative_hits
        r["is_imitation"] = is_imitation
        r["is_exploration"] = is_exploration
        r["age_days"] = age_days
        r["push_age_days"] = push_age_days
        r["tier"] = tier
        r["fun_score"] = len(exploration_tags) * 100 + (
            stars_today if from_trending else min(total_stars, 99)
        )

        if keep:
            kept.append(r)

    return kept


def sort_repos(repos):
    order = {"new_direction": 0, "mimic_hot": 1, "hot_regular": 2}

    def key(r):
        if r["tier"] == "new_direction":
            return (
                order[r["tier"]],
                -len(r.get("exploration_tags", [])),
                -(r.get("stars_today", 0)),
                -(r.get("total_stars", 0)),
            )
        return (
            order[r["tier"]],
            -(r.get("stars_today", 0)),
            -(r.get("total_stars", 0)),
            -len(r.get("exploration_tags", [])),
        )

    repos.sort(key=key)


def clean_cell(text: str) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ").strip()


def list_archive_files(exclude_date=None, limit=14):
    if not os.path.isdir(ARCHIVE_DIR):
        return []

    files = []
    for f in os.listdir(ARCHIVE_DIR):
        if f.endswith(".md") and f != "README.md":
            d = f[:-3]
            if exclude_date and d == exclude_date:
                continue
            files.append(f)

    files.sort(reverse=True)
    return files[:limit]


def render_section(title: str, repos, tier_key: str):
    items = [r for r in repos if r["tier"] == tier_key]
    if not items:
        return [f"## {title}", "", "_今日暂无符合条件的项目_", ""]

    lines = [
        f"## {title}",
        "",
        "| 排名 | 项目 | 今日新增 | 总 Star | 信号 / 类型 | 简介 |",
        "|---:|---|---:|---:|---|---|",
    ]

    for idx, r in enumerate(items, 1):
        stars_today = (
            f"+{r['stars_today']}" if r.get("from_trending") else "—"
        )

        if tier_key == "new_direction":
            signal = " / ".join(r.get("exploration_tags", [])) or "方向候选"
        elif tier_key == "mimic_hot":
            signal = "模仿/替代（高热保留）"
        else:
            signal = "常规热门"

        age_note = ""
        if r.get("age_days") is not None and r["age_days"] <= 180:
            age_note = f" · {r['age_days']} 天前创建"

        desc = clean_cell(r.get("description", "")) + age_note
        lines.append(
            f"| {idx} | [{r['full_name']}]({r['url']}) | {stars_today} | "
            f"{r.get('total_stars', 0)} | {signal} | {desc} |"
        )

    lines.append("")
    return lines


def render_markdown(
    data,
    archive_prefix="data/archive/",
    archive_index_link="data/archive/README.md",
    exclude_date=None,
):
    repos = data["repos"]
    counts = data["counts"]

    archive_files = list_archive_files(exclude_date=exclude_date, limit=14)
    archive_lines = ["## 📚 往期归档", ""]
    if archive_files:
        links = [f"[{f[:-3]}]({archive_prefix}{f})" for f in archive_files]
        archive_lines.append(" · ".join(links))
        archive_lines.append("")
        archive_lines.append(
            f"完整历史见 [往期归档索引]({archive_index_link})"
        )
    else:
        archive_lines.append("_暂无历史归档_")
    archive_lines.append("")

    lines = [
        f"# 🦀 Rust 好玩榜（{data['fetched_at']}）",
        "",
        *archive_lines,
        f"> 多源抓取：Trending + GitHub Search API · 今日保留 **{counts['total']}** 个候选"
        f"（新方向 {counts['new_direction']} / 高热模仿替代 {counts['mimic_hot']} / 常规热门 {counts['hot_regular']}）",
        "",
    ]

    lines += render_section(
        "🌱 新方向探索（低星可入，重点看方向）", repos, "new_direction"
    )
    lines += render_section(
        "🔥 高热模仿 / 替代（模仿品只看热度）", repos, "mimic_hot"
    )
    lines += render_section("📈 常规热门候选", repos, "hot_regular")

    lines += [
        "---",
        "",
        "筛选逻辑：模仿/替代型需高热才保留；编译器、模拟器、图形、DSL、嵌入式、音频等新方向允许低星进入候选；泛 AI 包装/模板流水账会被降权过滤。",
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

        # 兼容旧版没有 marker、直接追加过 "# 🦀 Rust 好玩榜" 的 README
        if start not in old and "# 🦀 Rust 好玩榜" in old:
            old = old.split("# 🦀 Rust 好玩榜", 1)[0].rstrip() + "\n\n"

        if start in old and end in old:
            new = re.sub(
                re.escape(start) + r".*?" + re.escape(end),
                lambda _: block,
                old,
                flags=re.S,
            )
            if not new.endswith("\n"):
                new += "\n"
        else:
            new = old.rstrip() + "\n\n" + block + "\n"
    else:
        new = "# Rust 好玩榜\n\n" + block + "\n"

    with open("README.md", "w", encoding="utf-8") as f:
        f.write(new)


def write_outputs(data):
    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(ARCHIVE_DIR, exist_ok=True)

    date_str = data["fetched_at"][:10]

    # 1. 最新快照
    with open(JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    md_latest = render_markdown(
        data,
        archive_prefix="archive/",
        archive_index_link="archive/README.md",
        exclude_date=date_str,
    )
    with open(MD_PATH, "w", encoding="utf-8") as f:
        f.write(md_latest)

    # 2. 当天归档
    md_archive = render_markdown(
        data,
        archive_prefix="",
        archive_index_link="README.md",
        exclude_date=date_str,
    )

    with open(os.path.join(ARCHIVE_DIR, f"{date_str}.md"), "w", encoding="utf-8") as f:
        f.write(md_archive)

    with open(os.path.join(ARCHIVE_DIR, f"{date_str}.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    # 3. 完整归档索引
    archive_md_files = sorted(
        [
            f
            for f in os.listdir(ARCHIVE_DIR)
            if f.endswith(".md") and f != "README.md"
        ],
        reverse=True,
    )

    index_lines = [
        "# Rust 好玩榜 · 往期归档",
        "",
        "| 日期 | Markdown | JSON |",
        "|---|---|---|",
    ]
    for f in archive_md_files:
        d = f[:-3]
        index_lines.append(f"| {d} | [{d}.md]({f}) | [{d}.json]({d}.json) |")

    with open(
        os.path.join(ARCHIVE_DIR, "README.md"), "w", encoding="utf-8"
    ) as f:
        f.write("\n".join(index_lines) + "\n")

    # 4. 根 README
    md_root = render_markdown(
        data,
        archive_prefix="data/archive/",
        archive_index_link="data/archive/README.md",
        exclude_date=date_str,
    )
    update_readme(md_root)


def main():
    try:
        print("抓取 GitHub Trending...")
        html = fetch_html(TRENDING_URL)
        trending = parse_trending(html)
        print(f"Trending 抓到 {len(trending)} 个")

        print("抓取 GitHub Search API 新方向候选...")
        searched = fetch_search_repos()
        print(f"Search 抓到 {len(searched)} 个")

        merged = merge_repos(trending + searched)
        kept = classify_and_filter(merged)
        sort_repos(kept)

        counts = {
            "new_direction": sum(
                1 for r in kept if r["tier"] == "new_direction"
            ),
            "mimic_hot": sum(1 for r in kept if r["tier"] == "mimic_hot"),
            "hot_regular": sum(1 for r in kept if r["tier"] == "hot_regular"),
            "total": len(kept),
        }

        now_cn = datetime.now(timezone(timedelta(hours=8))).strftime(
            "%Y-%m-%d %H:%M UTC+08:00"
        )

        data = {
            "fetched_at": now_cn,
            "source": {
                "trending": TRENDING_URL,
                "search": "GitHub Search API (language:rust, recent + topic filters)",
            },
            "counts": counts,
            "repos": kept[:80],
        }

        write_outputs(data)
        print(
            f"完成：保留 {counts['total']} 个 "
            f"（新方向 {counts['new_direction']} / 模仿替代 {counts['mimic_hot']} / 常规 {counts['hot_regular']}）"
        )
    except Exception as e:
        print(f"抓取失败: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
