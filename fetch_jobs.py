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

DOCTOR_KANDI_KEYWORDS = [
    "kandi",
    "amanuenssi",
    "lk4",
    "lk5",
    "yliopisto-opiskelija",
    "lääketieteen opiskelija",
    "lääketieteen lisensiaatti",
    "erikoistuva lääkäri",
    "erikoislääkäri",
    "osastonlääkäri",
    "apulaisylilääkäri",
    "ylilääkäri",
    "terveyskeskuslääkäri",
    "lääkäri",
]


def _extract_localized_text(val: Any) -> str:
    if isinstance(val, dict):
        for lang in ("fi", "sv", "en"):
            txt = val.get(lang)
            if isinstance(txt, str) and txt.strip():
                return txt.strip()
        for txt in val.values():
            if isinstance(txt, str) and txt.strip():
                return txt.strip()
        return ""

    text = str(val or "").strip()
    if text.startswith("{") and text.endswith("}"):
        try:
            parsed = ast.literal_eval(text)
            if isinstance(parsed, dict):
                return _extract_localized_text(parsed)
        except Exception:
            pass
    return text


def detect_area(text: str) -> str:
    low = text.lower()
    for area, keywords in AREAS:
        if any(k in low for k in keywords):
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
    title_low = (title or "").lower()
    text = f"{title} {desc}".lower()
    strong_a = ["lk4", "lk5", "amanuens", "lääketieteen kandidaatti", "kandidaatin"]
    maybe_b = ["kandi", "lääketieteen opiskelija", "sijainen", "kesätyö", "tutkimusavustaja"]
    reject_c = ["erikoislääkäri", "ylilääkäri", "osastonylilääkäri", "vakituinen virka"]

    if any(k in title_low for k in reject_c) and not any(k in title_low for k in strong_a):
        return "C"
    if any(k in text for k in strong_a):
        return "A"
    if any(k in text for k in maybe_b):
        return "B"
    return "C"


def is_relevant_medical_job(title: str, desc: str = "") -> bool:
    title_low = (title or "").lower()
    if any(bad in title_low for bad in EXCLUDE_KEYWORDS):
        return False
    return any(good in title_low for good in DOCTOR_KANDI_KEYWORDS)


