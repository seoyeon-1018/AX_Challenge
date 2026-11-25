"""Step 1 of EXPERIMENT_PLAN.md 4.2: list every notice on the scholarship board with its date.

Usage:
  .venv/bin/python code/extract/collect_population.py list            # all list pages -> evaluation/notice_population_all.csv
  .venv/bin/python code/extract/collect_population.py fetch [--since 2024.11.23]
        # notice HTML + attachments + inline images -> corpus/<article_id>/ (same layout as cases/, restartable)
  .venv/bin/python code/extract/collect_population.py text            # convert every source to text -> corpus/<id>/fulltext.txt + corpus_index.csv
Requests are spaced by config web_interval_seconds (1 s) and only go to allowed gachon hosts.
"""
import csv
import re
import sys
import time
import urllib.parse

from bs4 import BeautifulSoup

from pipeline import CFG, ROOT, digest, fetch, load, now, parse_notice, save

BOARD = "https://www.gachon.ac.kr/bbs/kor/478/artclList.do"
OUT = ROOT / "evaluation" / "notice_population_all.csv"


def list_pages():
    first, final, _ = fetch(BOARD + "?page=1")
    m = re.search(rb'_totPage">\s*(\d+)', first)
    if not m:
        raise SystemExit("Total page count not found; inspect the board HTML")
    total = int(m.group(1))
    rows, seen = [], set()
    for page in range(1, total + 1):
        data = first if page == 1 else fetch(f"{BOARD}?page={page}")[0]
        soup = BeautifulSoup(data, "html.parser")
        trs = soup.select("table tbody tr")
        if not trs:
            raise SystemExit(f"No rows on page {page}; inspect selectors")
        for tr in trs:
            a = tr.select_one("td.td-subject a[href*='artclView.do']")
            if a is None:
                continue
            url = urllib.parse.urljoin(final, a["href"])
            m_id = re.search(r"/(\d+)/artclView\.do", url)
            key = m_id.group(1) if m_id else url
            if key in seen:  # pinned notices repeat on every page
                continue
            seen.add(key)
            cell = lambda c: (tr.select_one(f"td.{c}").get_text(" ", strip=True) if tr.select_one(f"td.{c}") else "")
            files = re.search(r"(\d+)", cell("td-file"))
            rows.append({"article_id": key, "date": cell("td-date"), "title": " ".join(a.get_text(" ", strip=True).split()),
                         "writer": cell("td-write"), "pinned": cell("td-num") in ("일반공지", "공지"),
                         "attachments": int(files.group(1)) if files else 0, "views": cell("td-access"),
                         "page": page, "url": url})
        print(f"page {page}/{total}: {len(rows)} notices so far", flush=True)
        time.sleep(CFG["web_interval_seconds"])
    rows.sort(key=lambda r: r["date"], reverse=True)
    with OUT.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{OUT}: {len(rows)} notices")


CORPUS = ROOT / "corpus"


def recent(since):
    rows = list(csv.DictReader(OUT.open(encoding="utf-8-sig")))
    return [r for r in rows if r["date"] >= since]


