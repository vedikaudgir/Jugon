const defaultVoiceApiBase = ["localhost", "127.0.0.1"].includes(window.location.hostname)
  ? "http://localhost:8000/api"
  : "/api";
const API_BASE = (window.JUGON_API_BASE || window.VOICEFORGE_API_BASE || defaultVoiceApiBase).replace(/\/$/, "");
const PLAYLIST_API_BASE = (window.JUGON_PLAYLIST_API_BASE || window.MOOD_PLAYLIST_API_BASE || "http://localhost:5028/api").replace(/\/$/, "");
const THEME_STORAGE_KEY = "jugon-theme";
const COOKIE_CHOICE_STORAGE_KEY = "jugon-cookie-choice";
const app = document.querySelector("#app");
const root = document.documentElement;
const pageTitles = {
  playlists: "Music & mood",
  home: "Find your sound",
  studio: "Voice studio",
  dashboard: "Overview",
  generations: "My generations",
  voices: "Voice library",
  settings: "Account settings",
  pricing: "Plans & pricing",
  help: "Help & FAQ",
  login: "Sign in",
  signup: "Create account",
  reset: "Reset password",
  terms: "Terms and conditions",
  privacy: "Privacy policy",
  cookies: "Cookie policy",
};
const pageDescriptions = {
  playlists: "Create and manage playlists, songs and moods.",
  home: "A focused workspace for authorized voice samples and speech generation.",
  studio: "Record or upload an authorized voice sample and generate speech.",
  pricing: "JUGON plans and billing information.",
  help: "JUGON help for mood playlists and consent-first voice generation.",
};
const state = {
  route: "home",
  theme: "dark",
  sample: null,
  sampleConfirmed: false,
  result: null,
  recorder: null,
  stream: null,
  chunks: [],
  timer: null,
  elapsed: 0,
  recording: false,
  generating: false,
  pendingUpload: false,
  accessToken: null,
  user: null,
  refreshRequest: null,
  script: "",
  currentGenerationId: null,
  playlists: null,
  songs: null,
  selectedPlaylistId: null,
};

const routeAliases = {
  "": "home",
  "/": "home",
  "/playlists": "playlists",
  "/home": "home",
  "/studio": "studio",
  "/dashboard": "dashboard",
  "/generations": "generations",
  "/voices": "voices",
  "/settings": "settings",
  "/pricing": "pricing",
  "/help": "help",
  "/login": "login",
  "/signup": "signup",
  "/reset-password": "reset",
  "/terms": "terms",
  "/privacy": "privacy",
  "/cookies": "cookies",
};

function routeFromHash() {
  return routeAliases[window.location.hash.slice(1).split("?")[0]] || "home";
}

async function updateBackendStatus() {
  const status = document.querySelector("#api-status");
  const detail = document.querySelector("#backend-status");
  const indicator = document.querySelector("#api-indicator");
  const studioBadge = document.querySelector("#studio-backend-status");
  const setStatus = (label, description, stateName) => {
    if (status) status.textContent = label;
    if (detail) detail.textContent = description;
    indicator?.classList.toggle("is-online", stateName === "online");
    indicator?.classList.toggle("is-offline", stateName === "offline");
    if (studioBadge) {
      studioBadge.innerHTML = `<i aria-hidden="true"></i> ${escapeHtml(description.toUpperCase())}`;
      const badgeIndicator = studioBadge.querySelector("i");
      badgeIndicator.classList.toggle("is-online", stateName === "online");
      badgeIndicator.classList.toggle("is-offline", stateName === "offline");
    }
  };
  try {
    const health = await apiRequest("/health/ready");
    const checks = health.checks;
    const servicesReady = health.status === "ready";
    const description = servicesReady
      ? health.model_available
        ? "Services and model ready"
        : "Queue ready · model unavailable"
      : `Database ${checks.database} · Redis ${checks.redis}`;
    setStatus(servicesReady ? "API ONLINE" : "API DEGRADED", description, servicesReady ? "online" : "offline");
  } catch (error) {
    const checks = error.data?.checks;
    if (checks) {
      setStatus("API DEGRADED", `Database ${checks.database} · Redis ${checks.redis}`, "offline");
    } else {
      setStatus("API OFFLINE", "Backend unavailable", "offline");
    }
  }
}

async function loadAccountRoute(route) {
  try {
    if (route === "generations") await loadGenerationList();
    else if (route === "voices") await loadVoiceList();
    else if (route === "dashboard") await loadDashboard();
    else if (route === "settings") await loadSettings();
  } catch (error) {
    if (state.route !== route) return;
    const target = document.querySelector("#generations-list, #voices-list, .dashboard-panel, .settings-grid");
    if (target) {
      target.innerHTML = `<p class="form-message error-text" role="alert">${escapeHtml(error.message)}</p>`;
    } else {
      notify(error.message, "error");
    }
  }
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

function readStorage(key) {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function readLegacyPreference(key, legacyKey) {
  const saved = readStorage(key);
  if (saved !== null) return saved;
  const legacy = readStorage(legacyKey);
  if (legacy !== null) writeStorage(key, legacy);
  return legacy;
}

function writeStorage(key, value) {
  try {
    window.localStorage.setItem(key, value);
    return true;
  } catch {
    notify("Preference changed for this session, but browser storage is unavailable.", "error");
    return false;
  }
}

class APIError extends Error {
  constructor(message, status, code, data) {
    super(message);
    this.name = "APIError";
    this.status = status;
    this.code = code;
    this.data = data;
  }
}

async function requestAccessRefresh() {
  if (state.refreshRequest) return state.refreshRequest;
  state.refreshRequest = (async () => {
    try {
      const response = await fetch(`${API_BASE}/auth/refresh`, {
        method: "POST",
        credentials: "include",
      });
      if (!response.ok) {
        state.accessToken = null;
        state.user = null;
        return false;
      }
      const payload = await response.json();
      state.accessToken = payload.data.access_token;
      state.user = payload.data.user;
      updateAccountControls();
      return true;
    } catch {
      state.accessToken = null;
      state.user = null;
      return false;
    } finally {
      state.refreshRequest = null;
      updateAccountControls();
    }
  })();
  return state.refreshRequest;
}

async function apiRequest(path, options = {}, retry = true) {
  const headers = new Headers(options.headers || {});
  const bodyIsForm = options.body instanceof FormData;
  if (options.body && !bodyIsForm && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (state.accessToken) headers.set("Authorization", `Bearer ${state.accessToken}`);
  let response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...options,
      headers,
      credentials: "include",
    });
  } catch {
    throw new APIError("JUGON voice services could not be reached. Confirm that the API is running.", 0, "API_UNAVAILABLE");
  }
  if (response.status === 401 && retry && path !== "/auth/refresh") {
    const refreshed = await requestAccessRefresh();
    if (refreshed) return apiRequest(path, options, false);
  }
  const payload = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) {
    throw new APIError(
      payload?.error?.message || `The request failed (${response.status}).`,
      response.status,
      payload?.error?.code || "API_REQUEST_FAILED",
      payload?.error?.data || payload?.data,
    );
  }
  return payload?.data;
}

async function playlistApiRequest(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  let response;
  try {
    response = await fetch(`${PLAYLIST_API_BASE}${path}`, { ...options, headers });
  } catch {
    throw new APIError(
      "JUGON music services could not be reached. Confirm that the playlist API is running.",
      0,
      "PLAYLIST_API_UNAVAILABLE",
    );
  }
  const payload = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) {
    throw new APIError(
      payload?.title || payload?.detail || payload?.message || `The playlist request failed (${response.status}).`,
      response.status,
      "PLAYLIST_API_REQUEST_FAILED",
    );
  }
  return payload;
}

function updateAccountControls() {
  const accountLink = document.querySelector("#account-link");
  if (!accountLink) return;
  let logoutButton = document.querySelector("#logout-button");
  if (state.user) {
    accountLink.href = "#/settings";
    accountLink.textContent = state.user.display_name || state.user.email;
    if (!logoutButton) {
      logoutButton = document.createElement("button");
      logoutButton.type = "button";
      logoutButton.id = "logout-button";
      logoutButton.className = "topbar-account";
      logoutButton.textContent = "Sign out";
      logoutButton.addEventListener("click", signOut);
      accountLink.after(logoutButton);
    }
  } else {
    accountLink.href = "#/login";
    accountLink.textContent = "Sign in";
    logoutButton?.remove();
  }
}

async function signOut() {
  try {
    if (!state.accessToken) await requestAccessRefresh();
    if (state.accessToken) await apiRequest("/auth/logout", { method: "POST" });
  } catch (error) {
    notify(error.message, "error");
  } finally {
    state.accessToken = null;
    state.user = null;
    state.sampleConfirmed = false;
    updateAccountControls();
    window.location.hash = "#/";
    notify("Signed out.", "success");
  }
}

async function saveThemePreference() {
  setTheme(state.theme === "dark" ? "light" : "dark");
  const settingsButton = document.querySelector("#settings-theme-toggle");
  if (settingsButton) {
    settingsButton.textContent = `${state.theme === "dark" ? "Dark" : "Light"} theme · Change`;
  }
  if (state.user) {
    try {
      await apiRequest("/users/me/preferences", {
        method: "PATCH",
        body: JSON.stringify({ theme: state.theme }),
      });
    } catch (error) {
      notify(`Theme changed on this device, but account preference was not saved: ${error.message}`, "error");
    }
  }
}

async function restoreSession() {
  if (await requestAccessRefresh()) render();
}

async function submitProfile(form) {
  const error = document.querySelector("#profile-error");
  error.hidden = true;
  const formData = new FormData(form);
  try {
    const updated = await apiRequest("/users/me", {
      method: "PATCH",
      body: JSON.stringify({
        display_name: formData.get("display_name") || null,
        email: formData.get("email"),
      }),
    });
    state.user = { ...state.user, ...updated };
    updateAccountControls();
    notify("Profile updated.", "success");
  } catch (requestError) {
    error.textContent = requestError.message;
    error.hidden = false;
  }
}

async function submitPasswordChange(form) {
  const error = document.querySelector("#password-error");
  error.hidden = true;
  const formData = new FormData(form);
  try {
    await apiRequest("/users/me/password", {
      method: "POST",
      body: JSON.stringify({
        current_password: formData.get("current_password"),
        new_password: formData.get("new_password"),
      }),
    });
    form.reset();
    await signOut();
    notify("Password changed. Sign in with your new password.", "success");
  } catch (requestError) {
    error.textContent = requestError.message;
    error.hidden = false;
  }
}

async function loadProtectedAudio(container, path, label = "Audio preview") {
  container.textContent = "Loading audio…";
  try {
    const blob = await apiBlob(path);
    const objectUrl = URL.createObjectURL(blob);
    container.innerHTML = `<audio controls preload="metadata" aria-label="${escapeHtml(label)}"></audio>`;
    container.querySelector("audio").src = objectUrl;
    container.querySelector("audio").addEventListener("ended", () => URL.revokeObjectURL(objectUrl), { once: true });
  } catch (error) {
    container.textContent = error.message;
  }
}

