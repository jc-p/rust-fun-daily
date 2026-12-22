import re
import json
import urllib.request
from datetime import datetime, timezone, timedelta

URL = "https://github.com/trending/rust?since=daily"

def fetch():
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        html = resp.read().decode("utf-8")

    # 粗提取：每个 repo 条目对应一个 <article>
    articles = re.findall(r'<article[^>]*>(.*?)</article>', html, re.S)
    repos = []
    for art in articles:
        # repo 名在 <h2> 里，形如 /owner/name
        m = re.search(r'href="/([^/"]+/[^/"]+)"', art)
        if not m:
            continue
        full_name = m.group(1)
        # 描述
        desc_m = re.search(r'<p[^>]*class="[^"]*col-9[^"]*"[^>]*>(.*?)</p>', art, re.S)
        desc = re.sub(r'<[^>]+>', '', desc_m.group(1)).strip() if desc_m else ""
        # stars today
        star_m = re.search(r'([\d,]+)\s*stars\s*today', art)
        stars_today = star_m.group(1).replace(",", "") if star_m else "0"
        repos.append({
            "full_name": full_name,
            "description": desc,
            "stars_today": int(stars_today),
        })

    repos.sort(key=lambda r: r["stars_today"], reverse=True)
    now = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")
    return {"fetched_at": now, "repos": repos[:30]}

if __name__ == "__main__":
    data = fetch()
    with open("data/rust-trending.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"写入 {len(data['repos'])} 个仓库")
