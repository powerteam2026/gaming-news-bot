import html
import json
import os
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

# შენი ვებჰუკი ჩაშენებულია
WEBHOOK = "https://discord.com/api/webhooks/1586704963910762589/WUafQi8yQ9GcJjROamAGHZVHUegJmKETYRjiRPFjplboaxwz3xfqO1tVN552b0cxrOxW"

STATE_FILE = "state/seen.json"
MAX_PER_RUN = 6       # ერთ გაშვებაზე მაქსიმუმ 6 პოსტი
MAX_PENDING = 50      # რიგში მაქსიმუმ 50 ამბავი
MAX_SEEN = 1500       # დამახსოვრებული ID-ების ლიმიტი
HOURS_WINDOW = 24     # მხოლოდ ბოლო 24 საათის (დღევანდელი) ამბები

FEEDS = [
    "https://news.google.com/rss/search?q=%22Brawl+Stars%22&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=%22Brawl+Stars%22+%28update+OR+%22Brawl+Talk%22+OR+%22new+brawler%22%29&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=%22Brawl+Stars%22+%28%22free+shop%22+OR+%22free+gift%22+OR+%22free+reward%22+OR+%22redeem+code%22%29&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=%22Brawl+Stars%22+%28%D0%B1%D0%B5%D1%81%D0%BF%D0%BB%D0%B0%D1%82%D0%BD%D0%BE+OR+%D0%BF%D0%BE%D0%B4%D0%B0%D1%80%D0%BE%D0%BA+OR+%D0%BE%D0%B1%D0%BD%D0%BE%D0%B2%D0%BB%D0%B5%D0%BD%D0%B8%D0%B5%29&hl=ru&gl=RU&ceid=RU:ru",
    "https://www.reddit.com/r/Brawlstars/new/.rss",
    "https://www.reddit.com/r/Brawlstars/search.rss?q=free+shop+OR+gift+OR+code+OR+update+OR+brawl+talk&restrict_sr=1&sort=new",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
}

FREE_WORDS = (
    "free shop", "free gift", "free reward", "daily gift", "redeem",
    "code", "gift", "бесплат", "подарок", "უფასო", "საჩუქარ"
)
UPDATE_WORDS = (
    "update", "brawl talk", "new brawler", "balance", "patch", "season",
    "rework", "release", "обновлен", "новый бравлер", "განახლ"
)


def clean_text(text, max_len=160):
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"\b(submitted by|\[link\]|\[comments\])\b", "", text, flags=re.I)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_len:
        text = text[:max_len].rsplit(" ", 1)[0] + "…"
    return text


def norm_key(title):
    t = re.sub(r"[^a-z0-9\u10d0-\u10ff]+", "", title.lower())
    return "t:" + t[:70]


def parse_date(text):
    if not text:
        return None
    text = text.strip()
    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        pass
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def is_today(dt):
    if dt is None:
        return False
    now = datetime.now(timezone.utc)
    if dt > now + timedelta(hours=2):
        return False
    return (now - dt) <= timedelta(hours=HOURS_WINDOW)


def extract_image(elem):
    for child in elem.iter():
        tag = child.tag.lower()
        url = child.attrib.get("url") or child.attrib.get("href") or ""
        if url.startswith("//"):
            url = "https:" + url
        if not url.startswith("http"):
            continue
        if "thumbnail" in tag:
            return url
        if tag == "enclosure" and child.attrib.get("type", "").startswith("image"):
            return url
        if "content" in tag and any(
            url.lower().split("?")[0].endswith(ext)
            for ext in (".jpg", ".jpeg", ".png", ".webp", ".gif")
        ):
            return url
        if "i.redd.it" in url or "preview.redd.it" in url or "external-preview.redd.it" in url:
            return url
    for child in elem.iter():
        if child.tag.lower() in ("description", "content", "summary"):
            m = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', child.text or "", re.I)
            if m:
                u = m.group(1)
                return ("https:" + u) if u.startswith("//") else u
    return None