async function downloadProtectedFile(path, filename) {
  const blob = await apiBlob(path);
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

async function handleAccountAction(action, target) {
  const id = encodeURIComponent(target.dataset.id || "");
  if (action === "load-generation-audio") {
    await loadProtectedAudio(
      document.querySelector(`#generation-audio-${CSS.escape(target.dataset.id)}`),
      `/generations/${id}/audio`,
      "Generated speech",
    );
  } else if (action === "download-generation") {
    await downloadProtectedFile(`/downloads/generations/${id}`, `voice-conversion-${target.dataset.id}.wav`);
  } else if (action === "load-voice-audio") {
    await loadProtectedAudio(
      document.querySelector(`#voice-audio-${CSS.escape(target.dataset.id)}`),
      `/voices/${id}/audio`,
      "Saved voice sample",
    );
  } else if (action === "delete-generation" || action === "delete-voice") {
    const label = action === "delete-voice" ? "voice sample" : "generation";
    if (!window.confirm(`Permanently delete this ${label}? This cannot be undone.`)) return;
    await apiRequest(`/${action === "delete-voice" ? "voices" : "generations"}/${id}`, { method: "DELETE" });
    notify(`${label[0].toUpperCase()}${label.slice(1)} deleted.`, "success");
    if (state.route === "voices") await loadVoiceList();
    if (state.route === "generations") await loadGenerationList();
  } else if (action === "rename-voice") {
    const name = window.prompt("Enter a new name for this voice sample:", target.dataset.name || "");
    if (name === null) return;
    await apiRequest(`/voices/${id}`, {
      method: "PATCH",
      body: JSON.stringify({ name }),
    });
    notify("Voice sample renamed.", "success");
    await loadVoiceList();
  } else if (action === "delete-account") {
    if (!window.confirm("Permanently delete your account and all stored audio? This cannot be undone.")) return;
    const password = window.prompt("Enter your current password to confirm account deletion:");
    if (!password) return;
    await apiRequest("/users/me", {
      method: "DELETE",
      body: JSON.stringify({ current_password: password }),
    });
    state.accessToken = null;
    state.user = null;
    updateAccountControls();
    window.location.hash = "#/";
    notify("Your account and stored files were deleted.", "success");
  }
}

function requireAccountPage(route) {
  return `<section class="panel access-required"><p class="eyebrow">ACCOUNT REQUIRED</p><h2>Sign in to continue</h2><p>${route} contains private account data. Sign in to view your saved voice samples, generation history and settings.</p><div><a class="button button-primary" href="#/login">Sign in</a><a class="button button-outline" href="#/signup">Create account</a></div></section>`;
}

function setTheme(theme, persist = true) {
  state.theme = theme === "light" ? "light" : "dark";
  root.dataset.theme = state.theme;
  const toggle = document.querySelector("#theme-toggle");
  if (toggle) {
    const targetTheme = state.theme === "dark" ? "light" : "dark";
    toggle.setAttribute("aria-label", `Switch to ${targetTheme} theme`);
    toggle.title = `Switch to ${targetTheme} theme`;
  }
  if (persist) writeStorage(THEME_STORAGE_KEY, state.theme);
}

function notify(message, type = "info") {
  const region = document.querySelector("#toast-region");
  if (!region) return;
  const toast = document.createElement("div");
  toast.className = `toast toast-${type}`;
  toast.setAttribute("role", type === "error" ? "alert" : "status");
  toast.textContent = message;
  region.replaceChildren(toast);
  window.setTimeout(() => {
    if (toast.parentElement) toast.remove();
  }, 5000);
}

function pageHeader(kicker, title, description, action = "") {
  return `<header class="page-header">
    <div><p class="eyebrow">${kicker}</p><h1>${title}</h1><p class="page-description">${description}</p></div>
    ${action ? `<div class="page-header-action">${action}</div>` : ""}
  </header>`;
}

function emptyState(icon, title, description, action = "") {
  return `<div class="empty-state"><span class="empty-state-icon ${icon}" aria-hidden="true"></span><h3>${title}</h3><p>${description}</p>${action}</div>`;
}

function renderHome() {
  return `<section class="landing-hero">
    <div class="landing-copy">
      <p class="eyebrow"><span class="status-pip"></span> JUGON <span lang="ja">呪言</span> · FIND YOUR SOUND</p>
      <h1>Find your<br /><span>sound.</span></h1>
      <p class="hero-description">Follow your mood into music, build playlists that feel like you, and create speech with a voice you have permission to reproduce.</p>
      <div class="hero-actions"><a class="button button-primary" href="#/playlists">Explore music &amp; moods <span aria-hidden="true">→</span></a><a class="button button-outline" href="#/studio">Open voice studio</a></div>
      <p class="consent-note"><span aria-hidden="true">!</span> Only use voices you own or have explicit permission to reproduce.</p>
    </div>
    <div class="hero-console" aria-label="JUGON music and voice workspace">
      <div class="console-top"><span>JUGON / 001</span><span class="console-live"><i></i> YOUR SOUND</span></div>
      <div class="console-wave" aria-hidden="true"><div class="wave-axis"></div><svg viewBox="0 0 640 160" preserveAspectRatio="none"><path d="M0 80h38l10-8 9 15 13-38 12 70 13-52 10 18h34l9-10 10 17 12-45 13 74 12-57 11 21h31l10-11 11 16 12-38 13 69 12-48 12 12h38l10-8 9 15 13-39 12 66 13-48 11 14h34l9-12 11 18 12-45 13 68 12-47 11 18h37l10-11 10 15 13-37 12 63 13-43 12 12h40" /></svg></div>
      <div class="console-readout"><div><span>DISCOVER</span><strong>BY YOUR MOOD</strong></div><div><span>CREATE</span><strong>WITH YOUR VOICE</strong></div><div><span>KEEP</span><strong>YOUR PLAYLISTS</strong></div></div>
      <div class="console-footer"><span>JUGON AUDIO WORKSPACE</span><span lang="ja">呪言</span></div>
    </div>
  </section>
  <section class="landing-section">
    <div class="section-heading"><div><p class="eyebrow">THE JUGON FLOW</p><h2>Explore, collect, create.</h2></div><p>Music for your moods and voice tools for your words.</p></div>
    <div class="feature-grid workflow-grid">
      <article class="feature-card"><span class="feature-index">01 / DISCOVER</span><span class="feature-icon icon-library" aria-hidden="true"></span><h3>Explore by mood</h3><p>Organize songs around the moods and artists you want to hear more of.</p></article>
      <article class="feature-card"><span class="feature-index">02 / COLLECT</span><span class="feature-icon icon-audio" aria-hidden="true"></span><h3>Build your playlists</h3><p>Keep favorite tracks in personal collections that are easy to revisit and edit.</p></article>
      <article class="feature-card"><span class="feature-index">03 / CREATE</span><span class="feature-icon icon-mic" aria-hidden="true"></span><h3>Give words a voice</h3><p>Use an authorized voice sample to generate speech, then listen to and download the result.</p></article>
    </div>
  </section>
  <section class="landing-section product-callout">
    <div><p class="eyebrow">ONE AUDIO WORKSPACE</p><h2>Music for your mood.<br />A voice for your words.</h2><p>Keep mood-based playlists and consent-first voice projects together in JUGON.</p></div>
    <div class="callout-links"><a href="#/playlists">Explore your playlists <span>→</span></a><a href="#/voices">Voice library <span>→</span></a><a href="#/generations">Generation history <span>→</span></a></div>
  </section>
  <section class="notice-panel"><span class="notice-mark" aria-hidden="true">!</span><p><strong>Responsible voice use</strong><br />Voice cloning can affect real people. Only clone your own voice or voices you have clear, informed permission to use. Do not impersonate others or mislead listeners.</p><a href="#/help">Read our usage guidance</a></section>`;
}

function renderPlaylistList() {
  if (state.playlists === null) return '<p class="loading-line">Loading playlists…</p>';
  return state.playlists.length
    ? state.playlists.map((item) => `<article class="generation-entry"><div class="generation-main"><span class="file-icon" aria-hidden="true"></span><div><strong>${escapeHtml(item.playlistName)}</strong><span>${escapeHtml(item.mood)} · ${escapeHtml(item.artist)}</span></div></div><div class="generation-actions"><button class="button button-outline button-small" type="button" data-action="select-playlist" data-id="${escapeHtml(item.id)}" aria-pressed="${item.id === state.selectedPlaylistId}">View songs</button><button class="button button-outline button-small" type="button" data-action="edit-playlist" data-id="${escapeHtml(item.id)}">Edit</button><button class="button button-outline button-small" type="button" data-action="delete-playlist" data-id="${escapeHtml(item.id)}">Delete</button></div></article>`).join("")
    : emptyState("icon-library", "No playlists yet", "Create a playlist to start organizing music by mood.");
}

function renderPlaylistSongs() {
  if (state.songs === null) return '<p class="loading-line">Loading songs…</p>';
  const selectedPlaylist = state.playlists?.find((item) => item.id === state.selectedPlaylistId);
  if (!selectedPlaylist) return emptyState("icon-library", "Select a playlist", "Choose a playlist above to see its songs.");
  const songs = state.songs.filter((song) => song.playlistId === state.selectedPlaylistId);
  return songs.length
    ? songs.map((song) => `<article class="generation-entry"><div class="generation-main"><span class="file-icon" aria-hidden="true"></span><div><strong>${escapeHtml(song.title)}</strong><span>${escapeHtml(song.artist)}</span></div></div><div class="generation-actions"><button class="button button-outline button-small" type="button" data-action="edit-song" data-id="${escapeHtml(song.id)}">Edit</button><button class="button button-outline button-small" type="button" data-action="delete-song" data-id="${escapeHtml(song.id)}">Delete</button></div></article>`).join("")
    : emptyState("icon-audio", "No songs in this playlist", "Add a song using the form above.");
}

function renderPlaylistWorkspace() {
  const playlists = state.playlists;
  const selectedPlaylist = playlists?.find((item) => item.id === state.selectedPlaylistId);
  const playlistOptions = (playlists || []).map((item) =>
    `<option value="${escapeHtml(item.id)}" ${item.id === state.selectedPlaylistId ? "selected" : ""}>${escapeHtml(item.playlistName)}</option>`,
  ).join("");
  return `${pageHeader("JUGON / MUSIC & MOOD", "Your playlists", "Explore music through mood-based collections and keep favorite tracks together.", '<span class="backend-badge"><i></i> MUSIC SERVICE</span>')}
    <div class="settings-grid">
      <section class="panel settings-panel"><p class="eyebrow">PLAYLIST DETAILS</p><h2 id="playlist-form-title">Create a playlist</h2><form id="playlist-form"><input type="hidden" name="recordId" /><label class="field-label" for="playlist-name">PLAYLIST NAME</label><input id="playlist-name" name="playlistName" maxlength="160" required placeholder="e.g. Morning focus" /><label class="field-label" for="playlist-mood">MOOD</label><input id="playlist-mood" name="mood" maxlength="100" required placeholder="e.g. Calm" /><label class="field-label" for="playlist-artist">ARTIST</label><input id="playlist-artist" name="artist" maxlength="160" required placeholder="Favorite artist" /><p id="playlist-form-error" class="form-message error-text" role="alert" hidden></p><button id="playlist-submit" class="button button-primary" type="submit">Create playlist</button> <button class="button button-outline" type="button" data-action="reset-playlist-form" hidden>Cancel edit</button></form></section>
      <section class="panel settings-panel"><p class="eyebrow">TRACK DETAILS</p><h2 id="song-form-title">Add a song</h2><form id="song-form"><input type="hidden" name="recordId" /><label class="field-label" for="song-playlist">PLAYLIST</label><select id="song-playlist" name="playlistId" required ${playlists?.length ? "" : "disabled"}>${playlists?.length ? playlistOptions : '<option value="">Create a playlist first</option>'}</select><label class="field-label" for="song-title">SONG TITLE</label><input id="song-title" name="title" maxlength="160" required placeholder="Song title" /><label class="field-label" for="song-artist">ARTIST</label><input id="song-artist" name="artist" maxlength="160" required placeholder="Artist name" /><p id="song-form-error" class="form-message error-text" role="alert" hidden></p><button id="song-submit" class="button button-primary" type="submit" ${playlists?.length ? "" : "disabled"}>Add song</button> <button class="button button-outline" type="button" data-action="reset-song-form" hidden>Cancel edit</button></form></section>
    </div>
    <section class="panel library-panel"><div class="section-heading"><div><p class="eyebrow">YOUR COLLECTION</p><h2>Playlists</h2></div></div><div id="playlists-list">${renderPlaylistList()}</div></section>
    <section class="panel library-panel"><div class="section-heading"><div><p class="eyebrow">TRACK LIST</p><h2>${selectedPlaylist ? escapeHtml(selectedPlaylist.playlistName) : "Playlist songs"}</h2></div></div><div id="playlist-songs">${renderPlaylistSongs()}</div></section>`;
}

async function loadPlaylistData() {
  try {
    const [playlists, songs] = await Promise.all([
      playlistApiRequest("/Playlists"),
      playlistApiRequest("/Songs"),
    ]);
    if (state.route !== "playlists") return;
    state.playlists = playlists;
    state.songs = songs;
    if (!playlists.some((item) => item.id === state.selectedPlaylistId)) {
      state.selectedPlaylistId = playlists[0]?.id || null;
    }
    renderPlaylistCollections();
  } catch (error) {
    if (state.route !== "playlists") return;
    const playlistList = document.querySelector("#playlists-list");
    const songList = document.querySelector("#playlist-songs");
    const message = `<p class="form-message error-text" role="alert">${escapeHtml(error.message)}</p>`;
    if (playlistList) playlistList.innerHTML = message;
    if (songList) songList.innerHTML = message;
  }
}

function renderPlaylistCollections() {
  const playlistList = document.querySelector("#playlists-list");
  const songList = document.querySelector("#playlist-songs");
  const songSelect = document.querySelector("#song-playlist");
  const selectedPlaylist = state.playlists?.find((item) => item.id === state.selectedPlaylistId);
  if (!playlistList || !songList || !songSelect) return;
  playlistList.innerHTML = renderPlaylistList();
  songList.innerHTML = renderPlaylistSongs();
  songSelect.innerHTML = state.playlists.length
    ? state.playlists.map((item) => `<option value="${escapeHtml(item.id)}">${escapeHtml(item.playlistName)}</option>`).join("")
    : '<option value="">Create a playlist first</option>';
  songSelect.disabled = !state.playlists.length;
  songSelect.value = state.selectedPlaylistId || "";
  document.querySelector("#song-submit").disabled = !state.playlists.length;
  document.querySelector("#playlist-songs").previousElementSibling.querySelector("h2").textContent =
    selectedPlaylist ? selectedPlaylist.playlistName : "Playlist songs";
}

function resetPlaylistForm() {
  const form = document.querySelector("#playlist-form");
  if (!form) return;
  form.reset();
  form.elements.namedItem("recordId").value = "";
  document.querySelector("#playlist-form-title").textContent = "Create a playlist";
  document.querySelector("#playlist-submit").textContent = "Create playlist";
  form.querySelector('[data-action="reset-playlist-form"]').hidden = true;
  document.querySelector("#playlist-form-error").hidden = true;
}

function resetSongForm() {
  const form = document.querySelector("#song-form");
  if (!form) return;
  form.reset();
  form.elements.namedItem("recordId").value = "";
  document.querySelector("#song-form-title").textContent = "Add a song";
  document.querySelector("#song-submit").textContent = "Add song";
  form.querySelector('[data-action="reset-song-form"]').hidden = true;
  document.querySelector("#song-form-error").hidden = true;
  if (state.selectedPlaylistId) form.elements.namedItem("playlistId").value = state.selectedPlaylistId;
}

async function submitPlaylist(form) {
  const data = Object.fromEntries(new FormData(form));
  const id = data.recordId;
  delete data.recordId;
  const button = document.querySelector("#playlist-submit");
  button.disabled = true;
  try {
    await playlistApiRequest(id ? `/Playlists/${encodeURIComponent(id)}` : "/Playlists", {
      method: id ? "PUT" : "POST",
      body: JSON.stringify(data),
    });
    resetPlaylistForm();
    await loadPlaylistData();
    notify(id ? "Playlist updated." : "Playlist created.", "success");
  } catch (error) {
    const message = document.querySelector("#playlist-form-error");
    if (message) {
      message.textContent = error.message;
      message.hidden = false;
    } else {
      notify(error.message, "error");
    }
  } finally {
    button.disabled = false;
  }
}

async function submitSong(form) {
  const data = Object.fromEntries(new FormData(form));
  const id = data.recordId;
  delete data.recordId;
  const button = document.querySelector("#song-submit");
  button.disabled = true;
  try {
    await playlistApiRequest(id ? `/Songs/${encodeURIComponent(id)}` : "/Songs", {
      method: id ? "PUT" : "POST",
      body: JSON.stringify(data),
    });
    resetSongForm();
    await loadPlaylistData();
    notify(id ? "Song updated." : "Song added.", "success");
  } catch (error) {
    const message = document.querySelector("#song-form-error");
    if (message) {
      message.textContent = error.message;
      message.hidden = false;
    } else {
      notify(error.message, "error");
    }
  } finally {
    button.disabled = false;
  }
}

function renderStudio() {
  return `${pageHeader("WORKSPACE / STUDIO", "Voice studio", "Record or upload a voice sample, confirm it, then generate speech from your script.", `<span id="studio-backend-status" class="backend-badge">CHECKING BACKEND</span>`)}
    <section class="consent-strip"><span class="notice-mark" aria-hidden="true">!</span><p>Use only a voice you own or have explicit permission to reproduce. Your sample is uploaded when you confirm and save it, then submitted for processing when you choose Generate.</p></section>
    <div class="studio-grid">
      <section class="panel studio-input-panel" aria-labelledby="sample-title">
        <div class="panel-heading"><div class="step-tag">01 <span>VOICE SOURCE</span></div><div><h2 id="sample-title">Add a voice sample</h2><p>Record or choose an audio file to use as your source.</p></div></div>
        <div class="record-console">
          <div class="record-status-row"><span id="record-indicator" class="status-indicator" aria-hidden="true"></span><span id="record-status" role="status" aria-live="polite">Ready for input</span><span id="record-timer" class="timer" aria-label="Recording duration">00:00</span></div>
          <div class="signal-display" aria-hidden="true"><span class="signal-label">INPUT SIGNAL</span><svg viewBox="0 0 640 88" preserveAspectRatio="none"><path d="M0 44h36l8-5 8 10 10-18 12 30 12-24 10 12h26l8-4 8 8 10-19 12 29 12-22 10 8h30l8-5 10 11 10-25 12 35 12-30 10 14h26l8-4 10 9 10-20 12 30 12-22 10 7h30l8-6 10 12 10-27 12 37 12-31 10 15h26l8-4 10 8 10-18 12 28 12-19 10 5h30l8-5 10 10 10-22 12 32 12-26 10 11h34" /></svg><span class="signal-scale"><span id="signal-time">00:00</span><span id="signal-mode">STANDBY</span></span></div>
          <button id="record-button" class="button button-record" type="button"><span class="record-button-dot" aria-hidden="true"></span><span id="record-button-label">Start recording</span></button>
          <p id="record-hint" class="control-hint">Microphone access is requested by your browser.</p>
        </div>
        <div class="upload-row"><span>OR UPLOAD AN AUDIO FILE</span><label for="audio-upload" class="button button-outline upload-button">Browse files</label><input id="audio-upload" class="visually-hidden" type="file" accept="audio/*" aria-label="Upload an audio sample" /><p>WAV, MP3, M4A, OGG or WebM</p></div>
        <p id="record-error" class="form-message error-text" role="alert" hidden></p>
        <div id="sample-preview" class="sample-preview" hidden><div class="sample-preview-top"><div><span class="eyebrow">SAMPLE PREVIEW</span><strong id="sample-name"></strong></div><span id="sample-state" class="state-chip">UNCONFIRMED</span></div><audio id="recording-player" controls preload="metadata">Your browser does not support audio playback.</audio><label id="voice-consent-control" class="consent-checkbox"><input id="voice-consent-check" type="checkbox" /><span>I own this voice or have explicit permission to reproduce it.</span></label><div class="sample-actions"><button id="confirm-sample" class="button button-primary" type="button">Confirm and save sample</button><button id="record-again-button" class="button button-outline" type="button">Replace sample</button></div></div>
      </section>
      <section class="panel script-panel" aria-labelledby="script-title">
        <div class="panel-heading"><div class="step-tag">02 <span>TEXT INPUT</span></div><div><h2 id="script-title">Write your script</h2><p>Text will be spoken using the confirmed voice sample.</p></div></div>
        <label class="field-label" for="text-input">SCRIPT <span>UP TO 1,000 CHARACTERS</span></label>
        <textarea id="text-input" rows="7" maxlength="1000" placeholder="Enter the words you want to hear..." disabled></textarea>
        <label class="field-label" for="language-select">SPEECH LANGUAGE</label>
        <select id="language-select" aria-label="Speech language">
          <option value="en">English</option><option value="ar">Arabic</option><option value="cs">Czech</option>
          <option value="de">German</option><option value="es">Spanish</option><option value="fr">French</option>
          <option value="hi">Hindi</option><option value="hu">Hungarian</option><option value="it">Italian</option>
          <option value="ja">Japanese</option><option value="ko">Korean</option><option value="nl">Dutch</option>
          <option value="pl">Polish</option><option value="pt">Portuguese</option><option value="ru">Russian</option>
          <option value="tr">Turkish</option><option value="zh-cn">Chinese (Simplified)</option>
        </select>
        <div class="text-meta"><span id="text-hint">Confirm a voice sample to begin.</span><span><span id="character-count">0</span> / 1000</span></div>
        <div class="script-footer"><p>Review your text before sending it for processing.</p><button id="generate-button" class="button button-primary" type="button" disabled><span id="generate-spinner" class="spinner" hidden></span><span id="generate-button-label">Generate speech</span><span aria-hidden="true">→</span></button></div>
        <p id="generate-error" class="form-message error-text" role="alert" hidden></p>
      </section>
    </div>
    <section class="panel result-panel" aria-labelledby="result-title"><div class="result-panel-header"><div class="panel-heading"><div class="step-tag">03 <span>AUDIO OUTPUT</span></div><div><h2 id="result-title">Generated result</h2><p id="result-description">Your converted audio and file details will appear here.</p></div></div><span id="result-state" class="state-chip">WAITING FOR INPUT</span></div>
      <div id="result-empty" class="result-empty"><span class="output-icon" aria-hidden="true"></span><div><strong>No output generated</strong><p>Confirm a voice sample and add a script to create your audio.</p></div></div>
      <div id="result-content" class="result-content" hidden><div class="result-file"><span class="file-icon" aria-hidden="true"></span><div><strong id="result-filename">voice-conversion.wav</strong><span id="result-file-meta">Audio output</span></div><span id="result-duration" class="duration-label">--:--</span></div><audio id="result-player" controls preload="metadata">Your browser does not support audio playback.</audio><div class="result-download-row"><span id="result-ready-message">Output ready for review.</span><a id="download-link" class="button button-outline" download="voice-conversion.wav"><span class="download-icon" aria-hidden="true"></span>Download audio</a></div></div>
      <div id="processing-state" class="processing-state" hidden><span class="spinner spinner-large" aria-hidden="true"></span><div><strong>Creating your JUGON voice generation</strong><p id="processing-message">Sending your authorized sample and script to the JUGON voice service…</p></div><span class="processing-indicator">IN PROGRESS</span></div>
    </section>
    <p class="studio-footnote">Voice samples and generated audio are stored in your configured private storage until deleted. Only use recordings you have permission to reproduce.</p>`;
}

function renderDashboard() {
  const sessionResult = state.result
    ? `<div class="session-result"><div class="result-file"><span class="file-icon" aria-hidden="true"></span><div><strong>${escapeHtml(state.result.filename)}</strong><span>Current browser session</span></div><a class="button button-small button-outline" href="#/generations">View output</a></div></div>`
    : emptyState("icon-audio", "No generations yet", "Generated audio from this browser session will be available here.", '<a class="button button-outline" href="#/studio">Open voice studio</a>');
  return `${pageHeader("JUGON / OVERVIEW", "Good to see you.", "Your music and voice activity, together.", '<span class="backend-badge"><i></i> LOADING ACCOUNT</span>')}
    <div class="metric-grid"><article class="metric-card"><span>GENERATIONS</span><strong>—</strong><small>Loading your voice activity</small></article><article class="metric-card"><span>VOICE SAMPLES</span><strong>—</strong><small>Loading your saved library</small></article><article class="metric-card"><span>ACCOUNT</span><strong>—</strong><small>Loading your account status</small></article></div>
    <section class="panel dashboard-panel"><div class="section-heading"><div><p class="eyebrow">RECENT ACTIVITY</p><h2>Recent generations</h2></div><a class="text-link" href="#/generations">View all <span aria-hidden="true">→</span></a></div>${sessionResult}</section>
    <section class="panel quickstart-panel"><div><p class="eyebrow">READY WHEN YOU ARE</p><h2>Start with a voice sample.</h2><p>Record or upload a sample, add your script and review the generated output.</p></div><a class="button button-primary" href="#/studio">Open voice studio <span aria-hidden="true">→</span></a></section>`;
}

function renderGenerations() {
  const content = state.result
    ? `<div class="generation-row"><div class="generation-main"><span class="file-icon" aria-hidden="true"></span><div><strong>${escapeHtml(state.result.filename)}</strong><span>Generated in this session · ${escapeHtml(state.result.duration || "Duration unavailable")}</span></div></div><audio controls preload="metadata" src="${escapeHtml(state.result.url)}"></audio><a class="button button-outline button-small" href="${escapeHtml(state.result.url)}" download="${escapeHtml(state.result.filename)}">Download</a></div><p class="backend-footnote">Your saved JUGON jobs also appear in this library.</p>`
    : emptyState("icon-audio", "Nothing generated yet", "Your saved JUGON speech generations will appear here.", '<a class="button button-primary" href="#/studio">Create a generation</a>');
  return `${pageHeader("WORKSPACE / LIBRARY", "My generations", "Review and download your generated audio.", '<a class="button button-primary" href="#/studio">New generation</a>')}<section class="panel library-panel"><div class="table-heading"><span>FILE</span><span>PLAYBACK</span><span>ACTION</span></div><div id="generations-list">${state.user ? '<p class="loading-line">Loading your generations…</p>' : content}</div></section>`;
}

function renderVoices() {
  const sample = state.sample
    ? `<div class="voice-row"><div class="voice-name"><span class="voice-avatar" aria-hidden="true">J</span><div><strong>${escapeHtml(state.sample.name)}</strong><span>${state.sampleConfirmed ? "Confirmed for this session" : "Preview only · not confirmed"} · ${escapeHtml(state.sample.source)}</span></div></div><audio controls preload="metadata" src="${escapeHtml(state.sample.url)}"></audio><button class="button button-outline button-small" type="button" data-action="remove-session-sample">Remove</button></div>`
    : emptyState("icon-library", "Your voice library is empty", "Sign in to view saved samples, or add an authorized sample in the studio.", '<a class="button button-outline" href="#/studio">Add a voice sample</a>');
  return `${pageHeader("WORKSPACE / LIBRARY", "Voice library", "Manage your saved voice samples.", '<a class="button button-primary" href="#/studio">Add voice sample</a>')}<section class="panel library-panel"><div class="section-heading"><div><p class="eyebrow">SAVED VOICES</p><h2>Voice samples</h2></div><span class="backend-badge"><i></i> ${state.user ? "PRIVATE TO YOUR ACCOUNT" : "SIGN IN REQUIRED"}</span></div><div id="voices-list">${state.user ? '<p class="loading-line">Loading your voice samples…</p>' : sample}</div></section>`;
}

function renderSettings() {
  return `${pageHeader("ACCOUNT / PREFERENCES", "Account settings", "Manage your profile, security and preferences.")}
    <div class="settings-grid"><section class="panel settings-panel"><p class="eyebrow">PROFILE</p><h2>Personal information</h2><form id="profile-form"><label class="field-label" for="profile-name">DISPLAY NAME</label><input id="profile-name" name="display_name" maxlength="120" autocomplete="name" /><label class="field-label" for="profile-email">EMAIL ADDRESS</label><input id="profile-email" name="email" type="email" required autocomplete="email" /><p id="profile-error" class="form-message error-text" role="alert" hidden></p><button class="button button-outline" type="submit">Save profile</button></form></section>
    <section class="panel settings-panel"><p class="eyebrow">PREFERENCES</p><h2>Appearance</h2><p>Choose how JUGON looks on this device.</p><div class="setting-row"><div><strong>Color theme</strong><span>Saved to your account and this browser</span></div><button id="settings-theme-toggle" class="button button-outline" type="button">${state.theme === "dark" ? "Dark theme" : "Light theme"} · Change</button></div><div class="setting-row"><div><strong>Cookie preferences</strong><span>Manage optional local preferences</span></div><button class="button button-outline" type="button" data-action="open-cookies">Manage</button></div></section>
    <section class="panel settings-panel"><p class="eyebrow">SECURITY</p><h2>Change password</h2><form id="password-form"><label class="field-label" for="current-password">CURRENT PASSWORD</label><input id="current-password" name="current_password" type="password" autocomplete="current-password" required /><label class="field-label" for="new-password">NEW PASSWORD · 10 CHARACTERS MINIMUM</label><input id="new-password" name="new_password" type="password" minlength="10" maxlength="128" autocomplete="new-password" required /><p id="password-error" class="form-message error-text" role="alert" hidden></p><button class="button button-outline" type="submit">Update password</button></form></section>
    <section class="panel settings-panel account-danger"><p class="eyebrow">ACCOUNT MANAGEMENT</p><h2>Delete account</h2><p>Account deletion permanently removes your saved samples, generations and profile.</p><button class="button button-outline" type="button" data-action="delete-account">Delete account</button></section></div>`;
}

async function apiBlob(path) {
  const fetchAudio = () => fetch(`${API_BASE}${path}`, {
    headers: state.accessToken ? { Authorization: `Bearer ${state.accessToken}` } : {},
    credentials: "include",
  });
  let response = await fetchAudio();
  if (response.status === 401 && await requestAccessRefresh()) response = await fetchAudio();
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new APIError(payload?.error?.message || "Audio could not be loaded.", response.status, payload?.error?.code);
  }
  return response.blob();
}