def fetch_url(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "KandiJobsFinlandBot/0.3 (+https://github.com)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        encoding = resp.headers.get_content_charset() or "utf-8"
        return raw.decode(encoding, errors="replace")


def fetch_tyomarkkinatori_page(
    feed_url: str,
    query: str = "lääkäri",
    page_number: int = 0,
    page_size: int = 30,
    timeout: int = 20,
) -> dict[str, Any]:
    payload = {
        "query": query,
        "filters": {},
        "paging": {"pageNumber": page_number, "pageSize": page_size},
        "sorting": "LATEST",
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        feed_url,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "KandiJobsFinlandBot/0.3 (+https://github.com)",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        encoding = resp.headers.get_content_charset() or "utf-8"
        return json.loads(raw.decode(encoding, errors="replace"))


def _parse_fi_date(raw: Any, fallback: str) -> str:
    val = str(raw or "").strip()
    if not val:
        return fallback
    parts = val.split(".")
    if len(parts) == 3:
        d, m, y = parts
        if len(y) == 4:
            return f"{y}-{m.zfill(2)}-{d.zfill(2)}"
    return val[:10]


def _parse_rss_date(raw: str | None, fallback: str) -> str:
    val = (raw or "").strip()
    if not val:
        return fallback
    try:
        parsed = email.utils.parsedate_to_datetime(val)
        return parsed.date().isoformat()
    except Exception:
        return val[:10] if len(val) >= 10 else fallback


def parse_rss_items(xml_text: str, source: dict[str, Any]) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_text)
    items: list[dict[str, Any]] = []
    today = dt.date.today().isoformat()
    default_deadline = (dt.date.today() + dt.timedelta(days=30)).isoformat()

    for item in root.findall(".//item"):
        title = _extract_localized_text(item.findtext("title"))
        link = (item.findtext("link") or source.get("url") or "").strip()
        desc_raw = _extract_localized_text(item.findtext("description"))
        desc = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", desc_raw)).strip()
        posted = _parse_rss_date(item.findtext("pubDate"), today)

        if not title or not is_relevant_medical_job(title, desc):
            continue

        combined = f"{title} {desc} {source.get('name', '')}"
        digest = hashlib.sha1(f"{source['id']}|{title}|{link}".encode("utf-8")).hexdigest()[:12]

        items.append(
            {
                "id": f"src_{digest}",
                "title": title,
                "employer": _extract_localized_text(source.get("name")) or "Tuntematon työnantaja",
                "source": source["id"],
                "area": detect_area(combined),
                "kind": detect_kind(combined),
                "stage": detect_stage(combined),
                "fit": classify_fit(title, desc),
                "posted": posted,
                "deadline": default_deadline,
                "url": link,
                "desc": desc[:400] or "Haettu syötteestä. Tarkista tarkemmat ehdot alkuperäisestä ilmoituksesta.",
                "isCustom": False,
                "isLive": True,
            }
        )
    return items


def parse_oracle_ce_items(body: str, source: dict[str, Any]) -> list[dict[str, Any]]:
    payload = json.loads(body)
    items_raw = payload.get("items", []) if isinstance(payload, dict) else []
    today = dt.date.today().isoformat()
    default_deadline = (dt.date.today() + dt.timedelta(days=30)).isoformat()
    results: list[dict[str, Any]] = []

    for block in items_raw:
        if not isinstance(block, dict):
            continue
        reqs = block.get("requisitionList", [])
        if not isinstance(reqs, list):
            continue

        for req in reqs:
            if not isinstance(req, dict):
                continue
            title = _extract_localized_text(req.get("Title") or req.get("title"))
            req_id = str(req.get("Id") or req.get("requisitionId") or "").strip()
            location = _extract_localized_text(req.get("PrimaryLocation"))
            posted = str(req.get("PostedDate") or today)[:10]
            desc = location or "HUS rekrytointiportaali (Oracle Cloud)"

            if not title or not is_relevant_medical_job(title, desc):
                continue

            url = (
                f"https://ejnv.fa.em2.oraclecloud.com/hcmUI/CandidateExperience/fi/sites/CX_1/job/{req_id}"
                if req_id
                else str(source.get("url") or "")
            )
            combined = f"{title} {desc} {source.get('name', '')}"
            digest = hashlib.sha1(f"{source['id']}|{req_id}|{title}".encode("utf-8")).hexdigest()[:12]

            results.append(
                {
                    "id": f"src_{digest}",
                    "title": title,
                    "employer": _extract_localized_text(source.get("name")) or "HUS Helsingin yliopistollinen sairaala",
                    "source": source["id"],
                    "area": detect_area(combined),
                    "kind": detect_kind(combined),
                    "stage": detect_stage(combined),
                    "fit": classify_fit(title, desc),
                    "posted": posted or today,
                    "deadline": default_deadline,
                    "url": url,
                    "desc": desc[:400],
                    "isCustom": False,
                    "isLive": True,
                }
            )
    return results


def parse_kuntarekry_json_items(body: str, source: dict[str, Any]) -> list[dict[str, Any]]:
    payload = json.loads(body)
    rows = payload.get("jobs", []) if isinstance(payload, dict) else []
    if not isinstance(rows, list):
        rows = []

    today = dt.date.today().isoformat()
    default_deadline = (dt.date.today() + dt.timedelta(days=30)).isoformat()
    results: list[dict[str, Any]] = []

    for row in rows:
        if not isinstance(row, dict):
            continue

        title = _extract_localized_text(row.get("title") or row.get("name"))
        employer = _extract_localized_text(
            row.get("organisation")
            or row.get("organisation_title")
            or source.get("name")
        )
        region = _extract_localized_text(row.get("region"))
        profession = _extract_localized_text(row.get("profession"))
        desc = _extract_localized_text(row.get("description"))

        raw_url = str(row.get("url") or "").strip()
        link = f"https://kuntarekry.fi{raw_url}" if raw_url.startswith("/") else (raw_url or str(source.get("url") or ""))

        posted = _parse_fi_date(row.get("publication_date_start"), today)
        deadline = _parse_fi_date(row.get("publication_end"), default_deadline)

        context_text = f"{desc} {employer} {region} {profession}"
        if not title or not is_relevant_medical_job(title, context_text):
            continue

        combined = f"{title} {context_text}"
        digest = hashlib.sha1(
            f"kuntarekry|{row.get('id', '')}|{title}|{employer}".encode("utf-8")
        ).hexdigest()[:12]

        emp_low = employer.lower()
        source_id = "hel" if "helsingin kaupunki" in emp_low or "helsinki" in emp_low else source["id"]

        results.append(
            {
                "id": f"src_{digest}",
                "title": title,
                "employer": employer or source.get("name", "Kuntarekry"),
                "source": source_id,
                "area": region or detect_area(combined),
                "kind": detect_kind(combined),
                "stage": detect_stage(combined),
                "fit": classify_fit(title, context_text),
                "posted": posted,
                "deadline": deadline,
                "url": link,
                "desc": (desc or f"{employer} – {region}".strip(" –"))[:400],
                "isCustom": False,
                "isLive": True,
            }
        )
    return results


def parse_tyomarkkinatori_items(payload: dict[str, Any], source: dict[str, Any]) -> list[dict[str, Any]]:
    rows = payload.get("content", []) if isinstance(payload, dict) else []
    if not isinstance(rows, list):
        rows = []

    today = dt.date.today().isoformat()
    default_deadline = (dt.date.today() + dt.timedelta(days=30)).isoformat()
    results: list[dict[str, Any]] = []

    for row in rows:
        if not isinstance(row, dict):
            continue

        job_id = str(row.get("id") or "").strip()
        title = _extract_localized_text(row.get("title") or row.get("jobTitle"))

        employer_obj = row.get("employer")
        if isinstance(employer_obj, dict):
            employer = _extract_localized_text(employer_obj.get("name"))
        else:
            employer = _extract_localized_text(employer_obj or row.get("businessName") or source.get("name"))

        desc_raw = _extract_localized_text(row.get("description") or row.get("snippet") or row.get("lead"))
        desc = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", desc_raw)).strip()

        area_raw = ""
        locs = row.get("locations") or row.get("municipalities") or []
        if isinstance(locs, list) and locs:
            first = locs[0]
            if isinstance(first, dict):
                area_raw = _extract_localized_text(first.get("name") or first.get("region"))
            else:
                area_raw = _extract_localized_text(first)

        context_text = f"{desc} {employer} {area_raw}"
        if not title or not is_relevant_medical_job(title, context_text):
            continue

        link = (
            str(row.get("url") or row.get("applyUrl") or "").strip()
            or (f"https://tyomarkkinatori.fi/henkiloasiakkaat/avoimet-tyopaikat/{job_id}" if job_id else str(source.get("url") or ""))
        )
        posted = str(row.get("publishedAt") or row.get("publicationDate") or today)[:10]
        deadline = str(row.get("applicationEndDate") or row.get("lastApplicationDate") or default_deadline)[:10]

        combined = f"{title} {context_text}"
        digest = hashlib.sha1(f"tmt|{job_id}|{title}|{employer}".encode("utf-8")).hexdigest()[:12]

        results.append(
            {
                "id": f"src_{digest}",
                "title": title,
                "employer": employer or source.get("name", "Työmarkkinatori"),
                "source": source["id"],
                "area": area_raw or detect_area(combined),
                "kind": detect_kind(combined),
                "stage": detect_stage(combined),
                "fit": classify_fit(title, context_text),
                "posted": posted or today,
                "deadline": deadline or default_deadline,
                "url": link,
                "desc": desc[:400],
                "isCustom": False,
                "isLive": True,
            }
        )
    return results


def load_existing_jobs() -> list[dict[str, Any]]:
    if not JOBS_PATH.exists():
        return []
    try:
        data = json.loads(JOBS_PATH.read_text(encoding="utf-8"))
        return data.get("jobs", []) if isinstance(data, dict) else []
    except Exception:
        return []


def main() -> None:
    sources_data = json.loads(SOURCES_PATH.read_text(encoding="utf-8"))
    sources = [s for s in sources_data.get("sources", []) if s.get("active")]
    today = dt.date.today().isoformat()

    existing = load_existing_jobs()
    kept_custom = [j for j in existing if j.get("isCustom")]
    collected: list[dict[str, Any]] = []
    errors: list[str] = []

    for src in sources:
        feed_url = (src.get("feed_url") or "").strip()
        if not feed_url:
            continue
        try:
            feed_type = src.get("feed_type")
            if feed_type == "tyomarkkinatori_post":
                queries = src.get("queries")
                if not isinstance(queries, list) or not queries:
                    queries = [str(src.get("query") or "lääkäri")]
                max_pages = int(src.get("max_pages") or 8)
                page_size = int(src.get("page_size") or 30)
                for q in queries:
                    for page in range(max_pages):
                        payload = fetch_tyomarkkinatori_page(
                            feed_url,
                            query=str(q),
                            page_number=page,
                            page_size=page_size,
                        )
                        collected.extend(parse_tyomarkkinatori_items(payload, src))
                        last_page = payload.get("lastPage")
                        if isinstance(last_page, int) and page >= last_page:
                            break
            elif feed_type == "oracle_ce":
                body = fetch_url(feed_url)
                collected.extend(parse_oracle_ce_items(body, src))
            elif feed_type == "kuntarekry_json":
                body = fetch_url(feed_url)
                collected.extend(parse_kuntarekry_json_items(body, src))
            elif feed_type == "json":
                body = fetch_url(feed_url)
                payload = json.loads(body)
                rows = payload if isinstance(payload, list) else payload.get("items", [])
                for row in rows:
                    title = _extract_localized_text(row.get("title"))
                    desc = _extract_localized_text(row.get("desc") or row.get("description"))
                    if not title or not is_relevant_medical_job(title, desc):
                        continue
                    link = str(row.get("url", src.get("url", ""))).strip()
                    digest = hashlib.sha1(f"{src['id']}|{title}|{link}".encode("utf-8")).hexdigest()[:12]
                    collected.append(
                        {
                            "id": f"src_{digest}",
                            "title": title,
                            "employer": _extract_localized_text(row.get("employer") or src.get("name")),
                            "source": src["id"],
                            "area": _extract_localized_text(row.get("area")) or detect_area(f"{title} {desc}"),
                            "kind": row.get("kind") or detect_kind(f"{title} {desc}"),
                            "stage": row.get("stage") or detect_stage(f"{title} {desc}"),
                            "fit": row.get("fit") or classify_fit(title, desc),
                            "posted": str(row.get("posted") or today),
                            "deadline": str(row.get("deadline") or (dt.date.today() + dt.timedelta(days=30)).isoformat()),
                            "url": link,
                            "desc": desc[:400],
                            "isCustom": False,
                            "isLive": True,
                        }
                    )
            else:
                body = fetch_url(feed_url)
                collected.extend(parse_rss_items(body, src))
        except Exception as exc:
            errors.append(f"{src['id']}: {exc}")

    # Deduplikointi (id + otsikko/työnantaja) ja vanhentuneiden ilmoitusten siivous
    by_id: dict[str, dict[str, Any]] = {}
    for job in kept_custom + collected:
        deadline = str(job.get("deadline") or "")
        if deadline and deadline < today and not job.get("isCustom"):
            continue
        by_id[job["id"]] = job

    seen_keys: set[tuple[str, str]] = set()
    final_jobs: list[dict[str, Any]] = []
    for job in by_id.values():
        if job.get("isCustom"):
            final_jobs.append(job)
            continue
        key = (
            str(job.get("title") or "").strip().lower(),
            str(job.get("employer") or "").strip().lower(),
        )
        if key in seen_keys:
            continue
        seen_keys.add(key)
        final_jobs.append(job)

    output = {
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "source_errors": errors,
        "jobs": final_jobs,
    }
    JOBS_PATH.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Tallennettu {len(output['jobs'])} ilmoitusta -> {JOBS_PATH.name} (virheitä: {len(errors)})")


if __name__ == "__main__":
    main()
