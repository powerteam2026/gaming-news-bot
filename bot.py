import json
import os
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

# ვებჰუკი ჩაშენებულია პირდაპირ კოდში
WEBHOOK = "https://discord.com/api/webhooks/1586701574099697685/jGtiuLxpR5xrGLMxUKqXROLjfR9quhzeGCQCxpoMqkH4I3dYqc1Ei04Z50tYGmONK6Jk".strip()

STATE_FILE = "state/seen.json"

FEEDS = [
    "https://news.google.com/rss/search?q=%22Brawl+Stars%22&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=%22Brawl+Stars%22+update+OR+%22Brawl+Talk%22&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=%22Brawl+Stars%22+site:brawlstars.com+OR+site:supercell.com&hl=en-US&gl=US&ceid=US:en",
    "https://news.google.com/rss/search?q=%22Brawl+Stars%22&hl=ru&gl=RU&ceid=RU:ru",
    "https://news.google.com/rss/search?q=%22Brawl+Stars%22&hl=ka&gl=GE&ceid=GE:ka",
    "https://www.reddit.com/r/Brawlstars/new/.rss",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
}


def fetch(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=25) as resp:
        return resp.read()


def parse_items(xml_data):
    items = []
    root = ET.fromstring(xml_data)

    # RSS 2.0
    for item in root.findall(".//item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        guid = (item.findtext("guid") or link).strip()
        if title and link:
            items.append((guid, title, link))

    # Atom (Reddit RSS)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    for entry in root.findall(".//a:entry", ns):
        title = (entry.findtext("a:title", default="", namespaces=ns) or "").strip()
        link_el = entry.find("a:link", ns)
        link = link_el.attrib.get("href", "").strip() if link_el is not None else ""
        guid = (entry.findtext("a:id", default=link, namespaces=ns) or link).strip()
        if title and link:
            items.append((guid, title, link))

    return items


def send_to_discord(title, link):
    text = f"**{title[:200]}**\n{link}"[:1900]
    payload = json.dumps({
        "username": "Brawl Stars News",
        "content": text
    }).encode("utf-8")

    req = urllib.request.Request(
        WEBHOOK,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0"
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "ignore")
        raise RuntimeError(f"Discord HTTP {e.code}: {body}") from e


def main():
    if not WEBHOOK or "/api/webhooks/" not in WEBHOOK:
        raise RuntimeError("ვებჰუკის ლინკი არასწორია")

    os.makedirs("state", exist_ok=True)

    seen_list = []
    first_run = not os.path.exists(STATE_FILE)

    if not first_run:
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    seen_list = [str(x) for x in data]
        except Exception as e:
            print(f"State read warning: {e}")
            seen_list = []

    seen_set = set(seen_list)
    new_items = []
    fetched_ok = 0

    for url in FEEDS:
        try:
            raw = fetch(url)
            fetched_ok += 1
            for guid, title, link in parse_items(raw):
                if guid not in seen_set:
                    seen_set.add(guid)
                    new_items.append((guid, title, link))
        except Exception as e:
            print(f"Feed error [{url}]: {e}")

    if fetched_ok == 0:
        raise RuntimeError("ვერცერთი წყარო ვერ ჩაიტვირთა")

    # ერთ გაშვებაზე მაქსიმუმ 6 ამბავი, რომ სპამი არ იყოს
    to_post = new_items[-6:] if (first_run or len(new_items) > 6) else new_items

    sent = 0
    for guid, title, link in reversed(to_post):
        try:
            status = send_to_discord(title, link)
            print(f"Sent ({status}): {title}")
            sent += 1
            time.sleep(2.0)
        except Exception as e:
            print(f"Discord error: {e}")

    updated_seen = seen_list + [g for g, _, _ in new_items if g not in set(seen_list)]
    updated_seen = updated_seen[-1000:]

    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(updated_seen, f, ensure_ascii=False, indent=2)

    print(f"Done. Feeds OK: {fetched_ok}/{len(FEEDS)}, New: {len(new_items)}, Sent: {sent}")


if __name__ == "__main__":
    main()
