"""Deal-Bot: sucht Marken-Bürostühle auf eBay (offizielle API) und in deinen Alert-Mails,
bewertet sie mit festen Regeln (keine KI) und meldet Treffer per Push und auf einer Treffer-Seite.

Umgebungsvariablen (auf GitHub als Secrets):
  EBAY_CLIENT_ID, EBAY_CLIENT_SECRET   eBay-Developer-Schlüssel (Production)
  NTFY_TOPIC                           geheimer Kanalname für Push-Nachrichten (ntfy-App)
  GMAIL_USER, GMAIL_APP_PASSWORD       optional, für Alert-Mails
Start lokal ohne Schlüssel:  python bot.py --demo
"""
import base64, email, html, imaplib, json, os, re, sys, time
from datetime import datetime, timedelta, timezone
from email.header import decode_header
import requests, yaml

ROOT = os.path.dirname(os.path.abspath(__file__))
CFG = yaml.safe_load(open(os.path.join(ROOT, "config.yaml"), encoding="utf-8"))
SEEN_F = os.path.join(ROOT, "data", "seen.json")
HITS_F = os.path.join(ROOT, "data", "hits.json")
PAGE_F = os.path.join(ROOT, "docs", "index.html")
LOG = []

def log(*a):
    s = " ".join(str(x) for x in a); LOG.append(s); print(s, flush=True)

def load(p, d):
    try:
        with open(p, encoding="utf-8") as f: return json.load(f)
    except Exception: return d

def save(p, d):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f: json.dump(d, f, ensure_ascii=False, indent=1)

# ---------------- Bewertung (feste Regeln) ----------------
K = CFG["kosten"]

def rechne(V, preis):
    fee = V * K["ebay_prozent"] / 100 + K["ebay_pro_bestellung"]
    vor = V - preis - fee - K["partner_fix"] - K["sprit"]
    anteil = max(0, vor) * K["partner_anteil_prozent"] / 100
    gewinn = vor - anteil
    kmax_a = V * (1 - K["ebay_prozent"] / 100) - K["ebay_pro_bestellung"] - K["partner_fix"] - K["sprit"] - K["mindestgewinn"] / (1 - K["partner_anteil_prozent"] / 100)
    kmax = max(0, min(kmax_a, V * K["max_anteil_von_V"] / 100))
    return round(gewinn), round(kmax)

def norm(t):
    return " " + re.sub(r"\s+", " ", (t or "").lower()) + " "

def modell(text):
    t = norm(text)
    for m in CFG["modelle"]:
        if not all(w.lower() in t for w in m["muss"]): continue
        if m["eins_von"] and not any(w.lower() in t for w in m["eins_von"]): continue
        if any(w.lower() in t for w in m["nicht"]): continue
        return m
    return None

def bewerte(item):
    """item: dict mit title, text, price, url, city, source, id. Gibt Treffer-dict oder None."""
    t = norm(item["title"] + " " + item.get("text", ""))
    if any(w.lower() in t for w in CFG["ausschluss"]): return None
    m = modell(item["title"]) or modell(item["title"] + " " + item.get("text", ""))
    if not m or not item.get("price"): return None
    gewinn, kmax = rechne(m["V"], item["price"])
    if item["price"] > kmax: return None
    warn = [w for w in CFG["warnung"] if w.lower() in t]
    return {**item, "model": m["name"], "V": m["V"], "kmax": kmax, "profit": gewinn, "warn": warn,
            "found": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}

# ---------------- Quelle 1: eBay Browse API ----------------
def ebay_token():
    cid, sec = os.getenv("EBAY_CLIENT_ID"), os.getenv("EBAY_CLIENT_SECRET")
    if not cid or not sec: log("eBay: keine Schlüssel gesetzt, übersprungen"); return None
    r = requests.post("https://api.ebay.com/identity/v1/oauth2/token",
        headers={"Authorization": "Basic " + base64.b64encode(f"{cid}:{sec}".encode()).decode(),
                 "Content-Type": "application/x-www-form-urlencoded"},
        data={"grant_type": "client_credentials", "scope": "https://api.ebay.com/oauth/api_scope"}, timeout=30)
    if r.status_code != 200: log("eBay-Token fehlgeschlagen:", r.status_code, r.text[:200]); return None
    return r.json()["access_token"]