function formatDate(value) {
  if (!value) return "Date unavailable";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? "Date unavailable" : parsed.toLocaleString();
}

function renderRemoteGeneration(generation) {
  const status = String(generation.status || "queued").toUpperCase();
  const output = generation.status === "completed"
    ? `<div class="remote-audio" id="generation-audio-${escapeHtml(generation.id)}"><button class="button button-outline button-small" type="button" data-action="load-generation-audio" data-id="${escapeHtml(generation.id)}">Load player</button></div><button class="button button-outline button-small" type="button" data-action="download-generation" data-id="${escapeHtml(generation.id)}">Download</button><button class="button button-outline button-small" type="button" data-action="delete-generation" data-id="${escapeHtml(generation.id)}">Delete</button>`
    : `<span class="state-chip ${generation.status === "failed" ? "state-chip-error" : ""}">${status}</span><button class="button button-outline button-small" type="button" data-action="delete-generation" data-id="${escapeHtml(generation.id)}" aria-label="Delete generation">Delete</button>`;
  const error = generation.error_message
    ? `<p class="form-message error-text">${escapeHtml(generation.error_message)}</p>`
    : "";
  return `<article class="generation-entry"><div class="generation-main"><span class="file-icon" aria-hidden="true"></span><div><strong>JUGON speech · ${escapeHtml(generation.id.slice(0, 8))}</strong><span>${escapeHtml(formatDate(generation.created_at))} · ${escapeHtml(generation.text.slice(0, 140))}</span></div></div><span class="state-chip ${generation.status === "completed" ? "state-chip-success" : generation.status === "failed" ? "state-chip-error" : ""}">${status}</span><div class="generation-actions">${output}</div>${error}</article>`;
}

