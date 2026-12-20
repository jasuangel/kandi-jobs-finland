from __future__ import annotations

import ast
import datetime as dt
import email.utils
import hashlib
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
SOURCES_PATH = ROOT / "sources.json"
JOBS_PATH = ROOT / "jobs.json"

AREAS = [
    ("Uusimaa", ["uusimaa", "helsinki", "espoo", "vantaa", "kerava", "hus", "vake", "keusote", "länsi-uusimaa", "keski-uusimaa", "itä-uusimaa"]),
    ("Varsinais-Suomi", ["varsinais-suomi", "turku", "varha"]),
    ("Pirkanmaa", ["pirkanmaa", "tampere", "pirha"]),
    ("Pohjois-Pohjanmaa", ["pohjois-pohjanmaa", "oulu", "pohde"]),
    ("Pohjois-Savo", ["pohjois-savo", "kuopio", "pshyvinvointialue"]),
    ("Etelä-Karjala", ["etelä-karjala", "lappeenranta", "ekhva"]),
    ("Etelä-Pohjanmaa", ["etelä-pohjanmaa", "seinäjoki", "hyvaep"]),
    ("Etelä-Savo", ["etelä-savo", "mikkeli", "etelä-savon hyvinvointialue"]),
    ("Kainuu", ["kainuu", "kajaani", "kainuun hyvinvointialue"]),
    ("Kanta-Häme", ["kanta-häme", "hämeenlinna", "omahame"]),
    ("Keski-Pohjanmaa", ["keski-pohjanmaa", "kokkola", "soite"]),
    ("Keski-Suomi", ["keski-suomi", "jyväskylä", "hyvaks"]),
    ("Kymenlaakso", ["kymenlaakso", "kotka", "kouvola", "kymenhva"]),
    ("Lappi", ["lappi", "rovaniemi", "lapha"]),
    ("Pohjanmaa", ["pohjanmaa", "vaasa", "österbotten", "pohjanmaan hyvinvointialue"]),
    ("Pohjois-Karjala", ["pohjois-karjala", "joensuu", "siun sote", "siunsote"]),
    ("Päijät-Häme", ["päijät-häme", "lahti", "paijatha"]),
    ("Satakunta", ["satakunta", "pori", "satakunnan hyvinvointialue"]),
]

EXCLUDE_KEYWORDS = [
    "kätilö",
    "sairaanhoitaja",
    "lähihoitaja",
    "terveydenhoitaja",
    "bioanalyytikko",
    "röntgenhoitaja",
    "fysioterapeutti",
    "farmaseutti",
    "proviisori",
    "osastonsihteeri",
    "laitoshuoltaja",
    "välinehuoltaja",
    "ylilääkäri",
    "erikoislääkäri",
    "osastonylilääkäri",
    "apulaisylilääkäri",
    "johtajaylilääkäri",
]

INCLUDE_KEYWORDS = [
    "kandi",
    "amanuenssi",
    "lk3",
    "lk4",
    "lk5",
    "lääketieteen opiskelija",
    "lääketieteen kandidaatti",
    "erikoistuva lääkäri",
    "terveyskeskuslääkäri",
    "osastonlääkäri",
    "lääkäri",
]


def clean_text(val: Any) -> str:
    if isinstance(val, dict):
        for key in ("fi", "sv", "en"):
            v = val.get(key)
            if isinstance(v, str) and v.strip():
                return re.sub(r"\s+", " ", v).strip()
        for v in val.values():
            if isinstance(v, str) and v.strip():
                return re.sub(r"\s+", " ", v).strip()
        return ""

    text = str(val or "").strip()
    if text.startswith("{") and text.endswith("}"):
        try:
            parsed = ast.literal_eval(text)
            if isinstance(parsed, dict):
                return clean_text(parsed)
        except Exception:
            pass
    return re.sub(r"\s+", " ", text).strip()


def strip_html(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text or "")).strip()


def detect_area(text: str) -> str:
    low = text.lower()
    for area, keys in AREAS:
        if any(k in low for k in keys):
            return area
    return "Muu Suomi"


