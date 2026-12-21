from __future__ import annotations

import datetime as dt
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
    "eläinlääkäri",
    "hammaslääkäri",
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


def is_relevant_medical_job(title: str, desc: str = "") -> bool:
    title_low = (title or "").lower()

    if any(bad in title_low for bad in EXCLUDE_KEYWORDS):
        return False

    return any(good in title_low for good in DOCTOR_KANDI_KEYWORDS)


def fetch_url(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "KandiJobsFinlandBot/0.2 (+https://github.com)"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        encoding = resp.headers.get_content_charset() or "utf-8"
        return raw.decode(encoding, errors="replace")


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


def parse_rss_items(xml_text: str, source: dict[str, Any]) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_text)
    items: list[dict[str, Any]] = []
    today = dt.date.today().isoformat()

    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or source.get("url") or "").strip()
        desc_raw = item.findtext("description") or ""
        desc = re.sub(r"<[^>]+>", " ", desc_raw)
        desc = re.sub(r"\s+", " ", desc).strip()

        if not title or not is_relevant_medical_job(title, desc):
            continue

        combined = f"{title} {desc} {source.get('name', '')}"
        digest = hashlib.sha1(f"{source['id']}|{title}|{link}".encode("utf-8")).hexdigest()[:12]

        items.append(
            {
                "id": f"src_{digest}",
                "title": title,
                "employer": source.get("name", "Tuntematon työnantaja"),
                "source": source["id"],
                "area": detect_area(combined),
                "kind": detect_kind(combined),
                "stage": detect_stage(combined),
                "fit": classify_fit(title, desc),
                "posted": today,
                "deadline": (dt.date.today() + dt.timedelta(days=30)).isoformat(),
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
            title = str(req.get("Title") or req.get("title") or "").strip()
            req_id = str(req.get("Id") or req.get("requisitionId") or "").strip()
            location = str(req.get("PrimaryLocation") or "").strip()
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
                    "employer": source.get("name", "HUS Helsingin yliopistollinen sairaala"),
                    "source": source["id"],
                    "area": detect_area(combined),
                    "kind": detect_kind(combined),
                    "stage": detect_stage(combined),
                    "fit": classify_fit(title, desc),
                    "posted": posted or today,
                    "deadline": (dt.date.today() + dt.timedelta(days=30)).isoformat(),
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

        title = str(row.get("title") or row.get("name") or "").strip()
        employer = str(
            row.get("organisation")
            or row.get("organisation_title")
            or source.get("name")
            or ""
        ).strip()
        region = str(row.get("region") or "").strip()
        profession = str(row.get("profession") or "").strip()
        desc = str(row.get("description") or "").strip()

        raw_url = str(row.get("url") or "").strip()
        if raw_url.startswith("/"):
            link = f"https://kuntarekry.fi{raw_url}"
        else:
            link = raw_url or str(source.get("url") or "")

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
            body = fetch_url(feed_url)
            if src.get("feed_type") == "oracle_ce":
                collected.extend(parse_oracle_ce_items(body, src))
            elif src.get("feed_type") == "kuntarekry_json":
                collected.extend(parse_kuntarekry_json_items(body, src))
            elif src.get("feed_type") == "json":
                payload = json.loads(body)
                rows = payload if isinstance(payload, list) else payload.get("items", [])
                for row in rows:
                    title = str(row.get("title", "")).strip()
                    desc = str(row.get("desc", row.get("description", ""))).strip()
                    if not title or not is_relevant_medical_job(title, desc):
                        continue
                    link = str(row.get("url", src.get("url", ""))).strip()
                    digest = hashlib.sha1(f"{src['id']}|{title}|{link}".encode("utf-8")).hexdigest()[:12]
                    collected.append(
                        {
                            "id": f"src_{digest}",
                            "title": title,
                            "employer": str(row.get("employer") or src.get("name")),
                            "source": src["id"],
                            "area": row.get("area") or detect_area(f"{title} {desc}"),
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
                collected.extend(parse_rss_items(body, src))
        except Exception as exc:
            errors.append(f"{src['id']}: {exc}")

    # Deduplikointi ja vanhentuneiden ilmoitusten siivous
    by_id: dict[str, dict[str, Any]] = {}
    for job in kept_custom + collected:
        deadline = str(job.get("deadline") or "")
        if deadline and deadline < today and not job.get("isCustom"):
            continue
        by_id[job["id"]] = job

    output = {
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "source_errors": errors,
        "jobs": list(by_id.values()),
    }
    JOBS_PATH.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Tallennettu {len(output['jobs'])} ilmoitusta -> {JOBS_PATH.name} (virheitä: {len(errors)})")


if __name__ == "__main__":
    main()
