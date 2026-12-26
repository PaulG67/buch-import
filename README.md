# Buch-Import

Bücher und Musik von einem Usenet-Indexer suchen und die NZB-Dateien an SABnzbd übergeben. Ein gewähltes Lied lässt sich zusätzlich zu einer vorhandenen Navidrome-Playlist hinzufügen.

In der Seitenleiste, auf dem Handy in der Leiste unten, wechselst du zwischen **Bücher**, **Musik**, **Verlauf** und **Einstellungen**. Die beiden Medienbereiche bleiben getrennt: eigene Listen, eigene Suche und eigene SABnzbd-Kategorien.

Bücher lassen sich nach Autor, Titel oder ISBN suchen. Musik suchst du nach Lied, Interpret, Album, Stil, Jahr oder Format. Beide Bereiche haben **Aktuell** für die neuesten Einträge im Indexer. Ein oder mehrere Titel gehen als NZB oder ZIP an SABnzbd.

Treasure Maps ist voreingestellt. Ein anderer Newznab-Indexer geht über eigene URL und API-Key.

Die App merkt sich kompakt, welche Titel schon an SABnzbd gingen. Gespeichert werden nur Kennung, Titel, Autor oder Interpret, Album oder ISBN und Zeitpunkt, keine NZB-Dateien und keine Cover. Beim erneuten Senden erscheint ein Hinweis. Bücher und Musik werden dabei nicht vermischt.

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
- Kategorie für Bücher und Kategorie für Musik
- Navidrome-URL, Benutzername und Passwort
- Standardsprache, zum Beispiel Deutsch

**Bücher** oder **Musik** wählen, danach **Aktuell** oder **Suche**.

Unter **Aktuell** bei Büchern:

- die neuesten Bücher vom Indexer
- Sprache wählen, damit zum Beispiel nur deutsche Bücher erscheinen
- ein Buch mit **An SABnzbd** übergeben
- mehrere Bücher markieren und zusammen übergeben

Unter **Suche** bei Büchern:

- nach Autor, Titel oder ISBN suchen
- Sortierung: neu im Indexer oder Erscheinungsdatum
- Ein oder mehrere Bücher markieren
- SABnzbd-Kategorie wählen
- **Auswahl an SABnzbd** übergibt eine NZB oder bei mehreren Büchern ein ZIP

Unter **Aktuell** bei Musik:

- die neuesten Musik-Veröffentlichungen vom Indexer
- Format wählen, zum Beispiel MP3 oder Lossless
- Hörbücher erscheinen in diesem Bereich nicht

Unter **Suche** bei Musik:

- nach Lied, Interpret, Album, Stil oder Jahr suchen
- freie Suche, falls du nur einen Teil des Namens kennst
- wenn ein Lied im Usenet nur als Album vorliegt, sucht die App das passende Album und zeigt am Treffer, dass das Lied auf diesem Album vorhanden ist
- steht auf dem Album nur der Hauptinterpret, findet die Suche das Album auch dann, wenn der Song zusätzlich einen Gastnamen trägt
- die freie Suche darf Lied und Interpret in beliebiger Reihenfolge und unvollständig enthalten, zum Beispiel `patient zero taylor`
- Füllwörter wie `von` und kleine Tippfehler im Liedtitel stören die Albumsuche nicht, wenn der Interpret mitangegeben ist
- Format und SABnzbd-Kategorie wählen
- Mit **Vorschau** die offizielle 30-Sekunden-Vorschau von Apple Music anhören, bevor du lädst. Interpret, Lied und Album kommen vom Treffer oder aus der Suche, der Dialog fragt nicht nach. Bei einem Album zeigt die Vorschau alle Titel zum Prüfen, jedes Lied mit eigener 30-Sekunden-Vorschau. Ein Klick auf einen anderen Titel startet dessen Vorschau sofort. Bei einem einzelnen Lied bleibt es bei dieser einen Vorschau. Nur wenn Apple Music nichts Passendes liefert, folgt als Ersatz eine YouTube-Vorschau
- In der Vorschau mit **Dieses Lied herunterladen** nur das gerade gehörte Lied suchen. Die App bevorzugt eine Einzelveröffentlichung. Liegt das Lied im Usenet nur als Album vor, erscheint dieses Album mit dem Hinweis, dass das Lied darauf vorhanden ist. Optional wählst du eine Playlist für genau dieses Lied und übergibst die NZB an SABnzbd. Danach steht in der Vorschau, dass das Lied an SABnzbd gesendet wurde und heruntergeladen wird
- Mit **Playlist** oder in den Details mit **Zu Navidrome-Playlist** nur das gewählte Lied zu einer vorhandenen Navidrome-Playlist hinzufügen oder eine neue Playlist anlegen. Jede Playlist-Zeile ist klickbar, der Radiobutton steht direkt neben dem Namen, die gewählte Zeile ist hervorgehoben
- Mit **Für Download merken** die Playlist für dieses Lied in der Übersicht behalten. Beim Senden an SABnzbd siehst du die gewählte Playlist im Dialog, in der Trefferliste und danach im Verlauf
- Ein oder mehrere Titel markieren und an SABnzbd übergeben

Navidrome muss in den Einstellungen mit URL, Benutzername und Passwort hinterlegt sein. Die App spricht die Subsonic-API von Navidrome an. Hinzugefügt wird immer nur das eine Lied, nie das ganze Album. Das Lied muss schon in der Navidrome-Bibliothek sein. Fehlt es dort, erscheint ein Hinweis, die gewählte Playlist bleibt aber in der Übersicht sichtbar. Nach einem Download kann dasselbe Lied später erneut zur Playlist hinzugefügt werden, sobald Navidrome es eingelesen hat. Wenn ein Suchtreffer ein Album ist, trägst du im Dialog den Liedtitel ein oder übernimmst das gesuchte Lied. Beim Senden an SABnzbd zeigt die App, zu welcher Playlist das Lied danach gehören soll.

Cover vom Indexer erscheinen sofort in der Liste. Fehlt dort ein Bild, steht zuerst **Suche…**, während die App ein Cover über die ISBN, bei Magazinen, Zeitungen und Comics über den Titel oder bei Musik über MusicBrainz und iTunes sucht. Wird eines gefunden, erscheint es danach. Sonst steht **Kein Cover**. Mit der Maus über einem Cover wird es vergrössert angezeigt. Ein Klick auf das Cover startet die Cover-Suche neu. Ein Klick auf den Titel zeigt weitere Angaben zum Buch, zur Zeitschrift, zum Comic oder zur Musik.

Schon übergebene Titel lassen sich ausblenden. Erkennt die App denselben Titel erneut, etwa über ISBN oder Autor und Titel beziehungsweise Interpret und Album, markiert sie ihn und fragt vor dem erneuten Senden nach. Der Verlauf zeigt Bücher und Musik getrennt.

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
| `NAVIDROME_URL` | Optional, Startwert für die Navidrome-URL |
| `NAVIDROME_USER` | Optional, Startwert für den Navidrome-Benutzer |
| `NAVIDROME_PASSWORD` | Optional, Startwert für das Navidrome-Passwort |
| `PUID` / `PGID` | Unraid nobody/users = `99`/`100` |
| `TZ` | Zeitzone, Standard `Europe/Zurich` |