async function loadGenerationList() {
  const list = document.querySelector("#generations-list");
  if (!list) return;
  const result = await apiRequest("/generations?limit=50&offset=0");
  if (state.route !== "generations") return;
  list.innerHTML = result.length
    ? result.map(renderRemoteGeneration).join("")
    : emptyState("icon-audio", "Nothing generated yet", "Generated audio jobs will appear here with playback and download controls.", '<a class="button button-primary" href="#/studio">Create a generation</a>');
}

async function loadVoiceList() {
  const list = document.querySelector("#voices-list");
  if (!list) return;
  const result = await apiRequest("/voices?limit=100&offset=0");
  if (state.route !== "voices") return;
  if (!result.length) {
    list.innerHTML = emptyState("icon-library", "Your voice library is empty", "Upload and confirm a voice sample in the studio to save it to your account.", '<a class="button button-outline" href="#/studio">Add a voice sample</a>');
    return;
  }
  list.innerHTML = result.map((voice) => `<article class="voice-row"><div class="voice-name"><span class="voice-avatar" aria-hidden="true">J</span><div><strong>${escapeHtml(voice.name)}</strong><span>${escapeHtml(voice.format.toUpperCase())} · ${voice.duration_seconds}s · ${escapeHtml(formatDate(voice.created_at))}</span></div></div><div class="voice-actions"><button class="button button-outline button-small" type="button" data-action="load-voice-audio" data-id="${escapeHtml(voice.id)}">Load preview</button><button class="button button-outline button-small" type="button" data-action="rename-voice" data-id="${escapeHtml(voice.id)}" data-name="${escapeHtml(voice.name)}">Rename</button></div><button class="button button-outline button-small" type="button" data-action="delete-voice" data-id="${escapeHtml(voice.id)}">Delete</button><div class="remote-audio" id="voice-audio-${escapeHtml(voice.id)}"></div></article>`).join("");
}

