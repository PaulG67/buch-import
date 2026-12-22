const state = {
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
  loading: false,
};

const appEl = document.getElementById("app");
const flashEl = document.getElementById("flash");
const headerMeta = document.getElementById("header-meta");
let bookListGeneration = 0;
const fallbackQueue = [];
let fallbackActive = 0;
const FALLBACK_LIMIT = 2;

document.querySelectorAll(".tabs button").forEach((button) => {
  button.addEventListener("click", () => {
    state.tab = button.dataset.tab;
    document.querySelectorAll(".tabs button").forEach((item) => item.classList.toggle("active", item === button));
    if (state.tab === "current" || state.tab === "books") {
      loadBooks(true);
      return;
    }
    render();
  });
});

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

async function loadMeta() {
  state.meta = await api("/api/meta");
  const settings = state.meta.settings || {};
  state.language = settings.language || "de";
  state.kind = settings.kind || "ebook";
  state.sort = settings.sort || "listed";
  state.hideGrabbed = settings.hide_grabbed !== false;
  state.category = settings.sabnzbd_category || (state.meta.categories || [])[0] || "";
  const bits = [];
  if (state.meta.user) bits.push(state.meta.user.display_name || state.meta.user.username);
  if (state.meta.indexer_ok) bits.push(state.meta.indexer_title || "Indexer bereit");
  if (state.meta.sabnzbd_ok) bits.push("SABnzbd bereit");
  headerMeta.textContent = bits.join(" · ");
  document.querySelectorAll(".admin-only").forEach((item) => {
    item.hidden = !isAdmin();
  });
}