def ebay_items():
    e = CFG["ebay"]
    if not e.get("aktiv"): return []
    tok = ebay_token()
    if not tok: return []
    q = "(" + ", ".join(e["suchbegriffe"]) + ")"
    maxV = max(m["V"] for m in CFG["modelle"])
    out = []
    for c in CFG["staedte"]:
        f = [f"price:[..{int(maxV * K['max_anteil_von_V'] / 100)}]", "priceCurrency:USD", "buyingOptions:{FIXED_PRICE|BEST_OFFER|AUCTION}"]
        if e.get("nur_lokale_abholung"):
            f += ["deliveryOptions:{SELLER_ARRANGED_LOCAL_PICKUP}", "pickupCountry:US", f"pickupPostalCode:{c['plz']}", f"pickupRadius:{c['radius']}", "pickupRadiusUnit:mi"]
        try:
            r = requests.get("https://api.ebay.com/buy/browse/v1/item_summary/search",
                headers={"Authorization": "Bearer " + tok, "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"},
                params={"q": q, "filter": ",".join(f), "sort": "newlyListed", "limit": 100}, timeout=30)
        except requests.RequestException as ex:
            log("eBay", c["name"], "Fehler:", ex); continue
        if r.status_code != 200: log("eBay", c["name"], r.status_code, r.text[:200]); continue
        items = r.json().get("itemSummaries", [])
        log(f"eBay {c['name']}: {len(items)} Inserate")
        for it in items:
            p = it.get("price", {}); cur = it.get("currentBidPrice") or p
            try: price = float(cur.get("value"))
            except Exception: continue
            out.append({"id": "ebay:" + it.get("itemId", ""), "source": "eBay", "city": c["name"], "title": it.get("title", ""),
                        "text": it.get("condition", "") + " " + it.get("shortDescription", ""), "price": price,
                        "url": it.get("itemWebUrl", ""), "img": (it.get("image") or {}).get("imageUrl", "")})
        time.sleep(0.5)
    return out

# ---------------- Quelle 2: Alert-Mails (Gmail per IMAP) ----------------
PRICE = re.compile(r"\$\s?([0-9]{1,3}(?:,[0-9]{3})*|[0-9]+)(?:\.[0-9]{2})?")
URL = re.compile(r"https?://[^\s\"'<>]+")

def dec(s):
    out = ""
    for part, enc in decode_header(s or ""):
        out += part.decode(enc or "utf-8", "ignore") if isinstance(part, bytes) else part
    return out

def mail_text(msg):
    parts = []
    for p in msg.walk():
        ct = p.get_content_type()
        if ct in ("text/plain", "text/html"):
            try: s = p.get_payload(decode=True).decode(p.get_content_charset() or "utf-8", "ignore")
            except Exception: continue
            if ct == "text/html":
                s = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", s, flags=re.S | re.I)
                s = re.sub(r'<a [^>]*href="([^"]+)"[^>]*>', r"\n\1\n", s)
                s = html.unescape(re.sub(r"<[^>]+>", "\n", s))
            parts.append(s)
    return "\n".join(parts)

