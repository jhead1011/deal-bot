# Deal-Bot: Bürostühle in US-Städten

Der Bot prüft alle 10 Minuten eBay-Inserate mit lokaler Abholung in deinen Partnerstädten und liest die Alert-Mails in deinem Postfach. Er bewertet jedes Inserat mit festen Regeln (Modell, Kaufformel, Warnwörter), ohne KI und ohne Kosten. Treffer kommen als Push aufs Handy und erscheinen auf deiner Treffer-Seite.

Facebook Marketplace, OfferUp und Craigslist durchsucht der Bot nicht direkt, das verbieten deren Regeln. Er liest stattdessen die Alert-Mails, die diese Portale dir selbst schicken.

## Einrichtung (ca. 30 Minuten, einmalig)

### 1. GitHub-Repo anlegen
1. Konto auf https://github.com erstellen (kostenlos).
2. Oben rechts **+ → New repository**, Name z. B. `deal-bot`, **Public** wählen (nur dann sind die Minuten unbegrenzt), **Create repository**.
3. Auf der leeren Repo-Seite **uploading an existing file** klicken und alle Dateien aus diesem Ordner hineinziehen, auch den Ordner `.github` (bei Mac: im Finder mit Cmd+Shift+. versteckte Ordner zeigen). **Commit changes**.
4. Falls der Ordner `.github` beim Hochladen fehlt: **Add file → Create new file**, als Namen `.github/workflows/scan.yml` eintippen, den Inhalt der Datei `scan.yml` hineinkopieren, **Commit changes**.

### 2. eBay-Schlüssel holen
1. Auf https://developer.ebay.com mit deinem eBay-Konto anmelden und das Developer-Programm akzeptieren (kostenlos).
2. **Application Keys** öffnen, unter **Production** ein Keyset erstellen.
3. **App ID (Client ID)** und **Cert ID (Client Secret)** kopieren.

### 3. Push-Nachrichten einrichten
1. App **ntfy** installieren (iPhone/Android, kostenlos).
2. Einen geheimen Kanalnamen ausdenken, z. B. `deals-` plus 12 zufällige Buchstaben. Wer den Namen kennt, kann mitlesen, also nicht weitergeben.
3. In der App **+ → Subscribe to topic** und den Namen eintragen.

### 4. Alert-Mails (optional, empfohlen)
1. Auf Craigslist, eBay, OfferUp bzw. in Swoopa gespeicherte Suchen mit E-Mail-Benachrichtigung anlegen (z. B. „herman miller“ in Houston, Dallas …).
2. Im Google-Konto die Bestätigung in zwei Schritten aktivieren, dann unter https://myaccount.google.com/apppasswords ein **App-Passwort** erstellen.
3. Tipp: ein eigenes Gmail-Konto nur für Alerts nehmen.

### 5. Schlüssel als Secrets eintragen
Im Repo: **Settings → Secrets and variables → Actions → New repository secret**, je einmal:

| Name | Wert |
|---|---|
| `EBAY_CLIENT_ID` | App ID aus Schritt 2 |
| `EBAY_CLIENT_SECRET` | Cert ID aus Schritt 2 |
| `NTFY_TOPIC` | dein Kanalname aus Schritt 3 |
| `GMAIL_USER` | Gmail-Adresse (optional) |
| `GMAIL_APP_PASSWORD` | App-Passwort (optional) |

Secrets sind verschlüsselt und auch in einem öffentlichen Repo für niemanden sichtbar.

### 6. Treffer-Seite einschalten
**Settings → Pages → Source: Deploy from a branch → Branch `main`, Ordner `/docs` → Save.** Nach ein paar Minuten steht dort deine Adresse, z. B. `https://DEINNAME.github.io/deal-bot/`.

### 7. Starten
**Actions → Deal-Bot Scan → Run workflow.** Danach läuft er automatisch alle 10 Minuten. Im Log siehst du, wie viele Inserate er pro Stadt geprüft hat.

## Einstellungen ändern
Alles steht in `config.yaml` und lässt sich auf GitHub mit dem Stift-Symbol bearbeiten:
- **Städte:** Postleitzahl und Radius
- **Modelle:** Verkaufspreis V und Erkennungswörter
- **Kosten:** eBay-Gebühr, Partner, Mindestgewinn
- **Wörter**, die aussortieren oder warnen

## Gut zu wissen
- GitHub startet geplante Läufe frühestens alle 5 Minuten und bei hoher Last manchmal verspätet.
- Ist ein Repo 60 Tage lang inaktiv, pausiert GitHub den Zeitplan. Die Commits des Bots zählen als Aktivität.
- Die Treffer-Seite ist öffentlich, wie das Repo. Sie zeigt nur öffentliche Inserate, keine Schlüssel.
- Lokaler Test ohne Schlüssel: `python bot.py --demo`