def detect_kind(text: str) -> str:
    low = text.lower()
    if "amanuens" in low:
        return "Amanuenssuuri"
    if "tutkimus" in low or "väitös" in low or "kohortti" in low:
        return "Tutkimus"
    if "osasto" in low:
        return "Osastotyö"
    if "lääkäri" in low or "sijai" in low or "kandi" in low:
        return "Lääkärin sijaisuus"
    return "Muu"


def detect_stage(text: str) -> str:
    low = text.lower()
    if "lk3" in low or "lk 3" in low:
        return "LK3–LK4"
    if "lk5" in low or "lk 5" in low or "erikoistuva" in low or "laillistettu" in low:
        return "LK5+"
    return "LK4–LK5"


def classify_fit(title: str, desc: str) -> str:
    t_low = title.lower()
    full = f"{title} {desc}".lower()
    strong_a = ["lk4", "lk5", "amanuens", "lääketieteen kandidaatti", "kandidaatin"]
    maybe_b = ["kandi", "lääketieteen opiskelija", "sijainen", "kesätyö", "tutkimusavustaja"]
    reject_c = ["erikoislääkäri", "ylilääkäri", "osastonylilääkäri", "vakituinen virka"]

    if any(k in t_low for k in reject_c) and not any(k in t_low for k in strong_a):
        return "C"
    if any(k in full for k in strong_a):
        return "A"
    if any(k in full for k in maybe_b):
        return "B"
    return "C"


def is_relevant(title: str) -> bool:
    low = title.lower()
    if any(bad in low for bad in EXCLUDE_KEYWORDS):
        return False
    return any(good in low for good in INCLUDE_KEYWORDS)


def fetch_text(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "KandiJobsFinlandBot/1.0 (+https://github.com)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        charset = resp.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="replace")


def parse_fi_date(raw: Any, fallback: str) -> str:
    s = clean_text(raw)
    if not s:
        return fallback
    parts = s.split(".")
    if len(parts) == 3 and len(parts[2]) == 4:
        return f"{parts[2]}-{parts[1].zfill(2)}-{parts[0].zfill(2)}"
    return s[:10]


def parse_rss_date(raw: str | None, fallback: str) -> str:
    s = (raw or "").strip()
    if not s:
        return fallback
    try:
        return email.utils.parsedate_to_datetime(s).date().isoformat()
    except Exception:
        return s[:10] if len(s) >= 10 else fallback


def parse_rss(xml_text: str, src: dict[str, Any]) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_text)
    today = dt.date.today().isoformat()
    default_deadline = (dt.date.today() + dt.timedelta(days=30)).isoformat()
    out: list[dict[str, Any]] = []

    for item in root.findall(".//item"):
        title = clean_text(item.findtext("title"))
        if not title or not is_relevant(title):
            continue
        link = clean_text(item.findtext("link")) or clean_text(src.get("url"))
        desc = strip_html(clean_text(item.findtext("description")))[:400]
        posted = parse_rss_date(item.findtext("pubDate"), today)
        employer = clean_text(src.get("name")) or "Tuntematon työnantaja"
        area = clean_text(src.get("area")) or detect_area(f"{title} {desc} {employer}")
        digest = hashlib.sha1(f"{src['id']}|{title}|{link}".encode("utf-8")).hexdigest()[:12]
        out.append({
            "id": f"src_{digest}",
            "title": title,
            "employer": employer,
            "source": src["id"],
            "area": area,
            "kind": detect_kind(f"{title} {desc}"),
            "stage": detect_stage(f"{title} {desc}"),
            "fit": classify_fit(title, desc),
            "posted": posted,
            "deadline": default_deadline,
            "url": link,
            "desc": desc or "Tarkista tarkemmat tiedot ilmoituksesta.",
            "isCustom": False,
            "isLive": True,
        })
    return out