def parse_mail(msg, subj, mid):
    out = []
    lines = [l.strip() for l in mail_text(msg).splitlines() if l.strip()]
    bad = re.compile(r"unsubscribe|settings|logo|\.png|\.jpg|\.gif", re.I)
    for n, l in enumerate(lines):
        if URL.fullmatch(l) or not modell(l): continue
        pm = next((PRICE.search(x) for x in lines[n:n + 4] if PRICE.search(x)), None)
        if not pm: continue
        near = [lines[n - 1]] if n else []
        near += lines[n + 1:n + 4] + lines[max(0, n - 3):n - 1]
        url = next((u for x in near for u in URL.findall(x) if not bad.search(u)), "")
        out.append({"id": f"mail:{mid}:{n}", "source": "Mail: " + subj[:60], "city": "", "title": URL.sub("", l).strip()[:140],
                    "text": " ".join(lines[n:n + 4])[:400], "price": float(pm.group(1).replace(",", "")), "url": url, "img": ""})
    return out

def mail_items():
    m = CFG["mail"]
    user, pw = os.getenv("GMAIL_USER"), os.getenv("GMAIL_APP_PASSWORD")
    if not m.get("aktiv") or not user or not pw: log("Mail: nicht eingerichtet, übersprungen"); return []
    out = []
    try:
        im = imaplib.IMAP4_SSL("imap.gmail.com"); im.login(user, pw); im.select("INBOX", readonly=True)
        since = (datetime.now() - timedelta(days=m["tage_zurueck"])).strftime("%d-%b-%Y")
        ids = set()
        for a in m["absender"]:
            typ, d = im.search(None, f'(SINCE {since} FROM "{a}")')
            if typ == "OK": ids |= set(d[0].split())
        log(f"Mail: {len(ids)} Alert-Mails")
        for i in sorted(ids):
            typ, d = im.fetch(i, "(RFC822)")
            if typ != "OK": continue
            msg = email.message_from_bytes(d[0][1]); subj = dec(msg["Subject"]); mid = msg.get("Message-ID", i.decode())
            out += parse_mail(msg, subj, mid)
        im.logout()
    except Exception as ex:
        log("Mail-Fehler:", ex)
    return out

# ---------------- Ausgabe ----------------
def push(h):
    topic = os.getenv("NTFY_TOPIC")
    if not topic: return
    warn = (" ⚠ " + ", ".join(h["warn"])) if h["warn"] else ""
    try:
        requests.post("https://ntfy.sh/" + topic, timeout=15,
            data=f"{h['title']}\n{h['price']:.0f} $ (max {h['kmax']} $) · Gewinn ca. {h['profit']} $ · {h['city'] or h['source']}{warn}".encode("utf-8"),
            headers={"Title": f"Deal: {h['model']} {h['price']:.0f} $".encode("utf-8"), "Click": h["url"] or "https://ntfy.sh",
                     "Priority": "high" if h["profit"] >= 150 and not h["warn"] else "default", "Tags": "chair"})
    except requests.RequestException as ex:
        log("Push-Fehler:", ex)