async function loadDashboard() {
  const [profile, generations, voices] = await Promise.all([
    apiRequest("/users/me"),
    apiRequest("/generations?limit=5&offset=0"),
    apiRequest("/voices?limit=100&offset=0"),
  ]);
  if (state.route !== "dashboard") return;
  const metrics = document.querySelectorAll(".metric-card");
  if (metrics.length === 3) {
    metrics[0].querySelector("strong").textContent = String(generations.length);
    metrics[0].querySelector("small").textContent = "Generation jobs in your account";
    metrics[1].querySelector("strong").textContent = String(voices.length);
    metrics[1].querySelector("small").textContent = "Saved voice samples";
    metrics[2].querySelector("strong").textContent = profile.preferences?.theme || "Active";
    metrics[2].querySelector("small").textContent = `${profile.role} account`;
  }
  const panel = document.querySelector(".dashboard-panel");
  if (!panel) return;
  const rows = generations.length
    ? generations.map((item) => `<div class="generation-entry"><div class="generation-main"><span class="file-icon" aria-hidden="true"></span><div><strong>${escapeHtml(item.status === "completed" ? `JUGON speech · ${item.id.slice(0, 8)}` : `Generation · ${item.status}`)}</strong><span>${escapeHtml(formatDate(item.created_at))} · ${escapeHtml(item.text.slice(0, 100))}</span></div></div><a class="text-link" href="#/generations">Details →</a></div>`).join("")
    : emptyState("icon-audio", "No generations yet", "Your completed and in-progress jobs will appear here.", '<a class="button button-outline" href="#/studio">Open voice studio</a>');
  panel.querySelector(".session-result").outerHTML = `<div class="session-result">${rows}</div>`;
}

async function loadSettings() {
  const result = await apiRequest("/users/me");
  if (state.route !== "settings") return;
  document.querySelector("#profile-name").value = result.display_name || "";
  document.querySelector("#profile-email").value = result.email;
  if (result.preferences?.theme && result.preferences.theme !== "system") {
    setTheme(result.preferences.theme, true);
  }
}

function renderPricing() {
  return `${pageHeader("JUGON / PLANS & BILLING", "Plans & billing", "JUGON account and creation features are available; paid plans are not configured in this deployment.", '<span class="backend-badge"><i></i> BILLING NOT CONNECTED</span>')}
    <div class="pricing-grid"><article class="plan-card"><p class="eyebrow">PERSONAL</p><h2>JUGON account</h2><p class="plan-price">Available <span>/ no charge collected</span></p><p>Explore the features enabled for this deployment.</p><ul><li>Mood-based playlists</li><li>Private voice library</li><li>Voice generation jobs</li></ul><a class="button button-outline" href="#/studio">Open voice studio</a></article>
    <article class="plan-card plan-featured"><span class="plan-tag">FOR TEAMS</span><p class="eyebrow">PRODUCTION</p><h2>Professional</h2><p class="plan-price">Contact us <span>/ billing not configured</span></p><p>For teams with authorized voice workflows and operational needs.</p><ul><li>Usage-based processing</li><li>Managed voice library</li><li>Team access controls</li></ul><button class="button button-primary" type="button" data-action="billing-required">Billing not available</button></article>
    <article class="plan-card"><p class="eyebrow">CUSTOM</p><h2>Enterprise</h2><p class="plan-price">Let’s talk</p><p>For organizations with specific deployment needs.</p><ul><li>Custom service integration</li><li>Identity and access management</li><li>Operational support</li></ul><a class="button button-outline" href="#/help">Contact support</a></article></div>
    <p class="backend-footnote">Plan names and features are editable product placeholders, not active offers. No payment or subscription is collected by this frontend.</p>`;
}

function renderHelp() {
  return `${pageHeader("JUGON / SUPPORT", "Help & FAQ", "Guidance for music discovery, playlists, and responsible voice generation.")}
    <section class="panel help-panel"><p class="eyebrow">GETTING STARTED</p><h2>Using the voice studio</h2>
    <details><summary>How do I create a voice generation?</summary><p>Sign in, upload or record a voice sample you have permission to use, confirm the consent prompt, then write your script and submit it. The generation appears in your history when the configured voice model is available.</p></details>
    <details><summary>Why is voice generation unavailable?</summary><p>Generation requires a running JUGON API and worker, plus an XTTS-v2 model configured by the operator. Check the service status and contact your administrator if the model is unavailable.</p></details>
    <details><summary>Can I use a voice sample without permission?</summary><p>No. Only clone your own voice or a voice you have explicit permission to use. Do not impersonate someone or create audio intended to mislead listeners.</p></details>
    <details><summary>Are my recordings saved?</summary><p>Confirmed voice samples and generated audio are stored by the configured private storage service and associated with your account. You can delete saved samples and completed generations from your library.</p></details>
    <details><summary>How do I discover music and save playlists?</summary><p>Open Music &amp; mood to create a playlist around a mood or artist, then add and manage songs in that collection.</p></details>
    <details><summary>How do I create an account?</summary><p>Register with your email and a password of at least ten characters. Password-reset emails are available when SMTP delivery is configured by the operator.</p></details></section>
    <section class="notice-panel"><span class="notice-mark" aria-hidden="true">!</span><p><strong>Responsible voice use</strong><br />Only create or use voice replicas with the speaker’s permission. You are responsible for following applicable laws and obtaining appropriate consent.</p></section>`;
}

function authShell(kind) {
  const login = kind === "login";
  const signup = kind === "signup";
  const resetToken = kind === "reset"
    ? new URLSearchParams(window.location.hash.split("?")[1] || "").get("token")
    : null;
  const title = login ? "Welcome back" : signup ? "Create your account" : resetToken ? "Choose a new password" : "Reset your password";
  const description = login
    ? "Sign in to access your workspace."
    : signup
      ? "Set up an account to manage your voice projects."
      : resetToken
        ? "Create a new password for your account."
        : "Enter your email and we’ll send password reset instructions.";
  let fields;
  if (kind === "reset") {
    fields = resetToken
      ? `<input type="hidden" name="token" value="${escapeHtml(resetToken)}" /><label class="field-label" for="auth-password">NEW PASSWORD</label><div class="password-field"><input id="auth-password" name="password" type="password" autocomplete="new-password" minlength="10" maxlength="128" required placeholder="At least 10 characters" /><button class="password-toggle" type="button" data-action="toggle-password" aria-label="Show password" aria-pressed="false">Show</button></div><label class="field-label" for="auth-confirm">CONFIRM NEW PASSWORD</label><div class="password-field"><input id="auth-confirm" name="confirm" type="password" autocomplete="new-password" minlength="10" maxlength="128" required placeholder="Re-enter your password" /><button class="password-toggle" type="button" data-action="toggle-confirm" aria-label="Show confirmation password" aria-pressed="false">Show</button></div>`
      : `<label class="field-label" for="auth-email">EMAIL ADDRESS</label><input id="auth-email" name="email" type="email" autocomplete="email" required placeholder="you@company.com" />`;
  } else {
    fields = `<label class="field-label" for="auth-email">EMAIL ADDRESS</label><input id="auth-email" name="email" type="email" autocomplete="email" required placeholder="you@company.com" />
      <div class="password-label"><label class="field-label" for="auth-password">PASSWORD</label>${login ? "" : '<span>10 characters minimum</span>'}</div>
      <div class="password-field"><input id="auth-password" name="password" type="password" autocomplete="${login ? "current-password" : "new-password"}" minlength="${login ? "1" : "10"}" maxlength="128" required placeholder="Enter your password" /><button class="password-toggle" type="button" data-action="toggle-password" aria-label="Show password" aria-pressed="false">Show</button></div>
      ${signup ? '<label class="field-label" for="auth-confirm">CONFIRM PASSWORD</label><div class="password-field"><input id="auth-confirm" name="confirm" type="password" autocomplete="new-password" minlength="10" maxlength="128" required placeholder="Re-enter your password" /><button class="password-toggle" type="button" data-action="toggle-confirm" aria-label="Show confirmation password" aria-pressed="false">Show</button></div><label class="consent-checkbox"><input type="checkbox" name="voice-consent" required /><span>I will only clone voices I own or have explicit permission to use.</span></label><label class="consent-checkbox"><input type="checkbox" name="terms-accepted" required /><span>I agree to the <a href="#/terms">terms and conditions</a> and have read the <a href="#/privacy">privacy policy</a>.</span></label>' : ""}
      ${login ? '<div class="auth-inline-link"><a href="#/reset-password">Forgot password?</a></div>' : ""}`;
  }
  return `<div class="auth-layout"><section class="auth-card"><div class="auth-brand"><span class="brand-mark" aria-hidden="true">呪</span><span class="brand-lockup"><span class="brand-name">JUGON</span><span class="brand-jp" lang="ja">呪言</span></span></div><p class="eyebrow">${kind === "reset" ? "ACCOUNT RECOVERY" : "SECURE ACCESS"}</p><h1>${title}</h1><p class="auth-description">${description}</p><div class="backend-alert"><span class="backend-dot" aria-hidden="true"></span><p><strong>Secure JUGON account access.</strong><br />Password-reset email requires SMTP configuration.</p></div>
    <form id="auth-form" data-auth-kind="${kind}" data-reset-token="${resetToken ? "true" : "false"}">${fields}<p id="auth-error" class="form-message error-text" role="alert" hidden></p><button class="button button-primary auth-submit" type="submit">${login ? "Sign in" : signup ? "Create account" : resetToken ? "Update password" : "Send reset instructions"} <span aria-hidden="true">→</span></button></form>
    <p class="auth-switch">${login ? 'New to JUGON? <a href="#/signup">Create an account</a>' : signup ? 'Already using JUGON? <a href="#/login">Sign in</a>' : 'Remembered your password? <a href="#/login">Sign in</a>'}</p><a class="auth-back" href="#/home">← Back to JUGON</a></section><aside class="auth-side"><p class="eyebrow">JUGON <span lang="ja">呪言</span> / ACCESS</p><h2>One place for your music and voice projects.</h2><p>Find tracks for your mood and create speech responsibly with an authorized voice.</p><div class="auth-side-foot">FIND YOUR SOUND <span>·</span> CONSENT FIRST</div></aside></div>`;
}