def parse_oracle_ce(body: str, src: dict[str, Any]) -> list[dict[str, Any]]:
    data = json.loads(body)
    blocks = data.get("items", []) if isinstance(data, dict) else []
    today = dt.date.today().isoformat()
    default_deadline = (dt.date.today() + dt.timedelta(days=30)).isoformat()
    out: list[dict[str, Any]] = []

    for block in blocks:
        if not isinstance(block, dict):
            continue
        for req in block.get("requisitionList", []) or []:
            if not isinstance(req, dict):
                continue
            title = clean_text(req.get("Title") or req.get("title"))
            if not title or not is_relevant(title):
                continue
            req_id = clean_text(req.get("Id") or req.get("requisitionId"))
            loc = clean_text(req.get("PrimaryLocation")) or "HUS"
            posted = clean_text(req.get("PostedDate"))[:10] or today
            employer = clean_text(src.get("name")) or "HUS"
            url = (
                f"https://ejnv.fa.em2.oraclecloud.com/hcmUI/CandidateExperience/fi/sites/CX_1/job/{req_id}"
                if req_id else clean_text(src.get("url"))
            )
            digest = hashlib.sha1(f"{src['id']}|{req_id}|{title}".encode("utf-8")).hexdigest()[:12]
            out.append({
                "id": f"src_{digest}",
                "title": title,
                "employer": employer,
                "source": src["id"],
                "area": detect_area(f"{title} {loc} {employer}"),
                "kind": detect_kind(f"{title} {loc}"),
                "stage": detect_stage(f"{title} {loc}"),
                "fit": classify_fit(title, loc),
                "posted": posted,
                "deadline": default_deadline,
                "url": url,
                "desc": loc[:400],
                "isCustom": False,
                "isLive": True,
            })
    return out


def parse_kuntarekry(body: str, src: dict[str, Any]) -> list[dict[str, Any]]:
    data = json.loads(body)
    rows = data.get("jobs", []) if isinstance(data, dict) else []
    today = dt.date.today().isoformat()
    default_deadline = (dt.date.today() + dt.timedelta(days=30)).isoformat()
    out: list[dict[str, Any]] = []

    for row in rows:
        if not isinstance(row, dict):
            continue
        title = clean_text(row.get("title") or row.get("name"))
        if not title or not is_relevant(title):
            continue
        employer = clean_text(row.get("organisation") or row.get("organisation_title") or src.get("name")) or "Kuntarekry"
        region = clean_text(row.get("region"))
        desc = strip_html(clean_text(row.get("description")))[:400] or f"{employer} – {region}".strip(" –")
        raw_url = clean_text(row.get("url"))
        link = f"https://kuntarekry.fi{raw_url}" if raw_url.startswith("/") else (raw_url or clean_text(src.get("url")))
        posted = parse_fi_date(row.get("publication_date_start"), today)
        deadline = parse_fi_date(row.get("publication_end"), default_deadline)
        digest = hashlib.sha1(f"kr|{row.get('id', '')}|{title}|{employer}".encode("utf-8")).hexdigest()[:12]
        out.append({
            "id": f"src_{digest}",
            "title": title,
            "employer": employer,
            "source": src["id"],
            "area": region or detect_area(f"{title} {desc} {employer}"),
            "kind": detect_kind(f"{title} {desc}"),
            "stage": detect_stage(f"{title} {desc}"),
            "fit": classify_fit(title, desc),
            "posted": posted,
            "deadline": deadline,
            "url": link,
            "desc": desc,
            "isCustom": False,
            "isLive": True,
        })
    return out