def page(hits):
    def e(s): return html.escape(str(s or ""))
    def link(h):
        if h.get("url", "").startswith("http"):
            return '<a href="' + e(h["url"]) + '" target="_blank" rel="noopener">' + e(h["title"]) + "</a>"
        return e(h["title"])
    def warn(h):
        return "<br><small class=w>⚠ " + e(", ".join(h["warn"])) + "</small>" if h["warn"] else ""
    rows = "".join(
        "<tr><td>" + e(h["found"]) + "</td><td>" + e(h["city"] or "–") + "<br><small>" + e(h["source"]) + "</small></td>"
        + "<td>" + link(h) + warn(h) + "</td><td>" + e(h["model"]) + "</td><td class=n>" + f"{h['price']:.0f} $" + "</td>"
        + "<td class=n>" + f"{h['kmax']} $" + "</td><td class=n><b>" + f"{h['profit']} $" + "</b></td></tr>"
        for h in hits)
    now = datetime.now(timezone.utc).strftime("%d.%m.%Y %H:%M UTC")
    doc = f"""<!DOCTYPE html><html lang=de><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<meta http-equiv=refresh content=300><title>Deal-Bot Treffer</title><style>
:root{{color-scheme:light dark}}body{{margin:0;font:15px/1.5 system-ui,sans-serif;background:light-dark(#e9eaec,#141517);color:light-dark(#0b0b0c,#ececee)}}
main{{max-width:1200px;margin:0 auto;padding:24px 16px}}h1{{font-weight:500;margin:0 0 4px}}p{{color:light-dark(#585c63,#9ea3ab);margin:0 0 18px}}
table{{width:100%;border-collapse:collapse;background:light-dark(#f7f7f8,#1c1e21);border-radius:10px;overflow:hidden}}th,td{{text-align:left;padding:9px 10px;border-bottom:1px solid light-dark(#c8cbd0,#2e3136);vertical-align:top}}
th{{font-weight:500;font-size:13px;color:light-dark(#585c63,#9ea3ab)}}.n{{text-align:right;white-space:nowrap}}b{{color:light-dark(#0b7a3a,#52c985)}}.w{{color:light-dark(#9a5c00,#f0a540)}}
a{{color:inherit}}small{{color:light-dark(#585c63,#9ea3ab)}}.wrap{{overflow-x:auto}}</style></head><body><main>
<h1>Deal-Bot Treffer</h1><p>{len(hits)} Treffer · zuletzt geprüft {now} · Seite lädt alle 5 Minuten neu. Preise vor dem Kauf immer selbst prüfen.</p>
<div class=wrap><table><thead><tr><th>Gefunden</th><th>Stadt / Quelle</th><th>Inserat</th><th>Modell</th><th class=n>Preis</th><th class=n>Max</th><th class=n>Gewinn</th></tr></thead>
<tbody>{rows or '<tr><td colspan=7>Noch keine Treffer.</td></tr>'}</tbody></table></div></main></body></html>"""
    os.makedirs(os.path.dirname(PAGE_F), exist_ok=True)
    open(PAGE_F, "w", encoding="utf-8").write(doc)

# ---------------- Ablauf ----------------
def main(demo=False):
    seen = set(load(SEEN_F, []))
    hits = load(HITS_F, [])
    items = demo_items() if demo else ebay_items() + mail_items()
    neu = 0
    for it in items:
        if not it["id"] or it["id"] in seen: continue
        seen.add(it["id"])
        h = bewerte(it)
        if h:
            neu += 1; hits.insert(0, h); log("TREFFER:", h["model"], h["price"], h["city"], h["url"])
            if not demo: push(h)
    hits = hits[:300]
    save(SEEN_F, sorted(seen)[-20000:]); save(HITS_F, hits); page(hits)
    log(f"Fertig: {len(items)} geprüft, {neu} neue Treffer")

def demo_items():
    return [
        {"id": "d1", "source": "Demo", "city": "Houston", "title": "Herman Miller Embody Chair Black", "text": "great condition", "price": 500, "url": "https://example.com/1", "img": ""},
        {"id": "d2", "source": "Demo", "city": "Dallas", "title": "Herman Miller Aeron Size B", "text": "", "price": 350, "url": "https://example.com/2", "img": ""},
        {"id": "d3", "source": "Demo", "city": "Dallas", "title": "Aeron Remastered Size B Graphite", "text": "as is, small tear", "price": 450, "url": "https://example.com/3", "img": ""},
        {"id": "d4", "source": "Demo", "city": "Austin", "title": "Embody inspired ergonomic chair", "text": "", "price": 150, "url": "https://example.com/4", "img": ""},
        {"id": "d5", "source": "Demo", "city": "Houston", "title": "Steelcase Gesture chair", "text": "", "price": 175, "url": "https://example.com/5", "img": ""},
        {"id": "d6", "source": "Demo", "city": "Chicago", "title": "Herman Miller Aeron casters set of 5", "text": "", "price": 20, "url": "https://example.com/6", "img": ""},
    ]

if __name__ == "__main__":
    main(demo="--demo" in sys.argv)
