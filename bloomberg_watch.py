"""
bloomberg_watch.py - free, near-real-time watcher for Bloomberg stories that
mention BOTH SpaceX and Bloom Energy. Pushes alerts to phone (ntfy.sh, free)
and Windows desktop (toast).

Sources polled (all free, no API key):
  1. Bloomberg's own public RSS feeds (headline + summary)
  2. Google News RSS search restricted to bloomberg.com (catches paywalled
     stories by headline, usually within minutes of publication)

Usage:
  python bloomberg_watch.py            # one pass (for Task Scheduler)
  python bloomberg_watch.py --loop 120 # poll every 120 s forever
  python bloomberg_watch.py --test     # send a test notification

Config: edit NTFY_TOPIC below (pick a long random name - topics are public).
Stdlib only - no pip install needed.
"""
import argparse, json, re, subprocess, sys, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

import os
# In GitHub Actions the topic comes from the NTFY_TOPIC repo secret (kept out of the public code).
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "")
if not NTFY_TOPIC:
    sys.exit("Set the NTFY_TOPIC environment variable / GitHub secret.")
NTFY_SERVER = "https://ntfy.sh"

# An item alerts only if it matches ALL groups (one term within each group defined with brackets).
TERM_GROUPS = [
    [r"spacex", r"starbase", r"starmind", r"\bspcx\b", r"musk"],
    [r"data center", r"\bbloom\b", r"\bBE\b", r"fuel cell"],
]

BLOOMBERG_FEEDS = [
    "https://feeds.bloomberg.com/markets/news.rss",
    "https://feeds.bloomberg.com/technology/news.rss",
    "https://feeds.bloomberg.com/business/news.rss",
    "https://feeds.bloomberg.com/industries/news.rss",
]
GNEWS_QUERIES = [
    'SpaceX "Bloom Energy" site:bloomberg.com',
    'SpaceX Bloom fuel cells site:bloomberg.com',
]

STATE = Path(__file__).with_name("bloomberg_watch_seen.json")
UA = {"User-Agent": "Mozilla/5.0 (rss-watcher)"}


def fetch(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


def items(url):
    try:
        root = ET.fromstring(fetch(url))
    except Exception as e:
        print(f"[warn] {url}: {e}", file=sys.stderr)
        return []
    out = []
    for it in root.iter("item"):
        g = lambda t: (it.findtext(t) or "").strip()
        out.append({"title": g("title"), "link": g("link"),
                    "desc": re.sub("<[^>]+>", " ", g("description")),
                    "guid": g("guid") or g("link"), "date": g("pubDate")})
    return out


def matches(it):
    text = f"{it['title']} {it['desc']}"
    return all(any(re.search(p, text, 0 if p == r"\bBE\b" else re.I) for p in grp)
               for grp in TERM_GROUPS)


def notify(title, body, link):
    # Phone/any device via ntfy.sh
    try:
        req = urllib.request.Request(
            f"{NTFY_SERVER}/{NTFY_TOPIC}", data=body.encode(),
            headers={"Title": title.encode("ascii", "ignore").decode()[:200],
                     "Click": link, "Priority": "high", "Tags": "rocket,zap"})
        urllib.request.urlopen(req, timeout=15)
    except Exception as e:
        print(f"[warn] ntfy failed: {e}", file=sys.stderr)
    # Windows desktop toast (no dependencies)
    if sys.platform == "win32":
        esc = lambda s: s.replace("'", "''").replace("&", "&amp;").replace("<", "&lt;")
        ps = f"""
[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]>$null
$x=[Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom.XmlDocument,ContentType=WindowsRuntime]::new()
$x.LoadXml('<toast activationType="protocol" launch="{esc(link)}"><visual><binding template="ToastGeneric"><text>{esc(title)}</text><text>{esc(body[:200])}</text></binding></visual></toast>')
$app='{{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($x))
"""
        subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       capture_output=True, creationflags=0x08000000)


def run_once(seen, first_run):
    urls = BLOOMBERG_FEEDS + [
        "https://news.google.com/rss/search?hl=en-US&gl=US&ceid=US:en&q="
        + urllib.parse.quote(q + " when:7d") for q in GNEWS_QUERIES]
    hits = 0
    for url in urls:
        for it in items(url):
            if it["guid"] in seen:
                continue
            seen.add(it["guid"])
            if matches(it):
                if not first_run:   # first run just baselines existing stories
                    notify("Bloomberg: SpaceX / Bloom", it["title"], it["link"])
                    hits += 1
                print(f"{'[ALERT]' if not first_run else '[baseline]'} {it['title']}")
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--loop", type=int, metavar="SECONDS")
    ap.add_argument("--test", action="store_true")
    a = ap.parse_args()
    if a.test:
        notify("Bloomberg watcher test", "Notifications are working.", "https://www.bloomberg.com")
        return
    first = not STATE.exists()
    seen = set(json.loads(STATE.read_text())) if not first else set()
    while True:
        run_once(seen, first)
        STATE.write_text(json.dumps(sorted(seen)[-5000:]))
        first = False
        if not a.loop:
            break
        time.sleep(a.loop)


if __name__ == "__main__":
    main()