def fetch_tyomarkkinatori(src: dict[str, Any]) -> list[dict[str, Any]]:
    feed_url = clean_text(src.get("feed_url"))
    queries = src.get("queries") if isinstance(src.get("queries"), list) else ["lääkäri"]
    max_pages = int(src.get("max_pages") or 3)
    page_size = int(src.get("page_size") or 30)
    today = dt.date.today().isoformat()
    default_deadline = (dt.date.today() + dt.timedelta(days=30)).isoformat()
    out: list[dict[str, Any]] = []

    for q in queries:
        for page in range(max_pages):
            payload = {
                "query": str(q),
                "filters": {},
                "paging": {"pageNumber": page, "pageSize": page_size},
                "sorting": "LATEST",
            }
            req = urllib.request.Request(
                feed_url,
                data=json.dumps(payload).encode("utf-8"),
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": "KandiJobsFinlandBot/1.0 (+https://github.com)",
                },
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))

            rows = data.get("content", []) if isinstance(data, dict) else []
            if not rows:
                break

            for row in rows:
                if not isinstance(row, dict):
                    continue
                title = clean_text(row.get("title") or row.get("jobTitle"))
                if not title or not is_relevant(title):
                    continue
                job_id = clean_text(row.get("id"))
                emp_raw = row.get("employer")
                employer = clean_text(emp_raw.get("name") if isinstance(emp_raw, dict) else emp_raw) or "Työmarkkinatori"
                desc = strip_html(clean_text(row.get("description") or row.get("snippet") or row.get("lead")))[:400]
                locs = row.get("locations") or []
                area = clean_text(locs[0].get("name") if isinstance(locs, list) and locs and isinstance(locs[0], dict) else "")
                link = (
                    clean_text(row.get("url") or row.get("applyUrl"))
                    or (f"https://tyomarkkinatori.fi/henkiloasiakkaat/avoimet-tyopaikat/{job_id}" if job_id else clean_text(src.get("url")))
                )
                posted = clean_text(row.get("publishedAt") or row.get("publicationDate"))[:10] or today
                deadline = clean_text(row.get("applicationEndDate") or row.get("lastApplicationDate"))[:10] or default_deadline
                digest = hashlib.sha1(f"tmt|{job_id}|{title}|{employer}".encode("utf-8")).hexdigest()[:12]
                out.append({
                    "id": f"src_{digest}",
                    "title": title,
                    "employer": employer,
                    "source": src["id"],
                    "area": area or detect_area(f"{title} {desc} {employer}"),
                    "kind": detect_kind(f"{title} {desc}"),
                    "stage": detect_stage(f"{title} {desc}"),
                    "fit": classify_fit(title, desc),
                    "posted": posted,
                    "deadline": deadline,
                    "url": link,
                    "desc": desc,
                    "isCustom": False,
                    "isLive": True,
                })

            last_page = data.get("lastPage")
            if isinstance(last_page, int) and page >= last_page:
                break
    return out


def load_custom_jobs() -> list[dict[str, Any]]:
    if not JOBS_PATH.exists():
        return []
    try:
        data = json.loads(JOBS_PATH.read_text(encoding="utf-8"))
        jobs = data.get("jobs", []) if isinstance(data, dict) else []
        return [j for j in jobs if isinstance(j, dict) and j.get("isCustom")]
    except Exception:
        return []


def main() -> None:
    sources_data = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
    sources = [s for s in sources_data.get("sources", []) if s.get("active")]
    today = dt.date.today().isoformat()

    collected: list[dict[str, Any]] = []
    errors: list[str] = []

    for src in sources:
        feed_url = clean_text(src.get("feed_url"))
        if not feed_url:
            continue
        feed_type = src.get("feed_type")
        try:
            if feed_type == "tyomarkkinatori_post":
                collected.extend(fetch_tyomarkkinatori(src))
            elif feed_type == "oracle_ce":
                collected.extend(parse_oracle_ce(fetch_text(feed_url), src))
            elif feed_type == "kuntarekry_json":
                collected.extend(parse_kuntarekry(fetch_text(feed_url), src))
            else:
                collected.extend(parse_rss(fetch_text(feed_url), src))
        except Exception as exc:
            errors.append(f"{src.get('id', 'unknown')}: {exc}")

    seen_ids: set[str] = set()
    seen_pairs: set[tuple[str, str]] = set()
    final_jobs: list[dict[str, Any]] = []

    for job in load_custom_jobs() + collected:
        jid = str(job.get("id") or "")
        deadline = str(job.get("deadline") or "")
        if not job.get("isCustom") and deadline and deadline < today:
            continue
        if jid in seen_ids:
            continue
        seen_ids.add(jid)

        if not job.get("isCustom"):
            pair = (job["title"].lower(), job["employer"].lower())
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
        final_jobs.append(job)

    payload = {
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "source_errors": errors,
        "jobs": final_jobs,
    }
    JOBS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved {len(final_jobs)} jobs (errors: {len(errors)})")


if __name__ == "__main__":
    main()