const legalPages = {
  terms: {
    kicker: "LEGAL / TERMS",
    title: "Terms and conditions",
    intro: "Editable placeholder — have qualified counsel review and replace this content before launch.",
    sections: [
      ["1. Service description", "Describe the product, supported features, service availability, and any usage limits that apply to your deployment."],
      ["2. Acceptable use and voice permissions", "Set clear rules requiring users to own or have explicit permission to use a voice sample. Prohibit impersonation, deception, harassment, unlawful content, and infringement of another person’s rights."],
      ["3. User content and processing", "Explain how uploaded samples, scripts, and generated outputs are handled, stored, retained, and deleted by your configured services."],
      ["4. Accounts, billing, and termination", "Document account requirements, payment terms, cancellation, suspension, and termination processes for the services you actually provide."],
      ["5. Disclaimers and liability", "Insert terms reviewed for your business, jurisdiction, and service. Do not publish this placeholder as a binding agreement."],
      ["6. Contact", "Add your legal entity name, address, and support contact before launch."],
    ],
  },
  privacy: {
    kicker: "LEGAL / PRIVACY",
    title: "Privacy policy",
    intro: "Editable placeholder — document your actual data flows and obtain legal review before launch.",
    sections: [
      ["1. Information collected", "Describe the account, device, audio sample, text, usage, and diagnostic information collected by this JUGON deployment."],
      ["2. How information is used", "Specify the purposes and legal bases for processing, including voice conversion, account administration, security, and support."],
      ["3. Voice samples and generated audio", "Explain whether voice recordings or derived data are retained, where they are processed, who can access them, and how users can request deletion."],
      ["4. Service providers and transfers", "List the processors, hosting providers, identity services, and international transfers used by your deployed system."],
      ["5. Retention and user rights", "Set retention periods and explain the rights and contact channels available to users in relevant jurisdictions."],
      ["6. Contact and updates", "Add your privacy contact and policy effective date. JUGON sends account data, authorized audio samples, and generation text to the configured services."],
    ],
  },
  cookies: {
    kicker: "LEGAL / COOKIES",
    title: "Cookie policy",
    intro: "Editable placeholder — update this page to match cookies and similar technologies used in production.",
    sections: [
      ["1. Essential storage", "JUGON stores the selected color theme and cookie preference in local browser storage when available. Authentication also uses a refresh cookie as configured by the service."],
      ["2. Analytics and advertising", "No analytics or advertising integrations are configured in the frontend. Describe any tools added to your deployment."],
      ["3. Managing preferences", "Use Cookie settings in the footer to revisit the local preference. Browser settings can also clear locally stored data."],
      ["4. Contact and changes", "Add the responsible organization, contact information, and an effective date before publishing."],
    ],
  },
};

function renderLegalPage(route) {
  const page = legalPages[route];
  return `${pageHeader(page.kicker, page.title, page.intro)}<article class="panel legal-panel"><div class="legal-callout"><span class="notice-mark" aria-hidden="true">!</span><p><strong>Content needs review before launch.</strong> The material below is a drafting placeholder, not legal advice or a statement of current data practices.</p></div>${page.sections.map(([title, copy]) => `<section><h2>${title}</h2><p>${copy}</p></section>`).join("")}<p class="legal-last-updated">LAST UPDATED: [ADD DATE BEFORE PUBLICATION]</p></article>`;
}

function renderRoute(route) {
  const renderers = {
    playlists: renderPlaylistWorkspace,
    home: renderHome,
    studio: renderStudio,
    dashboard: renderDashboard,
    generations: renderGenerations,
    voices: renderVoices,
    settings: renderSettings,
    pricing: renderPricing,
    help: renderHelp,
    login: () => authShell("login"),
    signup: () => authShell("signup"),
    reset: () => authShell("reset"),
    terms: () => renderLegalPage("terms"),
    privacy: () => renderLegalPage("privacy"),
    cookies: () => renderLegalPage("cookies"),
  };
  return (renderers[route] || renderHome)();
}