async function loadBooks(reset = false) {
  bookListGeneration += 1;
  fallbackQueue.length = 0;
  if (reset) {
    state.offset = 0;
    state.selected.clear();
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

function knownGrabMessage(items) {
  const known = items.filter((item) => item.grabbed);
  if (!known.length) return "";
  const lines = known.map((item) => {
    const when = item.grabbed_when ? ` (${formatWhen(item.grabbed_when)})` : "";
    return `• ${item.title || item.booktitle || "Buch"}${when}`;
  });
  return `Diese Bücher wurden schon an SABnzbd übergeben:\n\n${lines.join("\n")}\n\nTrotzdem erneut senden?`;
}

async function grabSelected(items = selectedItems()) {
  if (!items.length) {
    flash("Bitte zuerst ein Buch wählen.");
    return;
  }
  let force = false;
  const warning = knownGrabMessage(items);
  if (warning) {
    if (!window.confirm(warning)) return;
    force = true;
  }
  try {
    const result = await api("/api/grab", {
      method: "POST",
      body: JSON.stringify({ items, category: state.category, force }),
    });
    flash(`${result.count} NZB an SABnzbd übergeben${result.category ? " · Kategorie " + result.category : ""}.`, true);
    state.selected.clear();
    await loadBooks(false);
    flash(`${result.count} NZB an SABnzbd übergeben${result.category ? " · Kategorie " + result.category : ""}.`, true);
  } catch (error) {
    if (error.status === 409 && error.data && error.data.confirm) {
      const titles = (error.data.already || []).map((item) => `• ${item.title || "Buch"}`).join("\n");
      if (window.confirm(`Diese Bücher wurden schon an SABnzbd übergeben:\n\n${titles}\n\nTrotzdem erneut senden?`)) {
        try {
          const result = await api("/api/grab", {
            method: "POST",
            body: JSON.stringify({ items, category: state.category, force: true }),
          });
          flash(`${result.count} NZB an SABnzbd übergeben${result.category ? " · Kategorie " + result.category : ""}.`, true);
          state.selected.clear();
          await loadBooks(false);
          flash(`${result.count} NZB an SABnzbd übergeben${result.category ? " · Kategorie " + result.category : ""}.`, true);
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
    flash("Bitte zuerst ein Buch wählen.");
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
    const filename = match ? match[1] : (items.length > 1 ? "buecher-nzb.zip" : "buch.nzb");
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

function renderBooks() {
  const languages = (state.meta && state.meta.languages) || [{ id: "de", name: "Deutsch" }];
  const categories = (state.meta && state.meta.categories) || [];
  const settings = (state.meta && state.meta.settings) || {};
  const missing = [];
  if (!settings.indexer_api_key_set) missing.push("Indexer-API-Key");
  if (!settings.sabnzbd_api_key_set) missing.push("SABnzbd-API-Key");

  appEl.innerHTML = `
    ${missing.length ? `<p class="hint">Bitte zuerst ${missing.join(" und ")} in den Einstellungen hinterlegen.</p>` : ""}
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
        <label>SABnzbd-Kategorie
          <select id="category">
            <option value="">Standard</option>
            ${categories.map((item) => `<option value="${escapeHtml(item)}" ${item === state.category ? "selected" : ""}>${escapeHtml(item)}</option>`).join("")}
          </select>
        </label>
        <label class="checkline"><input id="hide-grabbed" type="checkbox" ${state.hideGrabbed ? "checked" : ""} /> Schon geladene ausblenden</label>
      </div>
      <div class="actions">
        <button type="button" class="primary" id="grab-btn">Auswahl an SABnzbd</button>
        <button type="button" id="nzb-btn">NZB / ZIP speichern</button>
        <span class="hint">${state.selected.size} gewählt · ${state.books.length} sichtbar${state.total ? " · " + state.total + " Treffer" : ""}</span>
      </div>
    </div>
    <div class="book-list" id="book-list">
      ${state.loading ? `<p class="empty">Lade Bücher…</p>` : renderBookRows()}
    </div>
    <div class="pager" style="margin-top:.8rem">
      <button type="button" id="prev-btn" ${state.offset <= 0 ? "disabled" : ""}>Zurück</button>
      <button type="button" id="next-btn" ${state.books.length === 0 ? "disabled" : ""}>Weitere</button>
    </div>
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
  document.getElementById("category").onchange = (event) => {
    state.category = event.target.value;
  };
  document.getElementById("hide-grabbed").onchange = (event) => {
    state.hideGrabbed = event.target.checked;
    loadBooks(true);
  };
  document.getElementById("grab-btn").onclick = () => grabSelected();
  document.getElementById("nzb-btn").onclick = () => downloadSelected();
  document.getElementById("prev-btn").onclick = () => {
    const limit = (state.meta && state.meta.settings && state.meta.settings.page_size) || 50;
    state.offset = Math.max(0, state.offset - limit);
    loadBooks(false);
  };
  document.getElementById("next-btn").onclick = () => {
    const limit = (state.meta && state.meta.settings && state.meta.settings.page_size) || 50;
    state.offset += limit;
    loadBooks(false);
  };
  bindBookEvents();
}

function renderBookRows() {
  if (!state.books.length) return `<p class="empty">Keine Bücher gefunden.</p>`;
  return state.books.map((item) => {
    const checked = state.selected.has(item.guid) ? "checked" : "";
    const cover = coverMarkup(item);
    const dateLabel = state.sort === "published"
      ? (item.publishdate ? formatWhen(item.publishdate) : (item.year || formatWhen(item.pubdate)))
      : formatWhen(item.pubdate);
    return `
      <article class="book ${checked ? "selected" : ""} ${item.grabbed ? "grabbed" : ""}" data-guid="${escapeHtml(item.guid)}">
        <input type="checkbox" ${checked} aria-label="${escapeHtml(item.title)}" />
        ${cover}
        <div>
          <h2><button type="button" class="book-title">${escapeHtml(item.title)}</button></h2>
          <div class="meta">
            ${item.author ? `<span>${escapeHtml(item.author)}</span>` : ""}
            ${item.year ? `<span>${escapeHtml(item.year)}</span>` : ""}
            ${item.isbn ? `<span>ISBN ${escapeHtml(item.isbn)}</span>` : ""}
            <span>${escapeHtml(dateLabel)}</span>
            ${item.size ? `<span>${formatSize(item.size)}</span>` : ""}
          </div>
          <div class="tags">
            ${item.category ? `<span class="tag">${escapeHtml(item.category)}</span>` : ""}
            ${item.language ? `<span class="tag">${escapeHtml(item.language)}</span>` : ""}
            ${item.grabbed ? `<span class="tag">schon geladen${item.grabbed_when ? " · " + escapeHtml(formatWhen(item.grabbed_when)) : ""}</span>` : ""}
          </div>
        </div>
        <div class="book-actions">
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
      if (hint) hint.textContent = `${state.selected.size} gewählt · ${state.books.length} sichtbar${state.total ? " · " + state.total + " Treffer" : ""}`;
    });
    row.querySelector(".grab-one").onclick = () => grabSelected([item]);
    row.querySelector(".nzb-one").onclick = () => downloadSelected([item]);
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

async function openBookDetails(item, coverImg) {
  closeBookDetails();
  const modal = document.createElement("div");
  modal.id = "details-modal";
  modal.className = "modal";
  modal.innerHTML = `
    <div class="modal-card" role="dialog" aria-modal="true" aria-labelledby="details-title">
      <div class="modal-head">
        <h2 id="details-title">${escapeHtml(item.booktitle || item.title || "Details")}</h2>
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
  modal.querySelector(".modal-card").innerHTML = `
    <div class="modal-head">
      <h2 id="details-title">${escapeHtml(data.booktitle || item.booktitle || data.title || item.title || "Details")}</h2>
      <button type="button" class="ghost modal-close">Schliessen</button>
    </div>
    <div class="details-layout">
      ${cover ? `<img class="details-cover" src="${escapeHtml(cover)}" alt="" />` : `<div class="cover placeholder missing">Kein Cover</div>`}
      <dl class="details-list">
        ${detailRow("Buchtitel", data.booktitle && data.booktitle !== (data.title || item.title) ? data.booktitle : (item.booktitle && item.booktitle !== item.title ? item.booktitle : ""))}
        ${detailRow("Titel", data.title || item.title)}
        ${detailRow("Name", !data.booktitle && data.name ? data.name : "")}
        ${detailRow("Autor", data.author || item.author)}
        ${detailRow("ISBN", data.isbn || item.isbn)}
        ${detailRow("Verlag", data.publisher || item.publisher)}
        ${detailRow("Sprache", data.language || item.language)}
        ${detailRow("Jahr", data.year || item.year)}
        ${detailRow("Ausgabe", data.issue)}
        ${detailRow("Datum", data.date || data.publishdate || item.publishdate)}
        ${detailRow("Seiten", data.pages || item.pages)}
        ${detailRow("Kategorie", data.category || item.category)}
        ${detailRow("Grösse", formatSize(data.size || item.size))}
        ${detailRow("Dateien", data.files || item.files ? String(data.files || item.files) : "")}
        ${detailRow("Zugriffe", data.grabs || item.grabs ? String(data.grabs || item.grabs) : "")}
        ${detailRow("Im Indexer", formatWhen(data.pubdate || item.pubdate))}
        ${detailRow("Themen", subjects)}
        ${detailRow("Quelle", data.source)}
      </dl>
    </div>
    ${description ? `<p class="details-text">${escapeHtml(description)}</p>` : `<p class="hint">Keine weitere Beschreibung gefunden.</p>`}
    ${data.indexer_error ? `<p class="hint">${escapeHtml(data.indexer_error)}</p>` : ""}
  `;
  modal.querySelector(".modal-close").onclick = closeBookDetails;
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
  const languages = (state.meta && state.meta.languages) || [{ id: "de", name: "Deutsch" }];
  const categories = (state.meta && state.meta.categories) || [];
  const settings = (state.meta && state.meta.settings) || {};
  const missing = [];
  if (!settings.indexer_api_key_set) missing.push("Indexer-API-Key");
  if (!settings.sabnzbd_api_key_set) missing.push("SABnzbd-API-Key");

  appEl.innerHTML = `
    ${missing.length ? `<p class="hint">Bitte zuerst ${missing.join(" und ")} in den Einstellungen hinterlegen.</p>` : ""}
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
        <label>SABnzbd-Kategorie
          <select id="category">
            <option value="">Standard</option>
            ${categories.map((item) => `<option value="${escapeHtml(item)}" ${item === state.category ? "selected" : ""}>${escapeHtml(item)}</option>`).join("")}
          </select>
        </label>
        <label class="checkline"><input id="hide-grabbed" type="checkbox" ${state.hideGrabbed ? "checked" : ""} /> Schon geladene ausblenden</label>
      </div>
      <div class="actions">
        <button type="button" class="primary" id="grab-btn">Auswahl an SABnzbd</button>
        <button type="button" id="nzb-btn">NZB / ZIP speichern</button>
        <span class="hint">${state.selected.size} gewählt · ${state.books.length} sichtbar${state.total ? " · " + state.total + " Treffer" : ""}</span>
      </div>
    </div>
    <div class="book-list" id="book-list">
      ${state.loading ? `<p class="empty">Lade aktuelle Bücher…</p>` : renderBookRows()}
    </div>
    <div class="pager" style="margin-top:.8rem">
      <button type="button" id="prev-btn" ${state.offset <= 0 ? "disabled" : ""}>Zurück</button>
      <button type="button" id="next-btn" ${state.books.length === 0 ? "disabled" : ""}>Weitere</button>
    </div>
  `;

  document.getElementById("language").onchange = (event) => {
    state.language = event.target.value;
    loadBooks(true);
  };
  document.getElementById("kind").onchange = (event) => {
    state.kind = event.target.value;
    loadBooks(true);
  };
  document.getElementById("category").onchange = (event) => {
    state.category = event.target.value;
  };
  document.getElementById("hide-grabbed").onchange = (event) => {
    state.hideGrabbed = event.target.checked;
    loadBooks(true);
  };
  document.getElementById("grab-btn").onclick = () => grabSelected();
  document.getElementById("nzb-btn").onclick = () => downloadSelected();
  document.getElementById("prev-btn").onclick = () => {
    const limit = (state.meta && state.meta.settings && state.meta.settings.page_size) || 50;
    state.offset = Math.max(0, state.offset - limit);
    loadBooks(false);
  };
  document.getElementById("next-btn").onclick = () => {
    const limit = (state.meta && state.meta.settings && state.meta.settings.page_size) || 50;
    state.offset += limit;
    loadBooks(false);
  };
  bindBookEvents();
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
          <label>Standardkategorie
            <input id="sab-cat" type="text" value="${escapeHtml(settings.sabnzbd_category || "")}" placeholder="z. B. books" />
          </label>
        </div>
        <div class="actions" style="margin-top:.8rem">
          <button type="button" id="test-sab">SABnzbd testen</button>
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
    const items = data.items || [];
    if (!items.length) {
      appEl.innerHTML = `<p class="empty">Noch nichts an SABnzbd übergeben.</p>`;
      return;
    }
    appEl.innerHTML = `
      <div class="card">
        <table class="history-table">
          <thead><tr><th>Zeit</th><th>Titel</th><th>Autor</th><th>ISBN</th><th>Kategorie</th></tr></thead>
          <tbody>
            ${items.map((item) => `<tr><td>${escapeHtml(formatWhen(item.when))}</td><td>${escapeHtml(item.booktitle || item.title || "")}</td><td>${escapeHtml(item.author || "")}</td><td>${escapeHtml(item.isbn || "")}</td><td>${escapeHtml(item.category || "")}</td></tr>`).join("")}
          </tbody>
        </table>
      </div>
    `;
  } catch (error) {
    flash(error.message);
  }
}

function render() {
  if (state.tab === "settings") {
    if (!isAdmin()) {
      state.tab = "books";
      renderBooks();
      return;
    }
    renderSettings();
  } else if (state.tab === "users") {
    if (!isAdmin()) {
      state.tab = "books";
      renderBooks();
      return;
    }
    renderUsers();
  } else if (state.tab === "history") renderHistory();
  else if (state.tab === "profile") renderProfile();
  else if (state.tab === "books") renderBooks();
  else renderCurrent();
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
    document.querySelectorAll(".tabs button").forEach((item) => item.classList.toggle("active", item.dataset.tab === state.tab));
    render();
    if (state.meta.settings && state.meta.settings.indexer_api_key_set) {
      await loadBooks(true);
    }
  } catch (error) {
    flash(error.message);
    render();
  }
})();
