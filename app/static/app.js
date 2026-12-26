const state = {
  media: "books",
  tab: "current",
  meta: null,
  books: [],
  total: 0,
  offset: 0,
  selected: new Set(),
  query: "",
  language: "de",
  kind: "ebook",
  sort: "listed",
  hideGrabbed: true,
  category: "",
  musicCategory: "",
  musicQuery: "",
  musicTrack: "",
  musicArtist: "",
  musicAlbum: "",
  musicGenre: "",
  musicYear: "",
  musicFormat: "all",
  musicHint: "",
  historyMedia: "all",
  loading: false,
  playlistByGuid: {},
};

const appEl = document.getElementById("app");
const flashEl = document.getElementById("flash");
const headerMeta = document.getElementById("header-meta");
const pageTitle = document.getElementById("page-title");
const pageSub = document.getElementById("page-sub");
const subnav = document.getElementById("subnav");
const moreSheet = document.getElementById("more-sheet");
let bookListGeneration = 0;
const fallbackQueue = [];
let fallbackActive = 0;
const FALLBACK_LIMIT = 2;

document.querySelectorAll("[data-section]").forEach((button) => {
  button.addEventListener("click", () => {
    openSection(button.dataset.section);
  });
});

document.querySelectorAll("#subnav [data-view]").forEach((button) => {
  button.addEventListener("click", () => {
    setView(button.dataset.view);
  });
});

const moreBtn = document.getElementById("more-btn");
if (moreBtn) moreBtn.addEventListener("click", () => toggleMore(true));
const moreClose = document.getElementById("more-close");
if (moreClose) moreClose.addEventListener("click", () => toggleMore(false));
if (moreSheet) {
  moreSheet.addEventListener("click", (event) => {
    if (event.target === moreSheet) toggleMore(false);
  });
}

function isMusic() {
  return state.media === "music";
}

function isListTab() {
  return state.tab === "current" || state.tab === "books" || state.tab === "music";
}

function itemNoun(plural = false) {
  if (isMusic()) return plural ? "Titel" : "Titel";
  return plural ? "Bücher" : "Buch";
}

function setMedia(media) {
  const next = media === "music" ? "music" : "books";
  state.media = next;
  document.body.classList.toggle("media-music", isMusic());
  document.body.classList.toggle("media-books", !isMusic());
  if (isMusic() && state.tab === "books") state.tab = "current";
  if (!isMusic() && state.tab === "music") state.tab = "current";
}

function searchTab() {
  return isMusic() ? "music" : "books";
}

function setView(view) {
  state.tab = view === "search" ? searchTab() : "current";
  syncChrome();
  loadItems(true);
}

function openSection(section) {
  toggleMore(false);
  if (section === "books" || section === "music") {
    const changed = state.media !== section || !isListTab();
    setMedia(section);
    if (changed) state.tab = "current";
    if (isMusic() && state.tab === "books") state.tab = "current";
    if (!isMusic() && state.tab === "music") state.tab = "current";
    syncChrome();
    if (changed) loadItems(true);
    return;
  }
  state.tab = section;
  syncChrome();
  render();
}

function toggleMore(open) {
  if (!moreSheet) return;
  moreSheet.classList.toggle("hidden", !open);
}

function syncChrome() {
  const section = isListTab() ? state.media : state.tab;
  document.querySelectorAll("[data-section]").forEach((item) => {
    item.classList.toggle("active", item.dataset.section === section);
  });
  const moreActive = ["profile", "users", "settings"].includes(state.tab);
  if (moreBtn) moreBtn.classList.toggle("active", moreActive);
  if (subnav) subnav.hidden = !isListTab();
  document.querySelectorAll("#subnav [data-view]").forEach((item) => {
    const active = item.dataset.view === "search" ? state.tab === searchTab() : state.tab === "current";
    item.classList.toggle("active", active);
  });
  const titles = {
    books: ["Bücher", state.tab === "books" ? "Nach Autor, Titel oder ISBN suchen" : "Neueste Bücher vom Indexer"],
    music: ["Musik", state.tab === "music" ? "Nach Lied, Interpret, Album, Stil oder Jahr suchen" : "Neueste Musik vom Indexer"],
    history: ["Verlauf", "Bereits an SABnzbd übergebene Titel"],
    profile: ["Profil", "Eigenes Konto und Passwort"],
    users: ["Benutzer", "Konten anlegen und verwalten"],
    settings: ["Einstellungen", "Indexer, SABnzbd, Navidrome und Pocket ID"],
  };
  const copy = titles[section] || titles.books;
  if (pageTitle) pageTitle.textContent = copy[0];
  if (pageSub) pageSub.textContent = copy[1];
}

function flash(message, ok = false) {
  flashEl.textContent = message;
  flashEl.classList.toggle("ok", ok);
  flashEl.classList.toggle("hidden", !message);
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const type = response.headers.get("content-type") || "";
  if (type.includes("application/json")) {
    const data = await response.json();
    if (response.status === 401 && data.login) {
      window.location.href = "/login";
      throw new Error("Bitte anmelden");
    }
    if (response.status === 401 && data.setup) {
      window.location.href = "/setup";
      throw new Error("Zuerst einrichten");
    }
    if (!response.ok) {
      const error = new Error(data.error || "Anfrage fehlgeschlagen");
      error.status = response.status;
      error.data = data;
      throw error;
    }
    return data;
  }
  if (!response.ok) throw new Error("Anfrage fehlgeschlagen");
  return response;
}

function isAdmin() {
  return Boolean(state.meta && state.meta.user && state.meta.user.is_admin);
}