function updateNavigation(route) {
  document.querySelectorAll(".nav-link[data-route]").forEach((link) => {
    const active = link.dataset.route === route;
    link.classList.toggle("is-active", active);
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  const nav = document.querySelector("#primary-nav");
  const toggle = document.querySelector("#nav-toggle");
  nav.classList.remove("is-open");
  toggle.setAttribute("aria-expanded", "false");
  toggle.setAttribute("aria-label", "Open navigation");
}

function render() {
  state.route = routeFromHash();
  const accountRoutes = new Set(["dashboard", "generations", "voices", "settings"]);
  app.innerHTML = accountRoutes.has(state.route) && !state.user
    ? `${pageHeader("PRIVATE WORKSPACE", pageTitles[state.route], "Sign in to access your private workspace.")}${requireAccountPage(pageTitles[state.route])}`
    : renderRoute(state.route);
  const title = pageTitles[state.route] || pageTitles.home;
  document.title = `${title} — JUGON 呪言`;
  document.querySelector('meta[name="description"]').content =
    pageDescriptions[state.route] || `${title} — JUGON, for music discovery and responsible voice creation.`;
  updateNavigation(state.route);
  updateAccountControls();
  setTheme(state.theme, false);
  if (state.route === "studio") restoreStudioState();
  void updateBackendStatus();
  if (state.route === "studio" && state.generating) {
    document.querySelector("#result-empty").hidden = true;
    document.querySelector("#processing-state").hidden = false;
    document.querySelector("#result-state").textContent = "PROCESSING";
  }
  if (state.user && accountRoutes.has(state.route)) void loadAccountRoute(state.route);
  if (state.route === "playlists") void loadPlaylistData();
}

function handleRouteChange() {
  const nextRoute = routeFromHash();
  if (state.recording && nextRoute !== "studio") stopRecording();
  render();
}

function restoreStudioState() {
  if (state.sample) showSamplePreview();
  const textInput = document.querySelector("#text-input");
  textInput.disabled = !state.sampleConfirmed;
  textInput.value = state.script || "";
  document.querySelector("#character-count").textContent = String(textInput.value.length);
  document.querySelector("#text-hint").textContent = state.sampleConfirmed
    ? "Voice sample confirmed for this session."
    : "Confirm a voice sample to begin.";
  updateGenerateButton();
  if (state.result) showResult(state.result);
}

function showSamplePreview() {
  if (!state.sample || state.route !== "studio") return;
  const preview = document.querySelector("#sample-preview");
  if (!preview) return;
  preview.hidden = false;
  document.querySelector("#sample-name").textContent = state.sample.name;
  document.querySelector("#recording-player").src = state.sample.url;
  document.querySelector("#recording-player").addEventListener("loadedmetadata", (event) => {
    if (!Number.isFinite(event.currentTarget.duration)) return;
    state.sample.duration = event.currentTarget.duration;
    const time = formatTime(state.sample.duration);
    document.querySelector("#signal-time").textContent = time;
    document.querySelector("#record-timer").textContent = time;
  }, { once: true });
  const confirmed = state.sampleConfirmed;
  const chip = document.querySelector("#sample-state");
  chip.textContent = confirmed ? "CONFIRMED" : "UNCONFIRMED";
  chip.classList.toggle("state-chip-success", confirmed);
  document.querySelector("#confirm-sample").hidden = confirmed;
  document.querySelector("#voice-consent-control").hidden = confirmed;
  document.querySelector("#voice-consent-check").checked = confirmed;
  document.querySelector("#record-status").textContent = confirmed ? "Voice sample confirmed" : "Sample ready to review";
  document.querySelector("#record-indicator").classList.toggle("is-recorded", confirmed);
  document.querySelector("#record-hint").textContent = confirmed
    ? "Sample confirmed. You can continue to your script."
    : "Listen to the sample, then confirm to continue.";
  document.querySelector("#signal-mode").textContent = "SAMPLE LOADED";
  if (state.sample.duration) {
    document.querySelector("#signal-time").textContent = formatTime(Math.floor(state.sample.duration));
    document.querySelector("#record-timer").textContent = formatTime(Math.floor(state.sample.duration));
  }
}

function updateGenerateButton() {
  const button = document.querySelector("#generate-button");
  if (!button) return;
  button.disabled = state.generating || !state.sampleConfirmed ||
    !document.querySelector("#text-input").value.trim();
}

function showResult(result) {
  if (state.route !== "studio") return;
  document.querySelector("#result-empty").hidden = true;
  document.querySelector("#processing-state").hidden = true;
  document.querySelector("#result-content").hidden = false;
  document.querySelector("#result-description").textContent = "Your generated JUGON speech is ready to review and download.";
  document.querySelector("#result-state").textContent = "READY";
  document.querySelector("#result-state").classList.add("state-chip-success");
  const player = document.querySelector("#result-player");
  player.src = result.url;
  player.addEventListener("loadedmetadata", (event) => {
    if (!Number.isFinite(event.currentTarget.duration)) return;
    result.duration = formatTime(event.currentTarget.duration);
    document.querySelector("#result-duration").textContent = result.duration;
  }, { once: true });
  document.querySelector("#result-filename").textContent = result.filename;
  document.querySelector("#result-file-meta").textContent = `${result.format.toUpperCase()} audio output`;
  document.querySelector("#result-duration").textContent = result.duration || "Loading duration";
  document.querySelector("#result-ready-message").textContent = "Generation complete.";
  const download = document.querySelector("#download-link");
  download.href = result.url;
  download.download = result.filename;
}

function formatTime(seconds) {
  const minutes = Math.floor(seconds / 60).toString().padStart(2, "0");
  const remainder = Math.floor(seconds % 60).toString().padStart(2, "0");
  return `${minutes}:${remainder}`;
}

function extensionForAudio(mimeType) {
  if (mimeType.includes("mpeg")) return "mp3";
  if (mimeType.includes("ogg")) return "ogg";
  if (mimeType.includes("wav")) return "wav";
  if (mimeType.includes("mp4")) return "m4a";
  return "webm";
}

function releaseStream() {
  if (state.stream) {
    state.stream.getTracks().forEach((track) => track.stop());
    state.stream = null;
  }
}

function setRecordingStatus(message, mode) {
  const status = document.querySelector("#record-status");
  if (!status) return;
  status.textContent = message;
  const indicator = document.querySelector("#record-indicator");
  indicator.classList.toggle("is-recording", mode === "recording");
  indicator.classList.toggle("is-recorded", mode === "recorded");
  const signalMode = document.querySelector("#signal-mode");
  if (signalMode) signalMode.textContent = mode === "recording" ? "CAPTURING" : mode === "recorded" ? "SAMPLE LOADED" : "STANDBY";
}

async function startRecording() {
  const error = document.querySelector("#record-error");
  error.hidden = true;
  if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
    error.textContent = "Audio recording is not supported in this browser. Try a current version of Chrome, Edge, or Firefox.";
    error.hidden = false;
    return;
  }
  try {
    state.stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    state.chunks = [];
    state.recorder = new MediaRecorder(state.stream);
    state.recorder.addEventListener("dataavailable", (event) => {
      if (event.data.size) state.chunks.push(event.data);
    });
    state.recorder.addEventListener("stop", finishRecording, { once: true });
    state.recorder.start();
    state.recording = true;
    state.elapsed = 0;
    state.sampleConfirmed = false;
    if (state.sample?.url) URL.revokeObjectURL(state.sample.url);
    if (state.result?.url) URL.revokeObjectURL(state.result.url);
    state.sample = null;
    state.result = null;
    document.querySelector("#sample-preview").hidden = true;
    const button = document.querySelector("#record-button");
    button.classList.add("is-recording");
    document.querySelector("#record-button-label").textContent = "Stop recording";
    document.querySelector("#record-timer").textContent = "00:00";
    document.querySelector("#signal-time").textContent = "00:00";
    document.querySelector("#text-input").disabled = true;
    document.querySelector("#text-hint").textContent = "Recording your voice sample…";
    setRecordingStatus("Recording in progress", "recording");
    document.querySelector("#result-empty").hidden = false;
    document.querySelector("#result-content").hidden = true;
    document.querySelector("#result-state").textContent = "WAITING FOR INPUT";
    document.querySelector("#result-state").classList.remove("state-chip-error", "state-chip-success");
    document.querySelector("#result-description").textContent = "Your generated JUGON speech and file details will appear here.";
    state.timer = window.setInterval(() => {
      state.elapsed += 1;
      const time = formatTime(state.elapsed);
      const timer = document.querySelector("#record-timer");
      if (timer) timer.textContent = time;
      const signalTime = document.querySelector("#signal-time");
      if (signalTime) signalTime.textContent = time;
    }, 1000);
  } catch (errorValue) {
    releaseStream();
    error.textContent = errorValue.name === "NotAllowedError" || errorValue.name === "PermissionDeniedError"
      ? "Microphone access was denied. Allow microphone access in browser settings and try again."
      : "We couldn’t access your microphone. Check that it is connected and try again.";
    error.hidden = false;
  }
}

function stopRecording() {
  if (!state.recorder || state.recorder.state === "inactive") return;
  state.recording = false;
  window.clearInterval(state.timer);
  const button = document.querySelector("#record-button");
  if (button) button.disabled = true;
  const label = document.querySelector("#record-button-label");
  if (label) label.textContent = "Saving sample…";
  setRecordingStatus("Saving your recording", "ready");
  state.recorder.stop();
  releaseStream();
}

function finishRecording() {
  const blob = new Blob(state.chunks, { type: state.recorder.mimeType || "audio/webm" });
  state.chunks = [];
  if (!blob.size) {
    const error = document.querySelector("#record-error");
    if (error) {
      error.textContent = "No audio was captured. Please check your microphone and try again.";
      error.hidden = false;
    }
    return;
  }
  setSample(blob, `voice-sample.${extensionForAudio(blob.type)}`, "Microphone recording");
  if (state.route === "studio") {
    const button = document.querySelector("#record-button");
    button.disabled = false;
    button.classList.remove("is-recording");
    document.querySelector("#record-button-label").textContent = "Record again";
    document.querySelector("#text-hint").textContent = "Listen and confirm your voice sample.";
    setRecordingStatus("Recording ready to review", "recorded");
    showSamplePreview();
  }
}

async function confirmAndSaveSample() {
  const consent = document.querySelector("#voice-consent-check");
  if (!consent.checked) {
    notify("Confirm that you own or have permission to reproduce this voice.", "error");
    consent.focus();
    return;
  }
  if (!state.user) {
    notify("Sign in to save a voice sample and create generations.", "error");
    window.location.hash = "#/login";
    return;
  }
  if (!state.sample || state.pendingUpload) return;
  if (state.sample.id) {
    state.sampleConfirmed = true;
    showSamplePreview();
    document.querySelector("#text-input").disabled = false;
    document.querySelector("#text-hint").textContent = "Voice sample confirmed for this session.";
    updateGenerateButton();
    return;
  }

  state.pendingUpload = true;
  const button = document.querySelector("#confirm-sample");
  button.disabled = true;
  button.textContent = "Saving sample…";
  try {
    const formData = new FormData();
    formData.append("file", state.sample.blob, state.sample.name);
    formData.append("name", state.sample.name.replace(/\.[^.]+$/, ""));
    formData.append("consent_confirmed", "true");
    const savedVoice = await apiRequest("/voices", { method: "POST", body: formData });
    state.sample.id = savedVoice.id;
    state.sample.name = savedVoice.name;
    state.sampleConfirmed = true;
    showSamplePreview();
    document.querySelector("#text-input").disabled = false;
    document.querySelector("#text-hint").textContent = "Voice sample saved and confirmed to your account.";
    updateGenerateButton();
    notify("Voice sample saved.", "success");
  } catch (error) {
    notify(error.message, "error");
  } finally {
    state.pendingUpload = false;
    if (button.isConnected) {
      button.disabled = false;
      button.textContent = "Confirm and save sample";
    }
  }
}

async function replaceCurrentSample() {
  if (state.sample?.id && state.accessToken) {
    try {
      await apiRequest(`/voices/${encodeURIComponent(state.sample.id)}`, { method: "DELETE" });
    } catch (error) {
      notify(`Could not remove the saved voice sample: ${error.message}`, "error");
      return;
    }
  }
  clearSample();
  notify("Voice sample removed.", "success");
}

async function pollGeneration(generationId) {
  const started = Date.now();
  while (Date.now() - started < 30 * 60 * 1000) {
    const generation = await apiRequest(`/generations/${encodeURIComponent(generationId)}`);
    if (generation.status === "completed") {
      const audio = await apiBlob(`/generations/${encodeURIComponent(generationId)}/audio`);
      if (!audio.type.startsWith("audio/") || !audio.size) {
        throw new APIError("The generation service returned an empty or invalid audio file.", 502, "INVALID_GENERATION_AUDIO");
      }
      if (state.result?.url) URL.revokeObjectURL(state.result.url);
      state.result = {
        id: generation.id,
        url: URL.createObjectURL(audio),
        filename: `voice-conversion-${generation.id}.${extensionForAudio(audio.type)}`,
        format: extensionForAudio(audio.type),
        duration: generation.output_duration_seconds ? formatTime(generation.output_duration_seconds) : "",
      };
      if (state.route === "studio") showResult(state.result);
      notify("Speech generation complete.", "success");
      return;
    }
    if (generation.status === "failed") {
      throw new APIError(
        generation.error_message || "Speech generation failed.",
        409,
        generation.error_code || "GENERATION_FAILED",
      );
    }
    if (state.route === "studio") {
      const message = document.querySelector("#processing-message");
      if (message) {
        message.textContent = generation.status === "processing"
          ? "The model is processing your authorized voice sample…"
          : "Waiting for an available audio worker…";
      }
    }
    await new Promise((resolve) => window.setTimeout(resolve, 1800));
  }
  throw new APIError("Generation is taking longer than expected. Check its status in My generations.", 408, "GENERATION_POLL_TIMEOUT");
}

function setSample(blob, name, source) {
  if (state.sample?.url) URL.revokeObjectURL(state.sample.url);
  if (state.result?.url) URL.revokeObjectURL(state.result.url);
  state.sample = { blob, url: URL.createObjectURL(blob), name, source, duration: 0 };
  state.sampleConfirmed = false;
  state.result = null;
  if (state.route === "studio") {
    showSamplePreview();
    document.querySelector("#text-input").disabled = true;
    document.querySelector("#text-input").value = "";
    state.script = "";
    document.querySelector("#character-count").textContent = "0";
    document.querySelector("#text-hint").textContent = "Listen and confirm your voice sample.";
    updateGenerateButton();
    document.querySelector("#result-empty").hidden = false;
    document.querySelector("#result-content").hidden = true;
    document.querySelector("#result-empty").innerHTML = '<span class="output-icon" aria-hidden="true"></span><div><strong>No output generated</strong><p>Confirm a voice sample and add a script to create your audio.</p></div>';
    document.querySelector("#result-state").textContent = "WAITING FOR INPUT";
    document.querySelector("#result-state").classList.remove("state-chip-error", "state-chip-success");
  }
}

function clearSample() {
  if (state.sample?.url) URL.revokeObjectURL(state.sample.url);
  if (state.result?.url) URL.revokeObjectURL(state.result.url);
  state.sample = null;
  state.sampleConfirmed = false;
  state.script = "";
  state.result = null;
  render();
}

function showGenerateError(message) {
  if (state.route !== "studio") {
    notify(message, "error");
    return;
  }
  const error = document.querySelector("#generate-error");
  error.textContent = message;
  error.hidden = false;
  document.querySelector("#result-description").textContent = "Generation could not be completed.";
  document.querySelector("#result-state").textContent = "ERROR";
  document.querySelector("#result-state").classList.add("state-chip-error");
  document.querySelector("#processing-state").hidden = true;
  document.querySelector("#result-content").hidden = true;
  document.querySelector("#result-empty").hidden = false;
  document.querySelector("#result-empty").innerHTML = `<span class="output-icon output-icon-error" aria-hidden="true"></span><div><strong>Generation failed</strong><p>${escapeHtml(message)}</p></div>`;
}

async function generateSpeech() {
  const script = document.querySelector("#text-input").value.trim();
  if (!state.sampleConfirmed || !script || state.generating) return;
  if (!state.user || !state.sample?.id) {
    notify("Sign in and save an authorized voice sample before generating speech.", "error");
    window.location.hash = "#/login";
    return;
  }
  if (state.result?.url) URL.revokeObjectURL(state.result.url);
  state.result = null;
  state.script = script;
  state.generating = true;
  const button = document.querySelector("#generate-button");
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  document.querySelector("#generate-spinner").hidden = false;
  document.querySelector("#generate-button-label").textContent = "Processing…";
  document.querySelector("#generate-error").hidden = true;
  document.querySelector("#result-empty").hidden = true;
  document.querySelector("#result-content").hidden = true;
  document.querySelector("#processing-state").hidden = false;
  document.querySelector("#result-state").textContent = "PROCESSING";
  document.querySelector("#result-state").classList.remove("state-chip-error", "state-chip-success");
  document.querySelector("#result-description").textContent = "JUGON is processing your authorized voice sample and script.";
  try {
    const queued = await apiRequest("/generations", {
      method: "POST",
      body: JSON.stringify({
        voice_sample_id: state.sample.id,
        text: script,
        language: document.querySelector("#language-select").value,
      }),
    });
    state.currentGenerationId = queued.id;
    await pollGeneration(queued.id);
  } catch (error) {
    showGenerateError(error.message);
  } finally {
    state.generating = false;
    const processingState = document.querySelector("#processing-state");
    if (processingState) processingState.hidden = true;
    const currentButton = document.querySelector("#generate-button");
    if (currentButton) {
      currentButton.setAttribute("aria-busy", "false");
      document.querySelector("#generate-spinner").hidden = true;
      document.querySelector("#generate-button-label").textContent = "Generate speech";
      updateGenerateButton();
    }
  }
}

async function handleAuthSubmit(form) {
  const kind = form.dataset.authKind;
  const error = form.querySelector("#auth-error");
  error.hidden = true;
  if (!form.reportValidity()) return;
  const formData = new FormData(form);
  if (kind === "signup" || (kind === "reset" && form.dataset.resetToken === "true")) {
    if (formData.get("password") !== formData.get("confirm")) {
      error.textContent = "The passwords do not match.";
      error.hidden = false;
      form.querySelector("#auth-confirm").focus();
      return;
    }
    if (kind === "signup" && !formData.get("voice-consent")) {
      error.textContent = "Confirm that you have permission to use any voice samples.";
      error.hidden = false;
      return;
    }
  }
  const submitButton = form.querySelector('button[type="submit"]');
  const originalLabel = submitButton.textContent;
  submitButton.disabled = true;
  submitButton.textContent = "Please wait…";
  try {
    if (kind === "login" || kind === "signup") {
      const request = {
        email: formData.get("email"),
        password: formData.get("password"),
      };
      const session = kind === "login"
        ? await apiRequest("/auth/login", { method: "POST", body: JSON.stringify(request) })
        : await apiRequest("/auth/register", {
          method: "POST",
          body: JSON.stringify({
            ...request,
            terms_accepted: formData.get("terms-accepted") === "on",
          }),
        });
      state.accessToken = session.access_token;
      state.user = session.user;
      updateAccountControls();
      notify(kind === "login" ? "Signed in." : "Your account has been created.", "success");
      window.location.hash = "#/dashboard";
      return;
    }

    if (kind === "reset" && form.dataset.resetToken === "true") {
      await apiRequest("/auth/password-reset/confirm", {
        method: "POST",
        body: JSON.stringify({
          token: formData.get("token"),
          password: formData.get("password"),
        }),
      });
      notify("Password updated. Sign in with your new password.", "success");
      window.location.hash = "#/login";
      return;
    }

    await apiRequest("/auth/password-reset/request", {
      method: "POST",
      body: JSON.stringify({ email: formData.get("email") }),
    });
    error.textContent = "If an account exists for this address, reset instructions have been sent.";
    error.classList.remove("error-text");
    error.classList.add("success-text");
    error.hidden = false;
  } catch (requestError) {
    error.textContent = requestError.message;
    error.classList.add("error-text");
    error.classList.remove("success-text");
    error.hidden = false;
  } finally {
    if (submitButton.isConnected) {
      submitButton.disabled = false;
      submitButton.textContent = originalLabel;
    }
  }
}

function togglePassword(inputId, button) {
  const input = document.getElementById(inputId);
  if (!input) return;
  const showing = input.type === "password";
  input.type = showing ? "text" : "password";
  button.textContent = showing ? "Hide" : "Show";
  button.setAttribute("aria-label", `${showing ? "Hide" : "Show"} ${inputId === "auth-password" ? "password" : "confirmation password"}`);
  button.setAttribute("aria-pressed", String(showing));
}

function openCookiePreferences() {
  document.querySelector("#cookie-banner").hidden = false;
  document.querySelector("#cookie-banner button").focus();
}

function handleClick(event) {
  const target = event.target.closest("button, a");
  if (!target) return;
  if (target.dataset.action === "select-playlist") {
    state.selectedPlaylistId = target.dataset.id;
    renderPlaylistCollections();
    return;
  }
  if (target.dataset.action === "edit-playlist") {
    const playlist = state.playlists?.find((item) => item.id === target.dataset.id);
    if (!playlist) return;
    const form = document.querySelector("#playlist-form");
    form.elements.namedItem("recordId").value = playlist.id;
    form.elements.namedItem("playlistName").value = playlist.playlistName;
    form.elements.namedItem("mood").value = playlist.mood;
    form.elements.namedItem("artist").value = playlist.artist;
    document.querySelector("#playlist-form-title").textContent = "Edit playlist";
    document.querySelector("#playlist-submit").textContent = "Save changes";
    form.querySelector('[data-action="reset-playlist-form"]').hidden = false;
    form.scrollIntoView({ behavior: "smooth", block: "start" });
    return;
  }
  if (target.dataset.action === "delete-playlist") {
    if (!window.confirm("Delete this playlist and its songs?")) return;
    void playlistApiRequest(`/Playlists/${encodeURIComponent(target.dataset.id)}`, { method: "DELETE" })
      .then(() => {
        resetPlaylistForm();
        resetSongForm();
        return loadPlaylistData();
      })
      .then(() => notify("Playlist deleted.", "success"))
      .catch((error) => notify(error.message, "error"));
    return;
  }
  if (target.dataset.action === "edit-song") {
    const song = state.songs?.find((item) => item.id === target.dataset.id);
    if (!song) return;
    state.selectedPlaylistId = song.playlistId;
    renderPlaylistCollections();
    const form = document.querySelector("#song-form");
    form.elements.namedItem("recordId").value = song.id;
    form.elements.namedItem("playlistId").value = song.playlistId;
    form.elements.namedItem("title").value = song.title;
    form.elements.namedItem("artist").value = song.artist;
    document.querySelector("#song-form-title").textContent = "Edit song";
    document.querySelector("#song-submit").textContent = "Save changes";
    form.querySelector('[data-action="reset-song-form"]').hidden = false;
    form.scrollIntoView({ behavior: "smooth", block: "start" });
    return;
  }
  if (target.dataset.action === "delete-song") {
    if (!window.confirm("Delete this song?")) return;
    void playlistApiRequest(`/Songs/${encodeURIComponent(target.dataset.id)}`, { method: "DELETE" })
      .then(() => {
        resetSongForm();
        return loadPlaylistData();
      })
      .then(() => notify("Song deleted.", "success"))
      .catch((error) => notify(error.message, "error"));
    return;
  }
  if (target.dataset.action === "reset-playlist-form") {
    resetPlaylistForm();
    return;
  }
  if (target.dataset.action === "reset-song-form") {
    resetSongForm();
    return;
  }
  if (target.matches("#theme-toggle, #settings-theme-toggle")) {
    void saveThemePreference();
    return;
  }
  if (target.id === "nav-toggle") {
    const nav = document.querySelector("#primary-nav");
    const open = nav.classList.toggle("is-open");
    target.setAttribute("aria-expanded", String(open));
    target.setAttribute("aria-label", open ? "Close navigation" : "Open navigation");
    return;
  }
  if (target.id === "record-button") {
    if (state.recording) stopRecording();
    else startRecording();
    return;
  }
  if (target.id === "confirm-sample") {
    void confirmAndSaveSample();
    return;
  }
  if (target.id === "record-again-button") {
    void replaceCurrentSample();
    return;
  }
  if (target.id === "generate-button") {
    generateSpeech();
    return;
  }
  if (target.id === "cookie-settings" || target.dataset.action === "open-cookies") {
    openCookiePreferences();
    return;
  }
  if (target.dataset.cookieChoice) {
    writeStorage(COOKIE_CHOICE_STORAGE_KEY, target.dataset.cookieChoice);
    document.querySelector("#cookie-banner").hidden = true;
    notify(target.dataset.cookieChoice === "all" ? "Preferences saved." : "Essential preferences saved.", "success");
    return;
  }
  if (target.dataset.action === "toggle-password") {
    togglePassword("auth-password", target);
    return;
  }
  if (target.dataset.action === "toggle-confirm") {
    togglePassword("auth-confirm", target);
    return;
  }
  if (target.dataset.action === "billing-required") {
    notify("Connect a billing provider before enabling subscriptions or payments.", "error");
    return;
  }
  if (target.dataset.action === "account-required") {
    notify("Sign in to manage your account.", "error");
    window.location.hash = "#/login";
    return;
  }
  if (target.dataset.action === "delete-account") {
    void handleAccountAction("delete-account", target).catch((error) => notify(error.message, "error"));
    return;
  }
  if (["load-generation-audio", "download-generation", "load-voice-audio", "delete-generation", "delete-voice", "rename-voice"].includes(target.dataset.action)) {
    void handleAccountAction(target.dataset.action, target).catch((error) => notify(error.message, "error"));
  }
}

function handleInput(event) {
  if (event.target.id === "text-input") {
    state.script = event.target.value;
    document.querySelector("#character-count").textContent = String(event.target.value.length);
    updateGenerateButton();
  }
}

function handleChange(event) {
  if (event.target.id === "audio-upload") {
    const [file] = event.target.files;
    if (!file) return;
    if (!file.type.startsWith("audio/")) {
      notify("Choose a supported audio file.", "error");
      event.target.value = "";
      return;
    }
    if (file.size > 50 * 1024 * 1024) {
      notify("The sample is larger than 50 MB. Choose a smaller audio file.", "error");
      event.target.value = "";
      return;
    }
    setSample(file, file.name, "Uploaded audio");
    document.querySelector("#record-status").textContent = "Upload ready to review";
    document.querySelector("#record-indicator").classList.add("is-recorded");
  }
}

document.addEventListener("click", handleClick);
document.addEventListener("input", handleInput);
document.addEventListener("change", handleChange);
document.addEventListener("submit", (event) => {
  if (event.target.id === "auth-form") {
    event.preventDefault();
    void handleAuthSubmit(event.target);
  } else if (event.target.id === "playlist-form") {
    event.preventDefault();
    void submitPlaylist(event.target);
  } else if (event.target.id === "song-form") {
    event.preventDefault();
    void submitSong(event.target);
  } else if (event.target.id === "profile-form") {
    event.preventDefault();
    void submitProfile(event.target);
  } else if (event.target.id === "password-form") {
    event.preventDefault();
    void submitPasswordChange(event.target);
  }
});
window.addEventListener("hashchange", handleRouteChange);
window.addEventListener("beforeunload", () => {
  window.clearInterval(state.timer);
  releaseStream();
  if (state.sample?.url) URL.revokeObjectURL(state.sample.url);
  if (state.result?.url) URL.revokeObjectURL(state.result.url);
});

setTheme(readLegacyPreference(THEME_STORAGE_KEY, "voiceforge-theme") || "dark", false);
render();
void restoreSession();
if (!readLegacyPreference(COOKIE_CHOICE_STORAGE_KEY, "voiceforge-cookie-choice")) {
  window.setTimeout(() => {
    document.querySelector("#cookie-banner").hidden = false;
  }, 900);
}
