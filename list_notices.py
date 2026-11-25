"""Discover IDs, not infer recruitment eligibility from titles alone."""
import argparse
import urllib.parse
from bs4 import BeautifulSoup
from pipeline import ROOT, CFG, fetch, save
import time

p = argparse.ArgumentParser()
p.add_argument("--pages", type=int, default=1)
args = p.parse_args()
if args.pages < 1:
    p.error("pages must be >= 1")
found, fingerprints, logs = {}, set(), []
for page in range(1, args.pages + 1):
    url = "https://www.gachon.ac.kr/bbs/kor/478/artclList.do?" + urllib.parse.urlencode({"page": page})
    data, final_url, _ = fetch(url)
    soup = BeautifulSoup(data, "html.parser")
    rows = soup.select("td.td-subject a[href*='artclView.do']")
    if not rows:
        raise SystemExit("Board links not found; inspect selectors")
    page_urls = [urllib.parse.urljoin(final_url, a["href"]) for a in rows]
    fingerprint = tuple(page_urls)
    if fingerprint in fingerprints:
        raise SystemExit("Repeated identical page: verify actual pagination before continuing")
    fingerprints.add(fingerprint)
    for a, article_url in zip(rows, page_urls):
        found.setdefault(article_url, {"url": article_url, "title": a.get_text(" ", strip=True),
                                       "first_seen_page": page})
    logs.append({"page": page, "url": final_url, "link_count": len(rows)})
    time.sleep(CFG["web_interval_seconds"])
save(ROOT / "notice_index.json", {"pages": logs, "notices": list(found.values())})
print(f"Discovered {len(found)} unique notices; titles are not final inclusion decisions")