function formatSize(bytes) {
  if (!bytes) return "";
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(unit ? 2 : 0)} ${units[unit]}`;
}

function formatWhen(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const delta = Date.now() - date.getTime();
  const minutes = Math.round(delta / 60000);
  if (minutes < 1) return "gerade eben";
  if (minutes < 60) return `vor ${minutes} Minuten`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `vor ${hours} Stunden`;
  const days = Math.round(hours / 24);
  if (days < 14) return `vor ${days} Tagen`;
  return date.toLocaleString("de-CH");
}

function selectedItems() {
  return state.books.filter((item) => state.selected.has(item.guid));
}

function activeCategory() {
  return isMusic() ? state.musicCategory : state.category;
}

async function loadMeta() {
  state.meta = await api("/api/meta");
  const settings = state.meta.settings || {};
  state.language = settings.language || "de";
  state.kind = settings.kind || "ebook";
  state.sort = settings.sort || "listed";
  state.hideGrabbed = settings.hide_grabbed !== false;
  const cats = state.meta.categories || [];
  const musicGuess = cats.find((item) => /^(musik|music)$/i.test(item))
    || cats.find((item) => /musik|music/i.test(item))
    || cats.find((item) => /audio|lidarr/i.test(item))
    || "";
  state.category = settings.sabnzbd_category || cats[0] || "";
  state.musicCategory = settings.sabnzbd_music_category || musicGuess || settings.sabnzbd_category || cats[0] || "";
  const bits = [];
  if (state.meta.user) bits.push(state.meta.user.display_name || state.meta.user.username);
  if (state.meta.indexer_ok) bits.push(state.meta.indexer_title || "Indexer bereit");
  if (state.meta.sabnzbd_ok) bits.push("SABnzbd bereit");
  headerMeta.textContent = bits.join(" · ");
  document.querySelectorAll(".admin-only").forEach((item) => {
    item.hidden = !isAdmin();
  });
}

async function loadItems(reset = false) {
  if (isMusic()) return loadMusic(reset);
  return loadBooks(reset);
}

async function loadBooks(reset = false) {
  bookListGeneration += 1;
  fallbackQueue.length = 0;
  if (reset) {
    state.offset = 0;
    state.selected.clear();
    state.books = [];
    state.total = 0;
  }
  state.loading = true;
  render();
  const current = state.tab === "current";
  const params = new URLSearchParams({
    q: current ? "" : state.query,
    language: state.language,
    kind: state.kind,
    sort: current ? "listed" : state.sort,
    hide_grabbed: state.hideGrabbed ? "1" : "0",
    offset: String(state.offset),
    limit: String((state.meta && state.meta.settings && state.meta.settings.page_size) || 50),
  });
  try {
    const data = await api(`/api/books?${params.toString()}`);
    state.books = data.items || [];
    state.total = data.total || state.books.length;
  } catch (error) {
    state.books = [];
    flash(error.message);
  } finally {
    state.loading = false;
    render();
  }
}

async function loadMusic(reset = false) {
  bookListGeneration += 1;
  fallbackQueue.length = 0;
  if (reset) {
    state.offset = 0;
    state.selected.clear();
    state.books = [];
    state.total = 0;
    state.musicHint = "";
  }
  state.loading = true;
  render();
  const current = state.tab === "current";
  const params = new URLSearchParams({
    q: current ? "" : state.musicQuery,
    track: current ? "" : state.musicTrack,
    artist: current ? "" : state.musicArtist,
    album: current ? "" : state.musicAlbum,
    genre: current ? "" : state.musicGenre,
    year: current ? "" : state.musicYear,
    format: state.musicFormat,
    sort: current ? "listed" : state.sort,
    hide_grabbed: state.hideGrabbed ? "1" : "0",
    offset: String(state.offset),
    limit: String((state.meta && state.meta.settings && state.meta.settings.page_size) || 50),
  });
  try {
    const data = await api(`/api/music?${params.toString()}`);
    state.books = data.items || [];
    state.total = data.total || state.books.length;
    const fallback = data.album_fallback || {};
    state.musicHint = fallback.album
      ? `«${fallback.track || "Dieses Lied"}» ist auf dem Album «${fallback.album}» vorhanden. Im Usenet gibt es keine Einzelveröffentlichung.`
      : "";
  } catch (error) {
    state.books = [];
    state.musicHint = "";
    flash(error.message);
  } finally {
    state.loading = false;
    render();
  }
}

function knownGrabMessage(items) {
  const known = items.filter((item) => item.grabbed);
  if (!known.length) return "";
  const lines = known.map((item) => {
    const when = item.grabbed_when ? ` (${formatWhen(item.grabbed_when)})` : "";
    return `• ${item.title || item.booktitle || item.album || itemNoun()}${when}`;
  });
  return `Diese Titel wurden schon an SABnzbd übergeben:\n\n${lines.join("\n")}\n\nTrotzdem erneut senden?`;
}

function playlistChoice(item) {
  if (!item || !item.guid) return null;
  return state.playlistByGuid[item.guid] || null;
}

function rememberPlaylist(item, choice) {
  if (!item || !item.guid || !choice || !choice.name) return;
  state.playlistByGuid[item.guid] = { id: choice.id || "", name: choice.name };
}

function playlistTag(item) {
  const choice = playlistChoice(item);
  if (!choice || !choice.name) return "";
  return `<span class="tag playlist-tag">Playlist: ${escapeHtml(choice.name)}</span>`;
}

function grabPlaylistSummary(items) {
  if (!isMusic() || !items.length) return "";
  const names = [...new Set(items.map((item) => (playlistChoice(item) || {}).name).filter(Boolean))];
  if (!names.length) return navidromeReady() ? "Keine Playlist gewählt" : "";
  return names.length === 1 ? `Playlist danach: ${names[0]}` : `Playlists danach: ${names.join(", ")}`;
}

function grabSuccessMessage(result, items) {
  const category = result.category ? " · Kategorie " + result.category : "";
  const playlist = grabPlaylistSummary(items);
  return `${result.count} NZB an SABnzbd übergeben${category}${playlist ? " · " + playlist : ""}.`;
}

function itemsWithPlaylist(items) {
  return items.map((item) => {
    const choice = playlistChoice(item);
    if (!choice) return item;
    return { ...item, playlist_id: choice.id || "", playlist_name: choice.name || "" };
  });
}

async function sendGrab(items, force = false) {
  const payloadItems = itemsWithPlaylist(items);
  const result = await api("/api/grab", {
    method: "POST",
    body: JSON.stringify({ items: payloadItems, category: activeCategory(), force }),
  });
  const message = grabSuccessMessage(result, items);
  flash(message, true);
  state.selected.clear();
  await loadItems(false);
  flash(message, true);
  return result;
}

async function grabSelected(items = selectedItems()) {
  if (!items.length) {
    flash("Bitte zuerst einen Titel wählen.");
    return;
  }
  if (isMusic() && navidromeReady()) {
    await openGrabPlaylistDialog(items);
    return;
  }
  let force = false;
  const warning = knownGrabMessage(items);
  if (warning) {
    if (!window.confirm(warning)) return;
    force = true;
  }
  try {
    await sendGrab(items, force);
  } catch (error) {
    if (error.status === 409 && error.data && error.data.confirm) {
      const titles = (error.data.already || []).map((item) => `• ${item.title || "Titel"}`).join("\n");
      if (window.confirm(`Diese Titel wurden schon an SABnzbd übergeben:\n\n${titles}\n\nTrotzdem erneut senden?`)) {
        try {
          await sendGrab(items, true);
          return;
        } catch (retryError) {
          flash(retryError.message);
          return;
        }
      }
      return;
    }
    flash(error.message);
  }
}

async function downloadSelected(items = selectedItems()) {
  if (!items.length) {
    flash("Bitte zuerst einen Titel wählen.");
    return;
  }
  try {
    const response = await fetch("/api/nzb", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items }),
    });
    if (!response.ok) {
      const data = await response.json();
      throw new Error(data.error || "NZB-Download fehlgeschlagen");
    }
    const blob = await response.blob();
    const disposition = response.headers.get("content-disposition") || "";
    const match = disposition.match(/filename="?([^"]+)"?/i);
    const filename = match ? match[1] : (items.length > 1 ? "nzb-auswahl.zip" : "titel.nzb");
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    link.click();
    URL.revokeObjectURL(url);
  } catch (error) {
    flash(error.message);
  }
}

function missingKeysHint() {
  const settings = (state.meta && state.meta.settings) || {};
  const missing = [];
  if (!settings.indexer_api_key_set) missing.push("Indexer-API-Key");
  if (!settings.sabnzbd_api_key_set) missing.push("SABnzbd-API-Key");
  return missing.length ? `<p class="hint">Bitte zuerst ${missing.join(" und ")} in den Einstellungen hinterlegen.</p>` : "";
}

function categorySelect(id) {
  const categories = (state.meta && state.meta.categories) || [];
  const current = activeCategory();
  return `
    <label>SABnzbd-Kategorie
      <select id="${id}">
        <option value="">Standard</option>
        ${categories.map((item) => `<option value="${escapeHtml(item)}" ${item === current ? "selected" : ""}>${escapeHtml(item)}</option>`).join("")}
      </select>
    </label>
  `;
}

function listActions() {
  return `
    <div class="actions">
      <button type="button" class="primary" id="grab-btn">Auswahl an SABnzbd</button>
      <button type="button" id="nzb-btn">NZB / ZIP speichern</button>
      <span class="hint">${state.selected.size} gewählt · ${state.books.length} sichtbar${state.total ? " · " + state.total + " Treffer" : ""}${grabPlaylistSummary(selectedItems()) ? " · " + grabPlaylistSummary(selectedItems()) : ""}</span>
    </div>
  `;
}

function listPager() {
  return `
    <div class="pager" style="margin-top:.8rem">
      <button type="button" id="prev-btn" ${state.offset <= 0 ? "disabled" : ""}>Zurück</button>
      <button type="button" id="next-btn" ${state.books.length === 0 ? "disabled" : ""}>Weitere</button>
    </div>
  `;
}

function bindListChrome() {
  const category = document.getElementById("category");
  if (category) {
    category.onchange = (event) => {
      if (isMusic()) state.musicCategory = event.target.value;
      else state.category = event.target.value;
    };
  }
  const hide = document.getElementById("hide-grabbed");
  if (hide) {
    hide.onchange = (event) => {
      state.hideGrabbed = event.target.checked;
      loadItems(true);
    };
  }
  const grab = document.getElementById("grab-btn");
  if (grab) grab.onclick = () => grabSelected();
  const nzb = document.getElementById("nzb-btn");
  if (nzb) nzb.onclick = () => downloadSelected();
  const prev = document.getElementById("prev-btn");
  if (prev) {
    prev.onclick = () => {
      const limit = (state.meta && state.meta.settings && state.meta.settings.page_size) || 50;
      state.offset = Math.max(0, state.offset - limit);
      loadItems(false);
    };
  }
  const next = document.getElementById("next-btn");
  if (next) {
    next.onclick = () => {
      const limit = (state.meta && state.meta.settings && state.meta.settings.page_size) || 50;
      state.offset += limit;
      loadItems(false);
    };
  }
  bindBookEvents();
}

function musicFormatSelect() {
  return `
    <label>Format
      <select id="music-format">
        <option value="all" ${state.musicFormat === "all" ? "selected" : ""}>Alle Formate</option>
        <option value="mp3" ${state.musicFormat === "mp3" ? "selected" : ""}>MP3</option>
        <option value="lossless" ${state.musicFormat === "lossless" ? "selected" : ""}>Lossless</option>
        <option value="video" ${state.musicFormat === "video" ? "selected" : ""}>Video</option>
        <option value="other" ${state.musicFormat === "other" ? "selected" : ""}>Sonstiges</option>
      </select>
    </label>
  `;
}

function genreChips() {
  const genres = (state.meta && state.meta.genres) || [];
  if (!genres.length) return "";
  return `
    <div class="genre-row">
      <button type="button" data-genre="" class="${state.musicGenre ? "" : "active"}">Alle Stile</button>
      ${genres.map((item) => `<button type="button" data-genre="${escapeHtml(item)}" class="${item === state.musicGenre ? "active" : ""}">${escapeHtml(item)}</button>`).join("")}
    </div>
  `;
}

function renderBooks() {
  const languages = (state.meta && state.meta.languages) || [{ id: "de", name: "Deutsch" }];
  appEl.innerHTML = `
    ${missingKeysHint()}
    <div class="card">
      <div class="toolbar">
        <label class="grow">Suche nach Autor, Titel oder ISBN
          <input id="query" type="search" value="${escapeHtml(state.query)}" placeholder="z. B. Titel, Autor oder 9783..." />
        </label>
        <button type="button" class="primary" id="search-btn">Suchen</button>
        <button type="button" id="clear-btn">Liste</button>
      </div>
      <div class="filters">
        <label>Sprache
          <select id="language">${languages.map((item) => `<option value="${item.id}" ${item.id === state.language ? "selected" : ""}>${escapeHtml(item.name)}</option>`).join("")}</select>
        </label>
        <label>Art
          <select id="kind">
            <option value="ebook" ${state.kind === "ebook" ? "selected" : ""}>Ebook</option>
            <option value="mags" ${state.kind === "mags" ? "selected" : ""}>Magazine</option>
            <option value="comics" ${state.kind === "comics" ? "selected" : ""}>Comics</option>
            <option value="all" ${state.kind === "all" ? "selected" : ""}>Alle Bücher</option>
          </select>
        </label>
        <label>Sortierung
          <select id="sort">
            <option value="listed" ${state.sort === "listed" ? "selected" : ""}>Neu im Indexer</option>
            <option value="published" ${state.sort === "published" ? "selected" : ""}>Erscheinungsdatum</option>
          </select>
        </label>
        ${categorySelect("category")}
        <label class="checkline"><input id="hide-grabbed" type="checkbox" ${state.hideGrabbed ? "checked" : ""} /> Schon geladene ausblenden</label>
      </div>
      ${listActions()}
    </div>
    <div class="book-list" id="book-list">
      ${state.loading ? `<p class="empty">Lade Bücher…</p>` : renderBookRows()}
    </div>
    ${listPager()}
  `;

  document.getElementById("search-btn").onclick = () => {
    state.query = document.getElementById("query").value.trim();
    loadBooks(true);
  };
  document.getElementById("query").addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      state.query = event.target.value.trim();
      loadBooks(true);
    }
  });
  document.getElementById("clear-btn").onclick = () => {
    state.query = "";
    loadBooks(true);
  };
  document.getElementById("language").onchange = (event) => {
    state.language = event.target.value;
    loadBooks(true);
  };
  document.getElementById("kind").onchange = (event) => {
    state.kind = event.target.value;
    loadBooks(true);
  };
  document.getElementById("sort").onchange = (event) => {
    state.sort = event.target.value;
    loadBooks(true);
  };
  bindListChrome();
}

function renderMusicSearch() {
  appEl.innerHTML = `
    ${missingKeysHint()}
    <div class="card">
      <div class="toolbar">
        <label class="grow">Freie Suche
          <input id="music-query" type="search" value="${escapeHtml(state.musicQuery)}" placeholder="z. B. Daft Punk Discovery" />
        </label>
        <button type="button" class="primary" id="search-btn">Suchen</button>
        <button type="button" id="clear-btn">Zurücksetzen</button>
      </div>
      <div class="filters">
        <label>Lied
          <input id="music-track" type="search" value="${escapeHtml(state.musicTrack)}" placeholder="Titel des Liedes" />
        </label>
        <label>Interpret
          <input id="music-artist" type="search" value="${escapeHtml(state.musicArtist)}" placeholder="Band oder Künstler" />
        </label>
        <label>Album
          <input id="music-album" type="search" value="${escapeHtml(state.musicAlbum)}" placeholder="Albumname" />
        </label>
        <label>Stil
          <input id="music-genre" type="search" value="${escapeHtml(state.musicGenre)}" placeholder="z. B. Jazz" />
        </label>
        <label>Jahr
          <input id="music-year" type="search" value="${escapeHtml(state.musicYear)}" placeholder="z. B. 2024" />
        </label>
        ${musicFormatSelect()}
        <label>Sortierung
          <select id="sort">
            <option value="listed" ${state.sort === "listed" ? "selected" : ""}>Neu im Indexer</option>
            <option value="published" ${state.sort === "published" ? "selected" : ""}>Erscheinungsdatum</option>
          </select>
        </label>
        ${categorySelect("category")}
        <label class="checkline"><input id="hide-grabbed" type="checkbox" ${state.hideGrabbed ? "checked" : ""} /> Schon geladene ausblenden</label>
      </div>
      ${genreChips()}
      ${listActions()}
    </div>
    ${state.musicHint ? `<p class="hint">${escapeHtml(state.musicHint)}</p>` : ""}
    <div class="book-list" id="book-list">
      ${state.loading ? `<p class="empty">Lade Musik…</p>` : renderBookRows()}
    </div>
    ${listPager()}
  `;

  const readMusicFields = () => {
    state.musicQuery = document.getElementById("music-query").value.trim();
    state.musicTrack = document.getElementById("music-track").value.trim();
    state.musicArtist = document.getElementById("music-artist").value.trim();
    state.musicAlbum = document.getElementById("music-album").value.trim();
    state.musicGenre = document.getElementById("music-genre").value.trim();
    state.musicYear = document.getElementById("music-year").value.trim();
  };
  document.getElementById("search-btn").onclick = () => {
    readMusicFields();
    loadMusic(true);
  };
  ["music-query", "music-track", "music-artist", "music-album", "music-genre", "music-year"].forEach((id) => {
    document.getElementById(id).addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        readMusicFields();
        loadMusic(true);
      }
    });
  });
  document.getElementById("clear-btn").onclick = () => {
    state.musicQuery = "";
    state.musicTrack = "";
    state.musicArtist = "";
    state.musicAlbum = "";
    state.musicGenre = "";
    state.musicYear = "";
    loadMusic(true);
  };
  document.getElementById("music-format").onchange = (event) => {
    state.musicFormat = event.target.value;
    loadMusic(true);
  };
  document.getElementById("sort").onchange = (event) => {
    state.sort = event.target.value;
    loadMusic(true);
  };
  document.querySelectorAll(".genre-row button").forEach((button) => {
    button.onclick = () => {
      state.musicGenre = button.dataset.genre || "";
      loadMusic(true);
    };
  });
  bindListChrome();
}

function renderBookRows() {
  if (!state.books.length) return `<p class="empty">${isMusic() ? "Keine Musik gefunden. Aktuelle Lieder liegen im Usenet oft nur als Album vor." : "Keine Bücher gefunden."}</p>`;
  return state.books.map((item) => {
    const checked = state.selected.has(item.guid) ? "checked" : "";
    const cover = coverMarkup(item);
    const dateLabel = state.sort === "published" && state.tab !== "current"
      ? (item.publishdate ? formatWhen(item.publishdate) : (item.year || formatWhen(item.pubdate)))
      : formatWhen(item.pubdate);
    const heading = isMusic() ? musicHeading(item) : item.title;
    return `
      <article class="book ${checked ? "selected" : ""} ${item.grabbed ? "grabbed" : ""}" data-guid="${escapeHtml(item.guid)}">
        <input type="checkbox" ${checked} aria-label="${escapeHtml(item.title)}" />
        ${cover}
        <div>
          <h2><button type="button" class="book-title">${escapeHtml(heading || item.title)}</button></h2>
          ${isMusic() && item.contains_track ? `<p class="track-on-album-note">«${escapeHtml(item.contains_track)}» ist auf diesem Album vorhanden.</p>` : ""}
          <div class="meta">
            ${isMusic() && item.artist ? `<span>${escapeHtml(item.artist)}</span>` : ""}
            ${!isMusic() && item.author ? `<span>${escapeHtml(item.author)}</span>` : ""}
            ${isMusic() && item.track && item.track !== heading ? `<span>${escapeHtml(item.track)}</span>` : ""}
            ${item.year ? `<span>${escapeHtml(item.year)}</span>` : ""}
            ${!isMusic() && item.isbn ? `<span>ISBN ${escapeHtml(item.isbn)}</span>` : ""}
            <span>${escapeHtml(dateLabel)}</span>
            ${item.size ? `<span>${formatSize(item.size)}</span>` : ""}
          </div>
          <div class="tags">
            ${item.category ? `<span class="tag">${escapeHtml(item.category)}</span>` : ""}
            ${isMusic() && item.contains_track ? `<span class="tag track-on-album">«${escapeHtml(item.contains_track)}» ist auf diesem Album</span>` : ""}
            ${!isMusic() && item.language ? `<span class="tag">${escapeHtml(item.language)}</span>` : ""}
            ${isMusic() && item.genre ? `<span class="tag">${escapeHtml(shortGenre(item.genre))}</span>` : ""}
            ${isMusic() && item.label ? `<span class="tag">${escapeHtml(item.label)}</span>` : ""}
            ${item.grabbed ? `<span class="tag">schon geladen${item.grabbed_when ? " · " + escapeHtml(formatWhen(item.grabbed_when)) : ""}</span>` : ""}
            ${isMusic() ? playlistTag(item) : ""}
          </div>
        </div>
        <div class="book-actions">
          ${isMusic() ? `<button type="button" class="preview-one">Vorschau</button>` : ""}
          ${isMusic() ? `<button type="button" class="playlist-one">Playlist</button>` : ""}
          <button type="button" class="primary grab-one">An SABnzbd</button>
          <button type="button" class="nzb-one">NZB</button>
        </div>
      </article>
    `;
  }).join("");
}

function bindBookEvents() {
  document.querySelectorAll(".book").forEach((row) => {
    const guid = row.dataset.guid;
    const item = state.books.find((entry) => entry.guid === guid);
    const box = row.querySelector("input[type=checkbox]");
    box.addEventListener("change", () => {
      if (box.checked) state.selected.add(guid);
      else state.selected.delete(guid);
      row.classList.toggle("selected", box.checked);
      const hint = document.querySelector(".actions .hint");
      if (hint) hint.textContent = `${state.selected.size} gewählt · ${state.books.length} sichtbar${state.total ? " · " + state.total + " Treffer" : ""}${grabPlaylistSummary(selectedItems()) ? " · " + grabPlaylistSummary(selectedItems()) : ""}`;
    });
    row.querySelector(".grab-one").onclick = () => grabSelected([item]);
    row.querySelector(".nzb-one").onclick = () => downloadSelected([item]);
    const previewBtn = row.querySelector(".preview-one");
    if (previewBtn && item) previewBtn.onclick = () => openMusicPreview(previewItem(item));
    const playlistBtn = row.querySelector(".playlist-one");
    if (playlistBtn && item) playlistBtn.onclick = () => openNavidromePlaylist(item);
    const titleBtn = row.querySelector(".book-title");
    if (titleBtn && item) titleBtn.onclick = () => openBookDetails(item, row.querySelector("img.cover"));
    const wrap = row.querySelector(".cover-wrap");
    const cover = row.querySelector("img.cover");
    if (wrap && item) {
      wrap.dataset.guid = item.guid || "";
      if (item.cover) wrap.dataset.source = item.cover;
      wrap.addEventListener("click", (event) => {
        event.preventDefault();
        restartCoverSearch(wrap, item);
      });
    }
    if (cover) {
      cover.addEventListener("error", () => {
        if (item && item.cover_fallback && wrap) {
          wrap.dataset.fallback = item.cover_fallback;
          wrap.dataset.queued = "";
          setCoverStatus(wrap, "search");
          enqueueFallbackCover(wrap);
          return;
        }
        if (wrap) setCoverStatus(wrap, "missing");
        else {
          const placeholder = document.createElement("div");
          placeholder.className = "cover placeholder missing";
          placeholder.textContent = "Kein Cover";
          cover.replaceWith(placeholder);
        }
      });
      bindCoverPreview(wrap);
    } else if (wrap && wrap.dataset.fallback) {
      enqueueFallbackCover(wrap);
    }
  });
}

function coverMarkup(item) {
  const source = item.cover ? ` data-source="${escapeHtml(item.cover)}"` : "";
  if (item.cover_proxy) {
    return `<span class="cover-wrap"${source} title="Cover neu suchen"><img class="cover" src="${escapeHtml(item.cover_proxy)}" alt="" decoding="async" /><img class="cover-preview" alt="" /></span>`;
  }
  if (item.cover_fallback || item.title) {
    const fallback = item.cover_fallback ? ` data-fallback="${escapeHtml(item.cover_fallback)}"` : "";
    const status = item.cover_fallback ? "searching" : "missing";
    const label = item.cover_fallback ? "Suche…" : "Kein Cover";
    return `<span class="cover-wrap"${fallback}${source} title="Cover neu suchen"><div class="cover placeholder ${status}">${label}</div><img class="cover-preview" alt="" /></span>`;
  }
  return `<div class="cover placeholder missing">Kein Cover</div>`;
}

function restartCoverSearch(wrap, item) {
  if (!wrap || !item) return;
  const previous = wrap.querySelector("img.cover");
  wrap.dataset.previous = previous && previous.src ? previous.src : "";
  const params = new URLSearchParams();
  if (item.title) params.set("t", item.title);
  if (item.guid) params.set("guid", item.guid);
  if (item.isbn) params.set("isbn", item.isbn);
  if (item.media === "music" || isMusic()) {
    params.set("media", "music");
    if (item.artist) params.set("artist", item.artist);
    if (item.album) params.set("album", item.album);
  }
  if (item.cover) params.set("u", item.cover);
  if (wrap.dataset.source) params.set("skip", wrap.dataset.source);
  params.set("refresh", "1");
  params.set("r", String(Date.now()));
  wrap.dataset.fallback = `/api/cover?${params.toString()}`;
  wrap.dataset.queued = "";
  wrap.dataset.search = String((Number(wrap.dataset.search) || 0) + 1);
  wrap.classList.remove("enlarged");
  setCoverStatus(wrap, "search");
  enqueueFallbackCover(wrap);
}

function setCoverStatus(wrap, status) {
  if (!wrap) return;
  const current = wrap.querySelector("img.cover, .cover.placeholder");
  const placeholder = document.createElement("div");
  placeholder.className = `cover placeholder ${status === "search" ? "searching" : "missing"}`;
  placeholder.textContent = status === "search" ? "Suche…" : "Kein Cover";
  if (current) current.replaceWith(placeholder);
  else wrap.prepend(placeholder);
}

function applyLoadedCover(wrap, src) {
  const current = wrap.querySelector("img.cover, .cover.placeholder");
  const img = document.createElement("img");
  img.className = "cover";
  img.alt = "";
  img.decoding = "async";
  img.src = src;
  img.addEventListener("error", () => {
    setCoverStatus(wrap, "missing");
  });
  if (current) current.replaceWith(img);
  else wrap.prepend(img);
  wrap.removeAttribute("data-fallback");
  wrap.removeAttribute("data-previous");
  bindCoverPreview(wrap);
}

function enqueueFallbackCover(wrap) {
  if (!wrap || wrap.dataset.queued === "1") return;
  wrap.dataset.queued = "1";
  fallbackQueue.push({ wrap, generation: bookListGeneration });
  pumpFallbackQueue();
}

function pumpFallbackQueue() {
  while (fallbackActive < FALLBACK_LIMIT && fallbackQueue.length) {
    const job = fallbackQueue.shift();
    if (!job || job.generation !== bookListGeneration || !job.wrap.isConnected) continue;
    fallbackActive += 1;
    loadFallbackCover(job.wrap, job.generation).finally(() => {
      fallbackActive -= 1;
      pumpFallbackQueue();
    });
  }
}

function failCoverSearch(wrap) {
  wrap.removeAttribute("data-fallback");
  if (wrap.dataset.previous) {
    applyLoadedCover(wrap, wrap.dataset.previous);
    return;
  }
  setCoverStatus(wrap, "missing");
}

async function loadFallbackCover(wrap, generation) {
  const src = wrap.dataset.fallback;
  if (!src) return;
  const searchId = wrap.dataset.search || "";
  if (generation === bookListGeneration && wrap.isConnected) setCoverStatus(wrap, "search");
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 120000);
  try {
    const response = await fetch(src, { credentials: "same-origin", signal: controller.signal });
    if (generation !== bookListGeneration || !wrap.isConnected) return;
    if (searchId && wrap.dataset.search !== searchId) return;
    if (response.status === 503) {
      wrap.dataset.queued = "";
      setTimeout(() => {
        if (generation === bookListGeneration && wrap.isConnected) enqueueFallbackCover(wrap);
      }, 800);
      return;
    }
    if (!response.ok) {
      failCoverSearch(wrap);
      return;
    }
    const blob = await response.blob();
    if (!blob.type.startsWith("image/")) {
      failCoverSearch(wrap);
      return;
    }
    const source = response.headers.get("X-Cover-Source");
    if (source) wrap.dataset.source = source;
    applyLoadedCover(wrap, URL.createObjectURL(blob));
  } catch (_error) {
    if (generation === bookListGeneration && wrap.isConnected && (!searchId || wrap.dataset.search === searchId)) {
      failCoverSearch(wrap);
    }
  } finally {
    clearTimeout(timer);
  }
}

function detailRow(label, value) {
  if (!value) return "";
  return `<div><dt>${escapeHtml(label)}</dt><dd>${escapeHtml(value)}</dd></div>`;
}

function closeBookDetails() {
  const modal = document.getElementById("details-modal");
  if (modal) modal.remove();
}

function closeMusicPreview() {
  const modal = document.getElementById("preview-modal");
  if (!modal) return;
  const audio = modal.querySelector("audio");
  if (audio) {
    audio.pause();
    audio.removeAttribute("src");
    audio.load();
  }
  modal.remove();
}

function previewItem(item) {
  const album = String((item && item.album) || "").trim();
  const track = chosenTrack(item) || String((item && item.track) || "").trim();
  return {
    ...item,
    track,
    artist: (item && (item.artist || item.author)) || "",
    album,
    title: (item && item.title) || "",
  };
}

function closeNavidromePlaylist() {
  const modal = document.getElementById("playlist-modal");
  if (modal) modal.remove();
}

function chosenTrack(item) {
  return String(
    (item && (item.contains_track || item.track))
    || (state.tab === "music" ? state.musicTrack : "")
    || ""
  ).trim();
}

function navidromeReady() {
  return Boolean(state.meta && state.meta.navidrome_ok);
}

function playlistListMarkup(playlists, selectedId) {
  if (!playlists.length) return `<p class="hint">Noch keine Playlist in Navidrome. Lege unten eine neue an.</p>`;
  return `<div class="playlist-list" role="radiogroup" aria-label="Vorhandene Playlist">${playlists.map((entry) => {
    const checked = Boolean(selectedId && entry.id === selectedId);
    const count = entry.song_count ? `${entry.song_count} Lieder` : "";
    return `
      <label class="playlist-option${checked ? " selected" : ""}">
        <input type="radio" name="playlist-id" value="${escapeHtml(entry.id)}" ${checked ? "checked" : ""} />
        <span class="playlist-option-text">
          <span class="playlist-option-name">${escapeHtml(entry.name)}</span>
          ${count ? `<span class="playlist-option-count">${escapeHtml(count)}</span>` : ""}
        </span>
      </label>
    `;
  }).join("")}</div>`;
}

function bindPlaylistOptions(root) {
  const sync = () => {
    root.querySelectorAll(".playlist-option").forEach((row) => {
      const input = row.querySelector("input[type=radio]");
      row.classList.toggle("selected", Boolean(input && input.checked));
    });
    const picked = root.querySelector(".playlist-picked");
    const choice = readPlaylistChoice(root);
    if (picked) {
      picked.textContent = choice && choice.name
        ? `Gewählt: ${choice.name}`
        : "Noch keine Playlist gewählt.";
    }
  };
  root.querySelectorAll(".playlist-option").forEach((row) => {
    row.addEventListener("click", () => {
      const input = row.querySelector("input[type=radio]");
      if (input) input.checked = true;
      const newInput = root.querySelector("#playlist-new, #grab-playlist-new, #preview-playlist-new");
      if (newInput) newInput.value = "";
      sync();
    });
    const input = row.querySelector("input[type=radio]");
    if (input) input.addEventListener("change", sync);
  });
  const newInput = root.querySelector("#playlist-new, #grab-playlist-new, #preview-playlist-new");
  if (newInput) {
    newInput.addEventListener("input", () => {
      if (newInput.value.trim()) {
        root.querySelectorAll("input[name=playlist-id]").forEach((input) => {
          input.checked = false;
        });
      }
      sync();
    });
  }
  sync();
}

function readPlaylistChoice(root) {
  const newField = root.querySelector("#playlist-new, #grab-playlist-new, #preview-playlist-new");
  const newName = newField ? newField.value.trim() : "";
  if (newName) return { id: "", name: newName, isNew: true };
  const chosen = root.querySelector("input[name=playlist-id]:checked");
  if (!chosen) return null;
  const row = chosen.closest(".playlist-option");
  const nameEl = row ? row.querySelector(".playlist-option-name") : null;
  return { id: chosen.value, name: nameEl ? nameEl.textContent.trim() : "", isNew: false };
}

function closeGrabPlaylist() {
  const modal = document.getElementById("grab-playlist-modal");
  if (modal) modal.remove();
}

async function loadPlaylistChoices() {
  const data = await api("/api/navidrome/playlists");
  return data.items || [];
}

async function openGrabPlaylistDialog(items) {
  closeBookDetails();
  closeMusicPreview();
  closeNavidromePlaylist();
  closeGrabPlaylist();
  const remembered = items.length === 1 ? playlistChoice(items[0]) : null;
  const shared = items.length > 1 && items.every((item) => {
    const choice = playlistChoice(item);
    return choice && rememberedName(items) === choice.name;
  }) ? playlistChoice(items[0]) : remembered;
  const modal = document.createElement("div");
  modal.id = "grab-playlist-modal";
  modal.className = "modal";
  modal.innerHTML = `
    <div class="modal-card playlist-card" role="dialog" aria-modal="true" aria-labelledby="grab-playlist-title">
      <div class="modal-head">
        <h2 id="grab-playlist-title">An SABnzbd senden</h2>
        <button type="button" class="ghost modal-close">Schliessen</button>
      </div>
      <p class="hint">Lade Playlists…</p>
    </div>
  `;
  document.body.appendChild(modal);
  modal.addEventListener("click", (event) => {
    if (event.target === modal) closeGrabPlaylist();
  });
  modal.querySelector(".modal-close").onclick = closeGrabPlaylist;
  const onKey = (event) => {
    if (event.key === "Escape") {
      closeGrabPlaylist();
      document.removeEventListener("keydown", onKey);
    }
  };
  document.addEventListener("keydown", onKey);
  let playlists = [];
  try {
    playlists = await loadPlaylistChoices();
  } catch (error) {
    if (!document.getElementById("grab-playlist-modal")) return;
    modal.querySelector(".modal-card").innerHTML = `
      <div class="modal-head">
        <h2 id="grab-playlist-title">An SABnzbd senden</h2>
        <button type="button" class="ghost modal-close">Schliessen</button>
      </div>
      <p class="hint">${escapeHtml(error.message)}</p>
      <div class="actions" style="margin-top:.8rem">
        <button type="button" class="primary" id="grab-without-playlist">Trotzdem an SABnzbd</button>
      </div>
    `;
    modal.querySelector(".modal-close").onclick = closeGrabPlaylist;
    document.getElementById("grab-without-playlist").onclick = async () => {
      closeGrabPlaylist();
      await finishGrab(items);
    };
    return;
  }
  if (!document.getElementById("grab-playlist-modal")) return;
  const selectedId = shared && shared.id ? shared.id : (playlists.length === 1 ? playlists[0].id : "");
  const titles = items.map((item) => item.track || item.contains_track || item.title || "Titel");
  modal.querySelector(".modal-card").innerHTML = `
    <div class="modal-head">
      <h2 id="grab-playlist-title">An SABnzbd senden</h2>
      <button type="button" class="ghost modal-close">Schliessen</button>
    </div>
    <p class="hint">Es wird nur der gewählte Titel übergeben, nicht das ganze Album. Die Playlist gilt danach für dieses Lied.</p>
    <p class="playlist-picked">${shared && shared.name ? `Gewählt: ${escapeHtml(shared.name)}` : "Noch keine Playlist gewählt."}</p>
    <div class="playlist-form">
      <p class="hint">${titles.map((title) => escapeHtml(title)).join(" · ")}</p>
      <fieldset class="playlist-choice">
        <legend>Vorhandene Playlist</legend>
        ${playlistListMarkup(playlists, selectedId)}
      </fieldset>
      <label>Neue Playlist
        <input id="grab-playlist-new" type="text" placeholder="Name der neuen Playlist" value="${shared && !shared.id ? escapeHtml(shared.name) : ""}" />
      </label>
    </div>
    <div class="actions" style="margin-top:.8rem">
      <button type="button" class="primary" id="grab-playlist-send">An SABnzbd</button>
    </div>
  `;
  modal.querySelector(".modal-close").onclick = closeGrabPlaylist;
  bindPlaylistOptions(modal);
  document.getElementById("grab-playlist-send").onclick = async () => {
    const choice = readPlaylistChoice(modal);
    if (choice) items.forEach((item) => rememberPlaylist(item, choice));
    closeGrabPlaylist();
    await finishGrab(items);
  };
}

function rememberedName(items) {
  const names = [...new Set(items.map((item) => (playlistChoice(item) || {}).name).filter(Boolean))];
  return names.length === 1 ? names[0] : "";
}

async function finishGrab(items) {
  let force = false;
  const warning = knownGrabMessage(items);
  if (warning) {
    if (!window.confirm(warning)) return { ok: false, cancelled: true };
    force = true;
  }
  try {
    const result = await sendGrab(items, force);
    return { ok: true, result, message: grabSuccessMessage(result, items) };
  } catch (error) {
    if (error.status === 409 && error.data && error.data.confirm) {
      const titles = (error.data.already || []).map((item) => `• ${item.title || "Titel"}`).join("\n");
      if (window.confirm(`Diese Titel wurden schon an SABnzbd übergeben:\n\n${titles}\n\nTrotzdem erneut senden?`)) {
        try {
          const result = await sendGrab(items, true);
          return { ok: true, result, message: grabSuccessMessage(result, items) };
        } catch (retryError) {
          flash(retryError.message);
          return { ok: false, message: retryError.message };
        }
      }
      return { ok: false, cancelled: true };
    }
    flash(error.message);
    return { ok: false, message: error.message };
  }
}

async function openNavidromePlaylist(item) {
  closeBookDetails();
  closeMusicPreview();
  closeNavidromePlaylist();
  const modal = document.createElement("div");
  modal.id = "playlist-modal";
  modal.className = "modal";
  modal.innerHTML = `
    <div class="modal-card playlist-card" role="dialog" aria-modal="true" aria-labelledby="playlist-title">
      <div class="modal-head">
        <h2 id="playlist-title">Zu Navidrome-Playlist</h2>
        <button type="button" class="ghost modal-close">Schliessen</button>
      </div>
      <p class="hint">Lade Playlists…</p>
    </div>
  `;
  document.body.appendChild(modal);
  modal.addEventListener("click", (event) => {
    if (event.target === modal) closeNavidromePlaylist();
  });
  modal.querySelector(".modal-close").onclick = closeNavidromePlaylist;
  const onKey = (event) => {
    if (event.key === "Escape") {
      closeNavidromePlaylist();
      document.removeEventListener("keydown", onKey);
    }
  };
  document.addEventListener("keydown", onKey);
  if (!navidromeReady()) {
    const admin = isAdmin();
    modal.querySelector(".modal-card").innerHTML = `
      <div class="modal-head">
        <h2 id="playlist-title">Zu Navidrome-Playlist</h2>
        <button type="button" class="ghost modal-close">Schliessen</button>
      </div>
      <p class="hint">${admin
        ? "Bitte zuerst Navidrome in den Einstellungen hinterlegen: URL, Benutzername und Passwort."
        : "Navidrome ist noch nicht eingerichtet. Bitte einen Administrator fragen."}</p>
    `;
    modal.querySelector(".modal-close").onclick = closeNavidromePlaylist;
    return;
  }
  let playlists = [];
  try {
    const data = await api("/api/navidrome/playlists");
    playlists = data.items || [];
  } catch (error) {
    if (!document.getElementById("playlist-modal")) return;
    modal.querySelector(".modal-card").innerHTML = `
      <div class="modal-head">
        <h2 id="playlist-title">Zu Navidrome-Playlist</h2>
        <button type="button" class="ghost modal-close">Schliessen</button>
      </div>
      <p class="hint">${escapeHtml(error.message)}</p>
    `;
    modal.querySelector(".modal-close").onclick = closeNavidromePlaylist;
    return;
  }
  if (!document.getElementById("playlist-modal")) return;
  const track = chosenTrack(item);
  const artist = String(item.artist || state.musicArtist || "").trim();
  const album = String(item.album || "").trim();
  const remembered = playlistChoice(item);
  const selectedId = remembered && remembered.id ? remembered.id : (playlists.length === 1 ? playlists[0].id : "");
  modal.querySelector(".modal-card").innerHTML = `
    <div class="modal-head">
      <h2 id="playlist-title">Zu Navidrome-Playlist</h2>
      <button type="button" class="ghost modal-close">Schliessen</button>
    </div>
    <p class="hint">Es wird nur dieses Lied hinzugefügt, nicht das ganze Album. Das Lied muss schon in der Navidrome-Bibliothek sein.</p>
    <p class="playlist-picked">${remembered && remembered.name ? `Gewählt: ${escapeHtml(remembered.name)}` : "Noch keine Playlist gewählt."}</p>
    <div class="playlist-form">
      <label>Lied
        <input id="playlist-track" type="text" value="${escapeHtml(track)}" placeholder="Titel des Liedes" />
      </label>
      <label>Interpret
        <input id="playlist-artist" type="text" value="${escapeHtml(artist)}" placeholder="Band oder Künstler" />
      </label>
      ${album ? `<p class="hint">Album: ${escapeHtml(album)}</p>` : ""}
      <fieldset class="playlist-choice">
        <legend>Vorhandene Playlist</legend>
        ${playlistListMarkup(playlists, selectedId)}
      </fieldset>
      <label>Neue Playlist
        <input id="playlist-new" type="text" placeholder="Name der neuen Playlist" value="${remembered && !remembered.id ? escapeHtml(remembered.name) : ""}" />
      </label>
    </div>
    <div class="actions" style="margin-top:.8rem">
      <button type="button" id="playlist-keep">Für Download merken</button>
      <button type="button" class="primary" id="playlist-add">Hinzufügen</button>
    </div>
  `;
  modal.querySelector(".modal-close").onclick = closeNavidromePlaylist;
  bindPlaylistOptions(modal);
  document.getElementById("playlist-keep").onclick = () => {
    const choice = readPlaylistChoice(modal);
    if (!choice) {
      flash("Bitte eine Playlist wählen oder einen neuen Namen eingeben.");
      return;
    }
    rememberPlaylist(item, choice);
    closeNavidromePlaylist();
    render();
    flash(`Playlist «${choice.name}» ist für dieses Lied gemerkt.`, true);
  };
  document.getElementById("playlist-add").onclick = async () => {
    const song = document.getElementById("playlist-track").value.trim();
    const songArtist = document.getElementById("playlist-artist").value.trim();
    const choice = readPlaylistChoice(modal);
    if (!song) {
      flash("Bitte den Liedtitel angeben. Es wird nur ein einzelnes Lied hinzugefügt, nicht das ganze Album.");
      return;
    }
    if (!choice) {
      flash("Bitte eine Playlist wählen oder einen neuen Namen eingeben.");
      return;
    }
    rememberPlaylist(item, choice);
    try {
      const result = await api("/api/navidrome/playlist", {
        method: "POST",
        body: JSON.stringify({
          track: song,
          artist: songArtist,
          album,
          playlist_id: choice.isNew ? "" : choice.id,
          playlist_name: choice.isNew ? choice.name : "",
        }),
      });
      closeNavidromePlaylist();
      render();
      const songLabel = (result.song && result.song.title) || song;
      const listLabel = result.playlist_name || choice.name || "Playlist";
      flash(`«${songLabel}» ist jetzt in «${listLabel}».`, true);
    } catch (error) {
      render();
      flash(`${error.message} Die Playlist «${choice.name}» bleibt für den Download gemerkt.`);
    }
  };
}

function previewEmbedUrl(embed) {
  try {
    const url = new URL(embed, window.location.origin);
    if (url.hostname.includes("youtube")) {
      url.searchParams.set("origin", window.location.origin);
      url.searchParams.set("playsinline", "1");
    }
    return url.toString();
  } catch (_error) {
    return embed;
  }
}

async function openMusicPreview(item) {
  const preview = previewItem(item || {});
  closeBookDetails();
  closeMusicPreview();
  const modal = document.createElement("div");
  modal.id = "preview-modal";
  modal.className = "modal";
  modal.innerHTML = `
    <div class="modal-card preview-card" role="dialog" aria-modal="true" aria-labelledby="preview-title">
      <div class="modal-head">
        <h2 id="preview-title">Vorschau</h2>
        <button type="button" class="ghost modal-close">Schliessen</button>
      </div>
      <p class="hint">Suche die Apple-Music-Vorschau…</p>
    </div>
  `;
  document.body.appendChild(modal);
  modal.addEventListener("click", (event) => {
    if (event.target === modal) closeMusicPreview();
  });
  modal.querySelector(".modal-close").onclick = closeMusicPreview;
  const onKey = (event) => {
    if (event.key === "Escape") {
      closeMusicPreview();
      document.removeEventListener("keydown", onKey);
    }
  };
  document.addEventListener("keydown", onKey);
  const params = new URLSearchParams();
  if (preview.title) params.set("title", preview.title);
  if (preview.artist) params.set("artist", preview.artist);
  if (preview.album) params.set("album", preview.album);
  if (preview.track) params.set("track", preview.track);
  let data = {};
  try {
    data = await api(`/api/music/preview?${params.toString()}`);
  } catch (error) {
    if (!document.getElementById("preview-modal")) return;
    modal.querySelector(".modal-card").innerHTML = `
      <div class="modal-head">
        <h2 id="preview-title">Vorschau</h2>
        <button type="button" class="ghost modal-close">Schliessen</button>
      </div>
      <p class="hint">${escapeHtml(error.message)}</p>
    `;
    modal.querySelector(".modal-close").onclick = closeMusicPreview;
    return;
  }
  if (!document.getElementById("preview-modal")) return;
  if (data.source === "apple" && data.kind === "album") {
    renderAppleAlbumPreview(modal, data, preview);
    return;
  }
  if (data.source === "apple") {
    renderApplePreview(modal, data, preview);
    return;
  }
  renderYoutubePreview(modal, data, preview);
}

function previewSongChoice(track, artist, album) {
  return {
    track: String(track || "").trim(),
    artist: String(artist || "").trim(),
    album: String(album || "").trim(),
  };
}

function previewDownloadMarkup(song) {
  if (!song || !song.track) return "";
  return `
    <div class="preview-song-download" id="preview-song-download">
      <div class="actions">
        <button type="button" class="primary" id="preview-download-song">Dieses Lied herunterladen</button>
      </div>
      <p class="hint">Lädt nur «${escapeHtml(song.track)}». Eine Playlist kannst du danach wählen.</p>
      <div id="preview-download-panel"></div>
    </div>
  `;
}

function bindPreviewDownload(modal, song) {
  const button = modal.querySelector("#preview-download-song");
  if (!button || !song || !song.track) return;
  button.onclick = () => openPreviewSongDownload(modal, song);
}

async function openPreviewSongDownload(modal, song) {
  const panel = modal.querySelector("#preview-download-panel");
  const button = modal.querySelector("#preview-download-song");
  if (!panel) return;
  if (button) button.disabled = true;
  panel.innerHTML = `<p class="hint">Suche «${escapeHtml(song.track)}»…</p>`;
  const params = new URLSearchParams({
    artist: song.artist || "",
    track: song.track || "",
    album: song.album || "",
    format: state.musicFormat || "all",
  });
  try {
    const data = await api(`/api/music/song?${params.toString()}`);
    let playlists = [];
    if (navidromeReady()) {
      try {
        playlists = await loadPlaylistChoices();
      } catch (_error) {
        playlists = [];
      }
    }
    if (!document.getElementById("preview-modal")) return;
    renderPreviewSongDownload(modal, song, data, playlists);
  } catch (error) {
    if (!document.getElementById("preview-modal")) return;
    panel.innerHTML = `<p class="hint">${escapeHtml(error.message)}</p>`;
  } finally {
    const current = modal.querySelector("#preview-download-song");
    if (current) current.disabled = false;
  }
}

function setPreviewGrabStatus(panel, message, ok = false, busy = false) {
  const status = panel && panel.querySelector("#preview-grab-status");
  if (!status) return;
  status.textContent = message || "";
  status.classList.toggle("hidden", !message);
  status.classList.toggle("ok", Boolean(ok));
  status.classList.toggle("busy", Boolean(busy));
}

function renderPreviewSongDownload(modal, song, data, playlists) {
  const panel = modal.querySelector("#preview-download-panel");
  if (!panel) return;
  const items = data.items || [];
  const selectedId = items.length === 1 ? items[0].guid : "";
  const playlistBlock = navidromeReady()
    ? `
      <p class="playlist-picked">Noch keine Playlist gewählt.</p>
      <div class="playlist-form">
        <fieldset class="playlist-choice">
          <legend>Playlist für «${escapeHtml(song.track)}»</legend>
          ${playlistListMarkup(playlists, "")}
        </fieldset>
        <label>Neue Playlist
          <input id="preview-playlist-new" type="text" placeholder="Name der neuen Playlist" />
        </label>
      </div>
    `
    : "";
  panel.innerHTML = `
    <p class="hint">${escapeHtml(data.hint || "")}</p>
    ${items.length ? `
      <div class="preview-release-list" role="radiogroup" aria-label="Veröffentlichung für dieses Lied">
        ${items.map((entry) => `
          <label class="preview-release${entry.guid === selectedId ? " selected" : ""}">
            <input type="radio" name="preview-release" value="${escapeHtml(entry.guid || "")}" ${entry.guid === selectedId ? "checked" : ""} />
            <span>
              <strong>${escapeHtml(entry.album || entry.title || "Titel")}</strong>
              <span>${escapeHtml([entry.artist, entry.track || entry.contains_track, entry.size ? formatSize(entry.size) : "", entry.grabbed ? "schon geladen" : ""].filter(Boolean).join(" · "))}</span>
            </span>
          </label>
        `).join("")}
      </div>
    ` : ""}
    ${playlistBlock}
    ${items.length ? `
      <div class="actions">
        <button type="button" class="primary" id="preview-song-grab">An SABnzbd</button>
        <button type="button" id="preview-song-nzb">NZB speichern</button>
      </div>
      <p id="preview-grab-status" class="preview-grab-status hidden" role="status"></p>
    ` : ""}
  `;
  const syncRelease = () => {
    panel.querySelectorAll(".preview-release").forEach((row) => {
      const input = row.querySelector("input[type=radio]");
      row.classList.toggle("selected", Boolean(input && input.checked));
    });
  };
  panel.querySelectorAll(".preview-release").forEach((row) => {
    row.addEventListener("click", () => {
      const input = row.querySelector("input[type=radio]");
      if (input) input.checked = true;
      syncRelease();
    });
  });
  if (navidromeReady()) bindPlaylistOptions(panel);
  const chosenItem = () => {
    const picked = panel.querySelector("input[name=preview-release]:checked");
    if (!picked) return null;
    return items.find((entry) => entry.guid === picked.value) || null;
  };
  const grab = panel.querySelector("#preview-song-grab");
  if (grab) {
    grab.onclick = async () => {
      const chosen = chosenItem();
      if (!chosen) {
        setPreviewGrabStatus(panel, "Bitte zuerst eine Veröffentlichung wählen.", false);
        return;
      }
      const choice = navidromeReady() ? readPlaylistChoice(panel) : null;
      if (choice) rememberPlaylist(chosen, choice);
      grab.disabled = true;
      setPreviewGrabStatus(panel, `Sende «${song.track}» an SABnzbd…`, false, true);
      const outcome = await finishGrab([chosen]);
      if (!document.getElementById("preview-modal")) return;
      if (outcome && outcome.ok) {
        const playlist = playlistChoice(chosen);
        const extra = playlist && playlist.name ? ` Playlist danach: ${playlist.name}.` : "";
        setPreviewGrabStatus(
          panel,
          `«${song.track}» wurde an SABnzbd gesendet und wird heruntergeladen.${extra}`,
          true
        );
        const nzb = panel.querySelector("#preview-song-nzb");
        if (nzb) nzb.disabled = true;
        return;
      }
      grab.disabled = false;
      if (outcome && outcome.cancelled) {
        setPreviewGrabStatus(panel, "", false);
        return;
      }
      setPreviewGrabStatus(panel, (outcome && outcome.message) || "Senden an SABnzbd fehlgeschlagen.", false);
    };
  }
  const nzb = panel.querySelector("#preview-song-nzb");
  if (nzb) {
    nzb.onclick = async () => {
      const chosen = chosenItem();
      if (!chosen) {
        flash("Bitte zuerst eine Veröffentlichung wählen.");
        return;
      }
      await downloadSelected([chosen]);
    };
  }
}

function renderAppleAlbumPreview(modal, data, item) {
  const tracks = data.tracks || [];
  let index = Number.isInteger(data.selected) ? data.selected : 0;
  if (index < 0 || index >= tracks.length) index = 0;
  const renderAlbum = (autoplay = false) => {
    const current = tracks[index] || {};
    const artist = data.artist || item.artist || "";
    const album = data.album || data.title || item.album || "";
    modal.querySelector(".modal-card").innerHTML = `
      <div class="modal-head">
        <h2 id="preview-title">${escapeHtml(album || "Vorschau")}</h2>
        <button type="button" class="ghost modal-close">Schliessen</button>
      </div>
      <div class="preview-apple">
        ${data.artwork ? `<img class="preview-artwork" src="${escapeHtml(data.artwork)}" alt="" />` : ""}
        <div>
          <p class="preview-apple-meta">${escapeHtml(artist)}</p>
          <p class="hint">Album mit ${tracks.length} Titeln. Wähle ein Lied zum Prüfen. Jede Vorschau dauert 30 Sekunden.</p>
          ${current.preview_url ? `<audio class="preview-audio" controls preload="auto" src="${escapeHtml(current.preview_url)}"${autoplay ? " autoplay" : ""}></audio>` : `<p class="hint">Für «${escapeHtml(current.title || "dieses Lied")}» gibt es keine Vorschau.</p>`}
        </div>
      </div>
      <ol class="preview-track-list">
        ${tracks.map((track, trackIndex) => `
          <li>
            <button type="button" class="preview-track ${trackIndex === index ? "selected" : ""} ${track.highlight ? "highlight" : ""}" data-index="${trackIndex}">
              <span class="preview-track-num">${escapeHtml(String(track.number || trackIndex + 1))}</span>
              <span class="preview-track-name">${escapeHtml(track.title || "Titel")}${track.highlight ? " · gesucht" : ""}</span>
              <span class="preview-track-state">${track.preview_url ? "Vorschau" : "Keine Vorschau"}</span>
            </button>
          </li>
        `).join("")}
      </ol>
      ${current.embed ? `<iframe class="preview-frame preview-frame-apple" src="${escapeHtml(current.embed)}" title="Apple-Music-Vorschau" allow="autoplay *; encrypted-media *; clipboard-write" sandbox="allow-forms allow-popups allow-same-origin allow-scripts allow-storage-access-by-user-activation allow-top-navigation-by-user-activation"></iframe>` : ""}
      ${previewDownloadMarkup(previewSongChoice(current.title, current.artist || artist, album))}
      <div class="actions" style="margin-top:.8rem">
        ${current.url || data.url ? `<a class="btn" href="${escapeHtml(current.url || data.url)}" target="_blank" rel="noopener">Auf Apple Music öffnen</a>` : ""}
      </div>
    `;
    modal.querySelector(".modal-close").onclick = closeMusicPreview;
    bindPreviewDownload(modal, previewSongChoice(current.title, current.artist || artist, album));
    modal.querySelectorAll(".preview-track").forEach((button) => {
      button.onclick = () => {
        const next = Number(button.dataset.index);
        if (!Number.isInteger(next) || next === index) return;
        const audio = modal.querySelector("audio");
        if (audio) audio.pause();
        index = next;
        renderAlbum(true);
        const nextAudio = modal.querySelector("audio");
        if (nextAudio) {
          const play = nextAudio.play();
          if (play && typeof play.catch === "function") play.catch(() => {});
        }
      };
    });
  };
  renderAlbum();
}

function renderApplePreview(modal, data, item) {
  const title = data.title || item.track || "Vorschau";
  const artist = data.artist || item.artist || "";
  const album = data.album || item.album || "";
  modal.querySelector(".modal-card").innerHTML = `
    <div class="modal-head">
      <h2 id="preview-title">${escapeHtml(title)}</h2>
      <button type="button" class="ghost modal-close">Schliessen</button>
    </div>
    <div class="preview-apple">
      ${data.artwork ? `<img class="preview-artwork" src="${escapeHtml(data.artwork)}" alt="" />` : ""}
      <div>
        <p class="preview-apple-meta">${escapeHtml([artist, album].filter(Boolean).join(" · "))}</p>
        <p class="hint">Offizielle 30-Sekunden-Vorschau von Apple Music. Es wird nur dieses Lied angespielt.</p>
        ${data.preview_url ? `<audio class="preview-audio" controls preload="metadata" src="${escapeHtml(data.preview_url)}"></audio>` : ""}
      </div>
    </div>
    ${data.embed ? `<iframe class="preview-frame preview-frame-apple" src="${escapeHtml(data.embed)}" title="Apple-Music-Vorschau" allow="autoplay *; encrypted-media *; clipboard-write" sandbox="allow-forms allow-popups allow-same-origin allow-scripts allow-storage-access-by-user-activation allow-top-navigation-by-user-activation"></iframe>` : ""}
    ${previewDownloadMarkup(previewSongChoice(title, artist, album))}
    <div class="actions" style="margin-top:.8rem">
      ${data.url ? `<a class="btn" href="${escapeHtml(data.url)}" target="_blank" rel="noopener">Auf Apple Music öffnen</a>` : ""}
    </div>
  `;
  modal.querySelector(".modal-close").onclick = closeMusicPreview;
  bindPreviewDownload(modal, previewSongChoice(title, artist, album));
}

function renderYoutubePreview(modal, data, item) {
  const items = data.items || [];
  let index = 0;
  const renderPreview = () => {
    const current = items[index] || {};
    modal.querySelector(".modal-card").innerHTML = `
      <div class="modal-head">
        <h2 id="preview-title">${escapeHtml(current.title || item.track || item.album || item.title || "Vorschau")}</h2>
        <button type="button" class="ghost modal-close">Schliessen</button>
      </div>
      ${data.fallback_note ? `<p class="hint">${escapeHtml(data.fallback_note)}</p>` : ""}
      <p class="hint">${escapeHtml(current.channel || "YouTube")}${data.query ? " · Suche: " + escapeHtml(data.query) : ""} · ${index + 1} / ${items.length}</p>
      ${current.embed ? `<iframe class="preview-frame" src="${escapeHtml(previewEmbedUrl(current.embed))}" title="YouTube-Vorschau" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" referrerpolicy="strict-origin-when-cross-origin" allowfullscreen></iframe>` : ""}
      <p class="hint">Falls das Video hier nicht startet, öffne es auf YouTube.</p>
      ${previewDownloadMarkup(previewSongChoice(item.track || data.title || item.title, item.artist, item.album))}
      <div class="actions" style="margin-top:.8rem">
        <button type="button" id="preview-next" ${items.length < 2 ? "disabled" : ""}>Anderer Treffer</button>
        ${current.url ? `<a class="btn" href="${escapeHtml(current.url)}" target="_blank" rel="noopener">Auf YouTube öffnen</a>` : ""}
        ${data.search_url ? `<a class="btn" href="${escapeHtml(data.search_url)}" target="_blank" rel="noopener">YouTube-Suche</a>` : ""}
      </div>
    `;
    modal.querySelector(".modal-close").onclick = closeMusicPreview;
    bindPreviewDownload(modal, previewSongChoice(item.track || data.title || item.title, item.artist, item.album));
    const next = document.getElementById("preview-next");
    if (next) {
      next.onclick = () => {
        index = (index + 1) % items.length;
        renderPreview();
      };
    }
  };
  renderPreview();
}

async function openBookDetails(item, coverImg) {
  closeBookDetails();
  const music = item.media === "music" || isMusic();
  const modal = document.createElement("div");
  modal.id = "details-modal";
  modal.className = "modal";
  modal.innerHTML = `
    <div class="modal-card" role="dialog" aria-modal="true" aria-labelledby="details-title">
      <div class="modal-head">
        <h2 id="details-title">${escapeHtml(item.album || item.booktitle || item.title || "Details")}</h2>
        <button type="button" class="ghost modal-close">Schliessen</button>
      </div>
      <p class="hint">Lade Informationen…</p>
    </div>
  `;
  document.body.appendChild(modal);
  modal.addEventListener("click", (event) => {
    if (event.target === modal) closeBookDetails();
  });
  modal.querySelector(".modal-close").onclick = closeBookDetails;
  const onKey = (event) => {
    if (event.key === "Escape") {
      closeBookDetails();
      document.removeEventListener("keydown", onKey);
    }
  };
  document.addEventListener("keydown", onKey);
  const params = new URLSearchParams();
  if (item.guid) params.set("guid", item.guid);
  if (item.title) params.set("title", item.title);
  if (item.isbn) params.set("isbn", item.isbn);
  if (music) {
    params.set("media", "music");
    if (item.artist) params.set("artist", item.artist);
    if (item.album) params.set("album", item.album);
  }
  let data = {};
  try {
    data = await api(`/api/details?${params.toString()}`);
  } catch (error) {
    data = { indexer_error: error.message };
  }
  if (!document.getElementById("details-modal")) return;
  const cover = data.cover_proxy || item.cover_proxy || (coverImg && coverImg.src) || "";
  const description = data.description || "";
  const subjects = (data.subjects || []).filter(Boolean).join(", ");
  const heading = music
    ? (data.album || item.album || data.booktitle || item.booktitle || data.title || item.title || "Details")
    : (data.booktitle || item.booktitle || data.title || item.title || "Details");
  modal.querySelector(".modal-card").innerHTML = `
    <div class="modal-head">
      <h2 id="details-title">${escapeHtml(heading)}</h2>
      <button type="button" class="ghost modal-close">Schliessen</button>
    </div>
    <div class="details-layout">
      ${cover ? `<img class="details-cover" src="${escapeHtml(cover)}" alt="" />` : `<div class="cover placeholder missing">Kein Cover</div>`}
      <dl class="details-list">
        ${music ? detailRow("Album", data.album || item.album) : detailRow("Buchtitel", data.booktitle && data.booktitle !== (data.title || item.title) ? data.booktitle : (item.booktitle && item.booktitle !== item.title ? item.booktitle : ""))}
        ${detailRow("Titel", data.title || item.title)}
        ${music ? "" : detailRow("Name", !data.booktitle && data.name ? data.name : "")}
        ${music ? detailRow("Interpret", data.artist || item.artist || data.author || item.author) : detailRow("Autor", data.author || item.author)}
        ${music ? detailRow("Lied", data.track || item.track || item.contains_track) : ""}
        ${music && item.contains_track ? detailRow("Gesuchtes Lied", `«${item.contains_track}» ist auf diesem Album vorhanden`) : ""}
        ${music ? "" : detailRow("ISBN", data.isbn || item.isbn)}
        ${music ? detailRow("Label", data.label || item.label) : detailRow("Verlag", data.publisher || item.publisher)}
        ${music ? detailRow("Stil", data.genre || item.genre) : detailRow("Sprache", data.language || item.language)}
        ${detailRow("Jahr", data.year || item.year)}
        ${music ? "" : detailRow("Ausgabe", data.issue)}
        ${detailRow("Datum", data.date || data.publishdate || item.publishdate)}
        ${music ? "" : detailRow("Seiten", data.pages || item.pages)}
        ${detailRow("Kategorie", data.category || item.category)}
        ${detailRow("Grösse", formatSize(data.size || item.size))}
        ${detailRow("Dateien", data.files || item.files ? String(data.files || item.files) : "")}
        ${detailRow("Zugriffe", data.grabs || item.grabs ? String(data.grabs || item.grabs) : "")}
        ${detailRow("Im Indexer", formatWhen(data.pubdate || item.pubdate))}
        ${music ? "" : detailRow("Themen", subjects)}
        ${detailRow("Quelle", data.source)}
      </dl>
    </div>
    ${description ? `<p class="details-text">${escapeHtml(description)}</p>` : `<p class="hint">Keine weitere Beschreibung gefunden.</p>`}
    ${data.indexer_error ? `<p class="hint">${escapeHtml(data.indexer_error)}</p>` : ""}
    ${music ? `<div class="actions" style="margin-top:.8rem"><button type="button" class="primary" id="details-preview">Vorschau</button><button type="button" id="details-playlist">Zu Navidrome-Playlist</button></div>` : ""}
  `;
  modal.querySelector(".modal-close").onclick = closeBookDetails;
  const preview = document.getElementById("details-preview");
  if (preview) preview.onclick = () => openMusicPreview(previewItem({
    ...item,
    ...data,
    title: data.title || item.title,
    track: data.track || item.track || item.contains_track,
    contains_track: item.contains_track,
    artist: data.artist || item.artist,
    album: data.album || item.album,
  }));
  const playlist = document.getElementById("details-playlist");
  if (playlist) {
    playlist.onclick = () => openNavidromePlaylist({
      ...item,
      ...data,
      title: data.title || item.title,
      track: data.track || item.track || item.contains_track,
      contains_track: item.contains_track,
      artist: data.artist || item.artist,
      album: data.album || item.album,
    });
  }
}

function bindCoverPreview(wrap) {
  if (!wrap) return;
  const preview = wrap.querySelector(".cover-preview");
  if (!preview) return;
  const place = () => {
    const rect = wrap.getBoundingClientRect();
    const width = preview.offsetWidth || 180;
    const height = preview.offsetHeight || 260;
    let left = rect.right + 10;
    let top = rect.top + rect.height / 2 - height / 2;
    if (left + width > window.innerWidth - 12) left = rect.left - width - 10;
    if (left < 12) left = 12;
    if (top < 12) top = 12;
    if (top + height > window.innerHeight - 12) top = window.innerHeight - height - 12;
    preview.style.left = `${Math.round(left)}px`;
    preview.style.top = `${Math.round(top)}px`;
  };
  wrap.addEventListener("mouseenter", () => {
    const cover = wrap.querySelector("img.cover");
    if (cover && cover.src && preview.src !== cover.src) preview.src = cover.src;
    wrap.classList.add("enlarged");
    place();
  });
  wrap.addEventListener("mouseleave", () => {
    wrap.classList.remove("enlarged");
  });
  preview.addEventListener("load", () => {
    if (wrap.classList.contains("enlarged")) place();
  });
}

function renderCurrent() {
  if (isMusic()) {
    renderMusicCurrent();
    return;
  }
  const languages = (state.meta && state.meta.languages) || [{ id: "de", name: "Deutsch" }];
  appEl.innerHTML = `
    ${missingKeysHint()}
    <div class="card">
      <div class="filters">
        <label>Sprache
          <select id="language">${languages.map((item) => `<option value="${item.id}" ${item.id === state.language ? "selected" : ""}>${escapeHtml(item.name)}</option>`).join("")}</select>
        </label>
        <label>Art
          <select id="kind">
            <option value="ebook" ${state.kind === "ebook" ? "selected" : ""}>Ebook</option>
            <option value="mags" ${state.kind === "mags" ? "selected" : ""}>Magazine</option>
            <option value="comics" ${state.kind === "comics" ? "selected" : ""}>Comics</option>
            <option value="all" ${state.kind === "all" ? "selected" : ""}>Alle Bücher</option>
          </select>
        </label>
        ${categorySelect("category")}
        <label class="checkline"><input id="hide-grabbed" type="checkbox" ${state.hideGrabbed ? "checked" : ""} /> Schon geladene ausblenden</label>
      </div>
      ${listActions()}
    </div>
    <div class="book-list" id="book-list">
      ${state.loading ? `<p class="empty">Lade aktuelle Bücher…</p>` : renderBookRows()}
    </div>
    ${listPager()}
  `;

  document.getElementById("language").onchange = (event) => {
    state.language = event.target.value;
    loadBooks(true);
  };
  document.getElementById("kind").onchange = (event) => {
    state.kind = event.target.value;
    loadBooks(true);
  };
  bindListChrome();
}

function renderMusicCurrent() {
  appEl.innerHTML = `
    ${missingKeysHint()}
    <div class="card">
      <p class="hint">Die neuesten Musik-Veröffentlichungen vom Indexer. Hörbücher bleiben aussen vor.</p>
      <div class="filters">
        ${musicFormatSelect()}
        ${categorySelect("category")}
        <label class="checkline"><input id="hide-grabbed" type="checkbox" ${state.hideGrabbed ? "checked" : ""} /> Schon geladene ausblenden</label>
      </div>
      ${listActions()}
    </div>
    <div class="book-list" id="book-list">
      ${state.loading ? `<p class="empty">Lade aktuelle Musik…</p>` : renderBookRows()}
    </div>
    ${listPager()}
  `;
  document.getElementById("music-format").onchange = (event) => {
    state.musicFormat = event.target.value;
    loadMusic(true);
  };
  bindListChrome();
}

function renderSettings() {
  const settings = (state.meta && state.meta.settings) || {};
  const presets = settings.presets || [];
  appEl.innerHTML = `
    <div class="settings-stack">
      <section class="card">
        <h2>Usenet-Indexer</h2>
        <p class="hint">Auswahl eines bekannten Indexers oder eigene Newznab-Angaben.</p>
        <div class="row">
          <label>Indexer
            <select id="indexer-preset">${presets.map((item) => `<option value="${item.id}" ${item.id === settings.indexer_preset ? "selected" : ""}>${escapeHtml(item.name)}</option>`).join("")}</select>
          </label>
          <label>URL
            <input id="indexer-url" type="url" value="${escapeHtml(settings.indexer_url || "")}" ${settings.indexer_preset !== "custom" ? "readonly" : ""} />
          </label>
          <label>API-Key
            <input id="indexer-key" type="password" placeholder="${settings.indexer_api_key_set ? "gesetzt" : "API-Key"}" />
          </label>
        </div>
        <div class="actions" style="margin-top:.8rem">
          <button type="button" id="test-indexer">Indexer testen</button>
        </div>
      </section>
      <section class="card">
        <h2>SABnzbd</h2>
        <div class="row">
          <label>URL
            <input id="sab-url" type="url" value="${escapeHtml(settings.sabnzbd_url || "")}" placeholder="http://192.168.1.10:8080" />
          </label>
          <label>API-Key
            <input id="sab-key" type="password" placeholder="${settings.sabnzbd_api_key_set ? "gesetzt" : "API-Key"}" />
          </label>
          <label>Kategorie Bücher
            <input id="sab-cat" type="text" value="${escapeHtml(settings.sabnzbd_category || "")}" placeholder="z. B. books" />
          </label>
          <label>Kategorie Musik
            <input id="sab-music-cat" type="text" value="${escapeHtml(settings.sabnzbd_music_category || "")}" placeholder="z. B. music" />
          </label>
        </div>
        <div class="actions" style="margin-top:.8rem">
          <button type="button" id="test-sab">SABnzbd testen</button>
        </div>
      </section>
      <section class="card">
        <h2>Navidrome</h2>
        <p class="hint">${settings.navidrome_configured
          ? "Ein gewähltes Lied lässt sich in der Musik-Ansicht zu einer Navidrome-Playlist hinzufügen. Es muss schon in der Navidrome-Bibliothek sein."
          : "Ohne URL, Benutzername und Passwort kann kein Lied zu einer Navidrome-Playlist hinzugefügt werden."}</p>
        <div class="row">
          <label>URL
            <input id="navidrome-url" type="url" value="${escapeHtml(settings.navidrome_url || "")}" placeholder="http://192.168.1.10:4533" />
          </label>
          <label>Benutzername
            <input id="navidrome-user" type="text" value="${escapeHtml(settings.navidrome_user || "")}" autocomplete="username" />
          </label>
          <label>Passwort
            <input id="navidrome-password" type="password" placeholder="${settings.navidrome_password_set ? "gesetzt" : "Passwort"}" autocomplete="current-password" />
          </label>
        </div>
        <div class="actions" style="margin-top:.8rem">
          <button type="button" id="test-navidrome">Navidrome testen</button>
        </div>
      </section>
      <section class="card">
        <h2>Pocket ID / OIDC</h2>
        <p class="hint">In Pocket ID eine vertrauliche Anwendung anlegen. Callback: <code>${escapeHtml((settings.public_url || window.location.origin) + "/oidc/callback")}</code></p>
        <div class="row">
          <label class="checkline"><input id="oidc-enabled" type="checkbox" ${settings.oidc_enabled ? "checked" : ""} /> Pocket ID verwenden</label>
          <label>Issuer
            <input id="oidc-issuer" type="url" value="${escapeHtml(settings.oidc_issuer || "")}" placeholder="https://id.example.com" />
          </label>
          <label>Client-ID
            <input id="oidc-client-id" type="text" value="${escapeHtml(settings.oidc_client_id || "")}" />
          </label>
          <label>Client-Secret
            <input id="oidc-client-secret" type="password" placeholder="${settings.oidc_client_secret_set ? "gesetzt" : "Client-Secret"}" />
          </label>
          <label>Öffentliche Adresse
            <input id="public-url" type="url" value="${escapeHtml(settings.public_url || "")}" placeholder="http://UNRAID-IP:8796" />
          </label>
        </div>
        <div class="actions" style="margin-top:.8rem">
          <button type="button" id="test-oidc">Pocket ID testen</button>
        </div>
      </section>
      <section class="card">
        <h2>Anzeige</h2>
        <div class="row">
          <label>Standardsprache
            <select id="default-language">
              ${((state.meta && state.meta.languages) || [{ id: "de", name: "Deutsch" }]).map((item) => `<option value="${item.id}" ${item.id === settings.language ? "selected" : ""}>${escapeHtml(item.name)}</option>`).join("")}
            </select>
          </label>
          <label>Einträge pro Seite
            <input id="page-size" type="number" min="10" max="100" value="${settings.page_size || 50}" />
          </label>
        </div>
      </section>
      <div class="actions">
        <button type="button" class="primary" id="save-settings">Speichern</button>
      </div>
    </div>
  `;

  const preset = document.getElementById("indexer-preset");
  const url = document.getElementById("indexer-url");
  preset.onchange = () => {
    const chosen = presets.find((item) => item.id === preset.value);
    if (preset.value !== "custom" && chosen) {
      url.value = chosen.url;
      url.readOnly = true;
    } else {
      url.readOnly = false;
    }
  };
  document.getElementById("test-indexer").onclick = async () => {
    try {
      const result = await api("/api/indexer/test", { method: "POST", body: JSON.stringify(settingsPayload()) });
      flash(`Indexer erreichbar: ${result.title}`, true);
    } catch (error) {
      flash(error.message);
    }
  };
  document.getElementById("test-sab").onclick = async () => {
    try {
      const result = await api("/api/sabnzbd/test", { method: "POST", body: JSON.stringify(settingsPayload()) });
      flash(`SABnzbd ${result.version || ""} erreichbar`.trim(), true);
    } catch (error) {
      flash(error.message);
    }
  };
  document.getElementById("test-navidrome").onclick = async () => {
    try {
      const result = await api("/api/navidrome/test", { method: "POST", body: JSON.stringify(settingsPayload()) });
      flash(`Navidrome ${result.version || ""} erreichbar`.trim(), true);
    } catch (error) {
      flash(error.message);
    }
  };
  document.getElementById("test-oidc").onclick = async () => {
    try {
      const result = await api("/api/oidc/test", { method: "POST", body: JSON.stringify(settingsPayload()) });
      flash(`Pocket ID erreichbar: ${result.issuer}`, true);
    } catch (error) {
      flash(error.message);
    }
  };
  document.getElementById("save-settings").onclick = async () => {
    try {
      await api("/api/settings", { method: "POST", body: JSON.stringify(settingsPayload()) });
      await loadMeta();
      flash("Einstellungen gespeichert.", true);
      render();
    } catch (error) {
      flash(error.message);
    }
  };
}

function settingsPayload() {
  return {
    indexer_preset: document.getElementById("indexer-preset").value,
    indexer_url: document.getElementById("indexer-url").value.trim(),
    indexer_api_key: document.getElementById("indexer-key").value.trim(),
    sabnzbd_url: document.getElementById("sab-url").value.trim(),
    sabnzbd_api_key: document.getElementById("sab-key").value.trim(),
    sabnzbd_category: document.getElementById("sab-cat").value.trim(),
    sabnzbd_music_category: document.getElementById("sab-music-cat").value.trim(),
    navidrome_url: document.getElementById("navidrome-url").value.trim(),
    navidrome_user: document.getElementById("navidrome-user").value.trim(),
    navidrome_password: document.getElementById("navidrome-password").value.trim(),
    language: document.getElementById("default-language").value,
    page_size: Number(document.getElementById("page-size").value || 50),
    oidc_enabled: document.getElementById("oidc-enabled").checked,
    oidc_issuer: document.getElementById("oidc-issuer").value.trim(),
    oidc_client_id: document.getElementById("oidc-client-id").value.trim(),
    oidc_client_secret: document.getElementById("oidc-client-secret").value.trim(),
    public_url: document.getElementById("public-url").value.trim(),
  };
}

async function renderUsers() {
  appEl.innerHTML = `<p class="empty">Lade Benutzer…</p>`;
  try {
    const data = await api("/api/users");
    const items = data.items || [];
    appEl.innerHTML = `
      <div class="settings-stack">
        <section class="card">
          <h2>Benutzer anlegen</h2>
          <p class="hint">Für Pocket ID denselben Benutzernamen oder dieselbe E-Mail verwenden. Die Passwort-Anmeldung lässt sich pro Benutzer abschalten.</p>
          <div class="user-form row">
            <label>Benutzername<input id="new-username" /></label>
            <label>Anzeigename<input id="new-display" /></label>
            <label>E-Mail<input id="new-email" type="email" /></label>
            <label>Passwort<input id="new-password" type="password" /></label>
            <label class="checkline"><input id="new-allow-password" type="checkbox" checked /> Passwort-Anmeldung erlauben</label>
            <label class="checkline"><input id="new-admin" type="checkbox" /> Administrator</label>
          </div>
          <div class="actions" style="margin-top:.8rem">
            <button type="button" class="primary" id="create-user">Anlegen</button>
          </div>
        </section>
        <section class="card hidden" id="reset-panel">
          <h2>Neues Passwort</h2>
          <p class="hint" id="reset-hint"></p>
          <div class="user-form row">
            <label>Passwort<input id="reset-password" type="password" minlength="8" autocomplete="new-password" /></label>
            <label>Wiederholen<input id="reset-password-2" type="password" minlength="8" autocomplete="new-password" /></label>
          </div>
          <div class="actions" style="margin-top:.8rem">
            <button type="button" class="primary" id="reset-save">Speichern</button>
            <button type="button" id="reset-cancel">Abbrechen</button>
          </div>
        </section>
        <section class="card">
          <h2>Vorhandene Benutzer</h2>
          <table class="user-table">
            <thead><tr><th>Benutzer</th><th>Anmeldung</th><th></th></tr></thead>
            <tbody>
              ${items.map((item) => `
                <tr data-id="${escapeHtml(item.id)}">
                  <td>
                    <strong>${escapeHtml(item.display_name || item.username)}</strong><br />
                    ${escapeHtml(item.username)}${item.email ? " · " + escapeHtml(item.email) : ""}
                    ${item.is_admin ? " · Admin" : ""}${item.enabled ? "" : " · gesperrt"}
                  </td>
                  <td>
                    ${item.allow_password ? "Passwort" : "nur Pocket ID"}
                    ${item.oidc_sub ? "<br />OIDC verbunden" : ""}
                  </td>
                  <td class="actions">
                    <button type="button" class="toggle-password">${item.allow_password ? "Passwort aus" : "Passwort an"}</button>
                    <button type="button" class="reset-password">Neues Passwort</button>
                    <button type="button" class="toggle-enabled">${item.enabled ? "Sperren" : "Freigeben"}</button>
                    <button type="button" class="danger delete-user">Löschen</button>
                  </td>
                </tr>
              `).join("")}
            </tbody>
          </table>
        </section>
      </div>
    `;
    document.getElementById("create-user").onclick = async () => {
      try {
        await api("/api/users", {
          method: "POST",
          body: JSON.stringify({
            username: document.getElementById("new-username").value.trim(),
            display_name: document.getElementById("new-display").value.trim(),
            email: document.getElementById("new-email").value.trim(),
            password: document.getElementById("new-password").value,
            allow_password: document.getElementById("new-allow-password").checked,
            is_admin: document.getElementById("new-admin").checked,
          }),
        });
        flash("Benutzer angelegt.", true);
        renderUsers();
      } catch (error) {
        flash(error.message);
      }
    };
    let resetUserId = "";
    const resetPanel = document.getElementById("reset-panel");
    document.getElementById("reset-cancel").onclick = () => {
      resetUserId = "";
      resetPanel.classList.add("hidden");
    };
    document.getElementById("reset-save").onclick = async () => {
      const password = document.getElementById("reset-password").value;
      const again = document.getElementById("reset-password-2").value;
      if (password !== again) {
        flash("Die Passwörter stimmen nicht überein.");
        return;
      }
      try {
        await api(`/api/users/${resetUserId}/password`, {
          method: "POST",
          body: JSON.stringify({ password }),
        });
        flash("Neues Passwort gespeichert. Die Passwort-Anmeldung ist eingeschaltet.", true);
        renderUsers();
      } catch (error) {
        flash(error.message);
      }
    };
    document.querySelectorAll(".user-table tr[data-id]").forEach((row) => {
      const id = row.dataset.id;
      const item = items.find((entry) => entry.id === id);
      row.querySelector(".reset-password").onclick = () => {
        resetUserId = id;
        document.getElementById("reset-hint").textContent = `Neues Passwort für ${item.display_name || item.username}. Mindestens 8 Zeichen. Die Person kann es danach unter Profil ändern.`;
        document.getElementById("reset-password").value = "";
        document.getElementById("reset-password-2").value = "";
        resetPanel.classList.remove("hidden");
        document.getElementById("reset-password").focus();
      };
      row.querySelector(".toggle-password").onclick = async () => {
        try {
          const payload = { allow_password: !item.allow_password };
          if (!item.allow_password && !item.password_set) {
            const password = window.prompt("Neues Passwort (mindestens 8 Zeichen)");
            if (!password) return;
            payload.password = password;
          }
          await api(`/api/users/${id}`, { method: "POST", body: JSON.stringify(payload) });
          renderUsers();
        } catch (error) {
          flash(error.message);
        }
      };
      row.querySelector(".toggle-enabled").onclick = async () => {
        try {
          await api(`/api/users/${id}`, { method: "POST", body: JSON.stringify({ enabled: !item.enabled }) });
          renderUsers();
        } catch (error) {
          flash(error.message);
        }
      };
      row.querySelector(".delete-user").onclick = async () => {
        if (!window.confirm("Benutzer wirklich löschen?")) return;
        try {
          await api(`/api/users/${id}/delete`, { method: "POST", body: "{}" });
          renderUsers();
        } catch (error) {
          flash(error.message);
        }
      };
    });
  } catch (error) {
    flash(error.message);
  }
}

function renderProfile() {
  const user = (state.meta && state.meta.user) || {};
  const canChange = Boolean(user.password_set);
  appEl.innerHTML = `
    <div class="settings-stack">
      <section class="card">
        <h2>Profil</h2>
        <p class="hint">${escapeHtml(user.display_name || user.username || "")} · ${escapeHtml(user.username || "")}${user.email ? " · " + escapeHtml(user.email) : ""}</p>
        ${user.allow_password ? "" : `<p class="hint">Die Passwort-Anmeldung ist für dieses Konto ausgeschaltet. Ein Administrator kann sie einschalten.</p>`}
        ${canChange ? `
          <div class="user-form row">
            <label>Aktuelles Passwort<input id="profile-current" type="password" autocomplete="current-password" /></label>
            <label>Neues Passwort<input id="profile-password" type="password" minlength="8" autocomplete="new-password" /></label>
            <label>Wiederholen<input id="profile-password-2" type="password" minlength="8" autocomplete="new-password" /></label>
          </div>
          <div class="actions" style="margin-top:.8rem">
            <button type="button" class="primary" id="profile-save">Passwort ändern</button>
          </div>
        ` : `<p class="hint">Für dieses Konto ist kein Passwort hinterlegt. Ein Administrator kann eines setzen.</p>`}
      </section>
    </div>
  `;
  const save = document.getElementById("profile-save");
  if (!save) return;
  save.onclick = async () => {
    const current = document.getElementById("profile-current").value;
    const password = document.getElementById("profile-password").value;
    const again = document.getElementById("profile-password-2").value;
    if (password !== again) {
      flash("Die Passwörter stimmen nicht überein.");
      return;
    }
    try {
      await api("/api/profile/password", {
        method: "POST",
        body: JSON.stringify({ current_password: current, password }),
      });
      document.getElementById("profile-current").value = "";
      document.getElementById("profile-password").value = "";
      document.getElementById("profile-password-2").value = "";
      flash("Passwort geändert.", true);
    } catch (error) {
      flash(error.message);
    }
  };
}

async function renderHistory() {
  appEl.innerHTML = `<p class="empty">Lade Verlauf…</p>`;
  try {
    const data = await api("/api/history");
    const items = (data.items || []).filter((item) => {
      if (state.historyMedia === "all") return true;
      const media = item.media === "music" ? "music" : "book";
      return media === state.historyMedia;
    });
    appEl.innerHTML = `
      <div class="card">
        <div class="filters">
          <label>Bereich
            <select id="history-media">
              <option value="all" ${state.historyMedia === "all" ? "selected" : ""}>Alles</option>
              <option value="book" ${state.historyMedia === "book" ? "selected" : ""}>Bücher</option>
              <option value="music" ${state.historyMedia === "music" ? "selected" : ""}>Musik</option>
            </select>
          </label>
        </div>
        ${items.length ? `
        <div class="table-wrap">
          <table class="history-table">
            <thead><tr><th>Zeit</th><th>Bereich</th><th>Titel</th><th>Interpret / Autor</th><th>Album / ISBN</th><th>Playlist</th><th>Kategorie</th></tr></thead>
            <tbody>
              ${items.map((item) => {
                const music = item.media === "music";
                return `<tr>
                  <td>${escapeHtml(formatWhen(item.when))}</td>
                  <td>${music ? "Musik" : "Buch"}</td>
                  <td>${escapeHtml(music ? (item.album || item.title || "") : (item.booktitle || item.title || ""))}</td>
                  <td>${escapeHtml(music ? (item.artist || item.author || "") : (item.author || ""))}</td>
                  <td>${escapeHtml(music ? (item.album || "") : (item.isbn || ""))}</td>
                  <td>${escapeHtml(music ? (item.playlist_name || "") : "")}</td>
                  <td>${escapeHtml(item.category || "")}</td>
                </tr>`;
              }).join("")}
            </tbody>
          </table>
        </div>` : `<p class="empty">Noch nichts an SABnzbd übergeben.</p>`}
      </div>
    `;
    document.getElementById("history-media").onchange = (event) => {
      state.historyMedia = event.target.value;
      renderHistory();
    };
  } catch (error) {
    flash(error.message);
  }
}

function render() {
  syncChrome();
  if (state.tab === "settings") {
    if (!isAdmin()) {
      state.tab = "current";
      syncChrome();
      renderCurrent();
      return;
    }
    renderSettings();
  } else if (state.tab === "users") {
    if (!isAdmin()) {
      state.tab = "current";
      syncChrome();
      renderCurrent();
      return;
    }
    renderUsers();
  } else if (state.tab === "history") renderHistory();
  else if (state.tab === "profile") renderProfile();
  else if (state.tab === "books") renderBooks();
  else if (state.tab === "music") renderMusicSearch();
  else renderCurrent();
}

function shortGenre(value) {
  return String(value || "").split(",")[0].trim();
}

function musicHeading(item) {
  const album = String(item.album || "").trim();
  if (album.length >= 3 && !/^\d+$/.test(album)) return album;
  return item.track || item.title || album;
}

function escapeHtml(value) {
  return String(value || "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

(async function init() {
  try {
    await loadMeta();
    document.body.classList.toggle("media-music", isMusic());
    document.body.classList.toggle("media-books", !isMusic());
    syncChrome();
    render();
    if (state.meta.settings && state.meta.settings.indexer_api_key_set) {
      await loadItems(true);
    }
  } catch (error) {
    flash(error.message);
    render();
  }
})();