def fetch(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read()


def parse_feed(xml_data):
    root = ET.fromstring(xml_data)
    out = []

    for item in root.findall(".//item"):
        title = clean_text(item.findtext("title") or "", 120)
        link = (item.findtext("link") or "").strip()
        guid = (item.findtext("guid") or link).strip()
        desc = clean_text(item.findtext("description") or "", 160)
        img = extract_image(item)
        pub = parse_date(item.findtext("pubDate"))
        if title and link:
            out.append({
                "id": guid, "title": title, "link": link,
                "desc": desc, "img": img, "date": pub
            })

    ns = {"a": "http://www.w3.org/2005/Atom"}
    for entry in root.findall(".//a:entry", ns):
        title = clean_text(entry.findtext("a:title", default="", namespaces=ns) or "", 120)
        link_el = entry.find("a:link", ns)
        link = (link_el.attrib.get("href", "") if link_el is not None else "").strip()
        guid = (entry.findtext("a:id", default=link, namespaces=ns) or link).strip()
        raw_desc = entry.findtext("a:content", default="", namespaces=ns) or \
                   entry.findtext("a:summary", default="", namespaces=ns) or ""
        desc = clean_text(raw_desc, 160)
        img = extract_image(entry)
        published = entry.findtext("a:published", default="", namespaces=ns) or \
                    entry.findtext("a:updated", default="", namespaces=ns)
        pub = parse_date(published)
        if title and link:
            out.append({
                "id": guid, "title": title, "link": link,
                "desc": desc, "img": img, "date": pub
            })

    return out


def is_relevant(item):
    text = (item["title"] + " " + item["desc"]).lower()
    link = item["link"].lower()
    if "reddit.com/r/brawlstars" in link:
        return True
    return any(w in text for w in ("brawl stars", "brawl talk", "brawler", "supercell", "бравл", "ბრაულ"))


def send_to_discord(item):
    text = (item["title"] + " " + item["desc"]).lower()
    is_free = any(w in text for w in FREE_WORDS)
    is_update = any(w in text for w in UPDATE_WORDS)

    if is_free:
        prefix, color = "🎁 ", 0x2ECC71
    elif is_update:
        prefix, color = "🔥 ", 0xE67E22
    else:
        prefix, color = "📰 ", 0x3498DB

    embed = {
        "title": prefix + item["title"][:240],
        "url": item["link"],
        "color": color,
    }
    if item["desc"] and item["desc"].lower() not in item["title"].lower():
        embed["description"] = item["desc"][:160]
    elif is_free:
        embed["description"] = "უფასო შეთავაზება / საჩუქარი Brawl Stars-ში 🎁"
    elif is_update:
        embed["description"] = "ახალი განახლება ან სიახლე Brawl Stars-ზე 🔥"
    else:
        embed["description"] = "ახალი ინფორმაცია Brawl Stars-დან 🎮"

    if item["img"]:
        embed["image"] = {"url": item["img"]}

    payload = json.dumps({
        "username": "Brawl Stars News",
        "embeds": [embed],
    }).encode("utf-8")

    req = urllib.request.Request(
        WEBHOOK, data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "ignore")
        raise RuntimeError(f"Discord HTTP {e.code}: {body}") from e


def load_state():
    seen, pending = [], []
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                seen = [str(x) for x in data.get("seen", [])]
                raw_pending = list(data.get("pending", []))
                for p in raw_pending:
                    dt = parse_date(p.get("date") or "")
                    if is_today(dt):
                        p["date"] = dt.isoformat()
                        pending.append(p)
            elif isinstance(data, list):
                seen = [str(x) for x in data]
        except Exception:
            pass
    return seen, pending


def save_state(seen, pending):
    os.makedirs("state", exist_ok=True)
    out_pending = []
    for p in pending[:MAX_PENDING]:
        d = p.get("date")
        if isinstance(d, datetime):
            d = d.isoformat()
        out_pending.append({**p, "date": d})
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump({"seen": seen[-MAX_SEEN:], "pending": out_pending}, f, ensure_ascii=False, indent=2)


def main():
    if not WEBHOOK or "/api/webhooks/" not in WEBHOOK:
        raise RuntimeError("ვებჰუკის ლინკი არასწორია")

    seen, pending = load_state()
    seen_set = set(seen)
    pending_ids = {p["id"] for p in pending}
    pending_titles = {norm_key(p["title"]) for p in pending}

    fresh = []
    fetched_ok = 0

    for url in FEEDS:
        try:
            raw = fetch(url)
            fetched_ok += 1
            for item in parse_feed(raw):
                if not is_relevant(item):
                    continue
                if not is_today(item["date"]):
                    continue
                tk = norm_key(item["title"])
                if item["id"] in seen_set or item["id"] in pending_ids:
                    continue
                if tk in pending_titles or tk in seen_set:
                    continue
                seen_set.add(tk)
                pending_titles.add(tk)
                pending_ids.add(item["id"])
                item["date"] = item["date"].isoformat()
                fresh.append(item)
        except Exception as e:
            print(f"Feed error: {e}")

    if fetched_ok == 0:
        raise RuntimeError("ვერცერთი წყარო ვერ ჩაიტვირთა")

    pending.extend(fresh)
    pending = pending[:MAX_PENDING]

    sent_count = 0
    remaining = []
    for item in pending:
        dt = parse_date(item.get("date") or "")
        if not is_today(dt):
            continue
        if sent_count >= MAX_PER_RUN:
            remaining.append(item)
            continue
        try:
            send_to_discord(item)
            print(f"Sent: {item['title']}")
            seen.append(item["id"])
            seen.append(norm_key(item["title"]))
            sent_count += 1
            time.sleep(2.0)
        except Exception as e:
            print(f"Discord error: {e}")
            remaining.append(item)

    save_state(seen, remaining)
    print(f"Done. Sent={sent_count}, Pending={len(remaining)}, Fresh={len(fresh)}")


if __name__ == "__main__":
    main()
