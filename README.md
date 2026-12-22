# Buch-Import

Bücher von einem Usenet-Indexer suchen und die NZB-Dateien an SABnzbd übergeben.

Die Liste ist nach Datum sortiert. Du kannst nach Autor, Titel oder ISBN suchen, ein oder mehrere Bücher wählen und die NZB-Datei oder ein ZIP aller NZBs an SABnzbd schicken. Die Kategorie kommt aus SABnzbd und ist in der Oberfläche wählbar.

Treasure Maps ist voreingestellt. Ein anderer Newznab-Indexer geht über eigene URL und API-Key.

Die App merkt sich kompakt, welche Bücher schon an SABnzbd gingen. Gespeichert werden nur Kennung, Titel, Autor, ISBN und Zeitpunkt, keine NZB-Dateien und keine Cover. Beim erneuten Senden erscheint ein Hinweis.

## Unraid

Image: `ghcr.io/paulg67/buch-import:latest`

### 1. Vorlage installieren

Im Unraid-Terminal:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/PaulG67/buch-import/main/unraid/install-template.sh)
```

Falls die alte Vorlage **buch-download** noch in der Liste steht, entfernt das Skript sie.

### 2. Container anlegen

1. **Docker → Container hinzufügen**
2. Vorlage **buch-import**
3. **Apply**

Web-UI nur im LAN: `http://UNRAID-IP:8796`

Beim ersten Öffnen legst du einen Administrator an. Danach ist die Anmeldung nötig.

### 3. Update erzwingen

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/PaulG67/buch-import/main/unraid/install-template.sh)
```

Dann **Docker → buch-import → Force Update**.

Wenn die Vorlage neue Felder hat: zusätzlich **Edit → Apply**.

Falls Unraid das Image nicht zieht: [Package buch-import](https://github.com/PaulG67/buch-import/pkgs/container/buch-import) → **Package settings → Change visibility → Public**.

## Anmeldung und Pocket ID

Die App hat eine eigene Benutzerverwaltung.

- Beim ersten Start einen Administrator mit Benutzername und Passwort anlegen
- Unter **Benutzer** weitere Konten anlegen
- Pro Benutzer wählen, ob die Anmeldung mit Benutzername und Passwort erlaubt ist
- Wenn das Passwort aus ist, geht nur noch Pocket ID
- Als Administrator unter **Benutzer** ein vergessenes Passwort neu setzen
- Jeder Benutzer ändert das eigene Passwort unter **Profil**

Für Pocket ID in den Einstellungen:

1. In Pocket ID eine vertrauliche Anwendung anlegen
2. Callback genau so: `http://UNRAID-IP:8796/oidc/callback` oder die öffentliche Adresse plus `/oidc/callback`
3. Issuer, Client-ID und Client-Secret eintragen, zum Beispiel `https://id.example.com`
4. **Pocket ID verwenden** einschalten

Ein Pocket-ID-Konto kommt nur herein, wenn in Buch-Import ein Benutzer mit gleichem Benutzernamen oder gleicher E-Mail existiert. Beim ersten erfolgreichen OIDC-Login wird die Verbindung gespeichert.

Im LAN darf der Issuer eine private HTTP-Adresse sein. Sonst HTTPS.

## Nutzung

In der Web-UI unter **Einstellungen**:

- Indexer wählen: Treasure Maps oder eigener Newznab-Indexer
- API-Key des Indexers
- SABnzbd-URL und API-Key
- Standardsprache, zum Beispiel Deutsch

Danach unter **Aktuell**:

- die neuesten Bücher vom Indexer
- Sprache wählen, damit zum Beispiel nur deutsche Bücher erscheinen
- ein Buch mit **An SABnzbd** übergeben
- mehrere Bücher markieren und zusammen übergeben

Unter **Bücher**:

- nach Autor, Titel oder ISBN suchen
- Sortierung: neu im Indexer oder Erscheinungsdatum
- Ein oder mehrere Bücher markieren
- SABnzbd-Kategorie wählen
- **Auswahl an SABnzbd** übergibt eine NZB oder bei mehreren Büchern ein ZIP

Cover vom Indexer erscheinen sofort in der Liste. Fehlt dort ein Bild, steht zuerst **Suche…**, während die App ein Cover über die ISBN oder bei Magazinen, Zeitungen und Comics über den Titel im Internet sucht. Wird eines gefunden, erscheint es danach. Sonst steht **Kein Cover**. Mit der Maus über einem Cover wird es vergrössert angezeigt. Ein Klick auf das Cover startet die Cover-Suche neu. Ein Klick auf den Titel zeigt weitere Angaben zum Buch, zur Zeitschrift oder zum Comic.

Schon übergebene Titel lassen sich ausblenden. Erkennt die App dasselbe Buch erneut, etwa über ISBN oder Autor und Titel, markiert sie es und fragt vor dem erneuten Senden nach. Der Verlauf zeigt, was an SABnzbd ging.

Die App lädt nur NZB-Dateien und übergibt sie an SABnzbd. Den eigentlichen Download macht SABnzbd.

## Variablen

| Variable | Bedeutung |
| --- | --- |
| `PORT` | Web-Port, Standard `8796` |
| `CONFIG_DIR` | Einstellungen, Benutzer und Verlauf, Standard `/config` |
| `INDEXER_URL` | Optional, Startwert für die Indexer-URL |
| `INDEXER_API_KEY` | Optional, Startwert für den Indexer-Key |
| `SABNZBD_URL` | Optional, Startwert für SABnzbd |
| `SABNZBD_API_KEY` | Optional, Startwert für den SABnzbd-Key |
| `PUID` / `PGID` | Unraid nobody/users = `99`/`100` |
| `TZ` | Zeitzone, Standard `Europe/Zurich` |