def fetch_notices(since):
    """Snapshot each notice like pipeline.collect, but under corpus/ and skipping finished ones."""
    todo = recent(since)
    print(f"{len(todo)} notices since {since}", flush=True)
    for n, row in enumerate(todo, 1):
        case = CORPUS / row["article_id"]
        if (case / "manifest.json").exists() and load(case / "manifest.json").get("complete"):
            continue
        (case / "raw").mkdir(parents=True, exist_ok=True)
        try:
            raw, url, ctype = fetch(row["url"])
            (case / "raw" / "notice.html").write_bytes(raw)
            title, text, resources, links, meta = parse_notice(raw, url)
        except Exception as exc:
            save(case / "manifest.json", {"case_id": row["article_id"], "notice_url": row["url"], "complete": True,
                                          "error": str(exc), "sources": []})
            print(f"[{n}/{len(todo)}] {row['article_id']} FAILED: {exc}", flush=True)
            time.sleep(CFG["web_interval_seconds"])
            continue
        (case / "raw" / "body.txt").write_text(text, encoding="utf-8")
        manifest = {"case_id": row["article_id"], "notice_url": row["url"], "final_url": url, "title": title,
                    "list_date": row["date"], "collected_at": now(), "metadata": meta, "html_sha256": digest(raw),
                    "discovered_links": links,
                    "sources": [{"id": "R0001", "kind": "body", "title": title, "url": url, "status": "downloaded",
                                 "content_type": ctype, "local_path": "raw/body.txt", "sha256": digest(text.encode())}]}
        time.sleep(CFG["web_interval_seconds"])
        for item in resources:
            sid = f"R{len(manifest['sources']) + 1:04d}"
            rec = dict(item, id=sid, status="pending", fetched_at=now())
            try:
                data, final_url, content_type = fetch(item["url"])
                (case / "raw" / f"{sid}.bin").write_bytes(data)
                rec.update(status="downloaded", local_path=f"raw/{sid}.bin", final_url=final_url,
                           content_type=content_type, sha256=digest(data))
            except Exception as exc:
                rec.update(status="failed", error=str(exc))
            manifest["sources"].append(rec)
            time.sleep(CFG["web_interval_seconds"])
        manifest["complete"] = True
        save(case / "manifest.json", manifest)
        print(f"[{n}/{len(todo)}] {row['article_id']} {len(manifest['sources'])} sources", flush=True)


def build_text(since):
    """Full text per notice from every source (same readers as extract_v2), plus an index of what was readable."""
    from extract_v2 import load_sources
    index = []
    for n, row in enumerate(recent(since), 1):
        case = CORPUS / row["article_id"]
        if not (case / "manifest.json").exists():
            continue
        manifest = load(case / "manifest.json")
        rec = {"article_id": row["article_id"], "date": row["date"], "title": row["title"], "url": row["url"],
               "fetch_error": manifest.get("error", "")}
        if manifest.get("error"):
            index.append(rec)
            continue
        try:
            sources = load_sources(case, manifest)
        except Exception as exc:
            rec["fetch_error"] = f"text: {exc}"
            index.append(rec)
            continue
        parts = [f"[{s['id']} {s['title']}]\n{s['text']}" for s in sources if s["text"].strip()]
        (case / "fulltext.txt").write_text("\n\n".join(parts), encoding="utf-8")
        kinds = [s["kind"] or "failed" for s in sources]
        rec.update(sources=len(sources), body_chars=len(sources[0]["text"]) if sources else 0,
                   text_chars=sum(len(s["text"]) for s in sources),
                   pdf=sum(1 for s in sources if s["kind"] == "pdf"),
                   pdf_textless_pages=sum(1 for s in sources if s["kind"] == "pdf" and len(s["text"].strip()) < 80 * max(1, s["pdf_pages"])),
                   images=sum(len(s["images"]) for s in sources),
                   image_only_sources=sum(1 for s in sources if s["kind"] == "image"),
                   failed_sources=sum(1 for s in sources if s["status"] != "prepared"),
                   failed_detail="; ".join(f"{s['id']}:{s['error']}"[:120] for s in sources if s["status"] != "prepared"),
                   attachment_titles=" / ".join(s["title"] for s in sources[1:])[:300])
        index.append(rec)
        if n % 50 == 0:
            print(f"text {n}", flush=True)
    keys = list(dict.fromkeys(k for r in index for k in r))
    with (ROOT / "evaluation" / "corpus_index.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(index)
    print(f"corpus_index.csv: {len(index)} notices")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    since = sys.argv[sys.argv.index("--since") + 1] if "--since" in sys.argv else "2024.11.23"
    if cmd == "list":
        list_pages()
    elif cmd == "fetch":
        fetch_notices(since)
    elif cmd == "text":
        build_text(since)
    else:
        raise SystemExit("usage: collect_population.py list | fetch [--since YYYY.MM.DD] | text")
