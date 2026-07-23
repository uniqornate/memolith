import { invoke } from "@tauri-apps/api/core";
import { mountSearchBar } from "./search/SearchBar";
import { mountResultFilters, renderResults } from "./search/ResultsList";
import { ConversationPreview } from "./search/ConversationPreview";
import { mountStatsView } from "./stats/StatsView";
import { ConversationViewer } from "./viewer/ConversationViewer";
import { SyncController } from "./sync/SyncController";
import { MaintenanceController } from "./maintenance/MaintenanceController";
import { mountInterfaceScale } from "./window/InterfaceScale";
import { mountWindowChrome } from "./window/WindowChrome";

let viewer: ConversationViewer | null = null;

interface SidecarStatus {
  running: boolean;
  warm: boolean;
  drawer_count: number | null;
  mempalace_version: string | null;
  required_mempalace_version: string | null;
  compatible: boolean;
  error: string | null;
}

interface WingTree {
  total: number;
  wings: Record<string, Record<string, number>>;
}

let statusEl: HTMLElement | null;
let statusCopyEl: HTMLElement | null;
let statusLightEl: HTMLElement | null;
let wingTreeLoaded = false;
let wingTreeData: WingTree | null = null;

async function loadWingTree() {
  if (wingTreeLoaded) return;
  try {
    const tree = await invoke<WingTree>("get_wing_tree");
    wingTreeLoaded = true;
    wingTreeData = tree;
    populateWingFilter();
  } catch {
    // Filters remain usable at their default scope while the index warms.
  }
}

function populateWingFilter() {
  const wingSelect = document.querySelector<HTMLSelectElement>("#filter-wing");
  if (!wingSelect || !wingTreeData) return;
  const wings = Object.keys(wingTreeData.wings).sort();
  for (const wing of wings) {
    const opt = document.createElement("option");
    opt.value = wing;
    opt.textContent = wing;
    wingSelect.appendChild(opt);
  }
}

function populateRoomFilter(wing: string) {
  const roomSelect = document.querySelector<HTMLSelectElement>("#filter-room");
  if (!roomSelect) return;
  roomSelect.innerHTML = '<option value="">Every room</option>';
  if (!wing || !wingTreeData) return;
  const rooms = Object.keys(wingTreeData.wings[wing] ?? {}).sort();
  for (const room of rooms) {
    const opt = document.createElement("option");
    opt.value = room;
    opt.textContent = room;
    roomSelect.appendChild(opt);
  }
}

let hasBeenWarm = false;

function setStatus(message: string, tone: "ready" | "warming" | "error") {
  if (statusCopyEl) statusCopyEl.textContent = message;
  if (statusLightEl) statusLightEl.className = `status-light ${tone}`;
}

async function pollStatus() {
  try {
    const status = await invoke<SidecarStatus>("get_sidecar_status");
    if (!status.compatible) {
      setStatus(status.error ?? "Memory engine version is incompatible", "error");
      setTimeout(pollStatus, 2000);
    } else if (status.warm) {
      setStatus(`Ready · ${status.drawer_count ?? 0} memories`, "ready");
    } else if (status.running) {
      setStatus("Warming memory engine…", "warming");
    } else {
      setStatus(
        hasBeenWarm ? "Reconnecting memory engine…" : `Memory engine offline · ${status.error ?? "unknown error"}`,
        "error",
      );
    }
    if (status.warm) {
      if (!hasBeenWarm) window.dispatchEvent(new CustomEvent("memolith:sidecar-ready"));
      hasBeenWarm = true;
      loadWingTree();
      setTimeout(watchSidecar, 5000);
    } else {
      setTimeout(pollStatus, 500);
    }
  } catch (e) {
    setStatus(`Memory engine error · ${e}`, "error");
    setTimeout(pollStatus, 1000);
  }
}

// Once warm, keep watching at a relaxed interval; if the sidecar process
// died (e.g. crashed), ensure_sidecar_running respawns it automatically.
async function watchSidecar() {
  try {
    const status = await invoke<SidecarStatus>("ensure_sidecar_running");
    if (!status.compatible) {
      setStatus(status.error ?? "Memory engine version is incompatible", "error");
    } else {
      setStatus(
        status.warm ? `Ready · ${status.drawer_count ?? 0} memories` : "Reconnecting memory engine…",
        status.warm ? "ready" : "warming",
      );
    }
  } catch {
    setStatus("Reconnecting memory engine…", "warming");
  }
  setTimeout(watchSidecar, 5000);
}

window.addEventListener("DOMContentLoaded", () => {
  mountInterfaceScale();
  mountWindowChrome();
  statusEl = document.querySelector("#sidecar-status");
  statusCopyEl = statusEl?.querySelector(".status-copy") ?? null;
  statusLightEl = statusEl?.querySelector(".status-light") ?? null;
  pollStatus();

  const viewerOverlay = document.querySelector<HTMLElement>("#viewer-overlay");
  if (viewerOverlay) {
    viewer = new ConversationViewer(viewerOverlay);
  }
  new SyncController((sourcePath, summary) => viewer?.open(sourcePath, summary));
  const maintenanceController = new MaintenanceController();
  window.addEventListener("memolith:sidecar-ready", () => void maintenanceController.check());

  const searchInput = document.querySelector<HTMLInputElement>("#search-input");
  const resultsEl = document.querySelector<HTMLElement>("#search-results");
  const wingSelect = document.querySelector<HTMLSelectElement>("#filter-wing");
  const roomSelect = document.querySelector<HTMLSelectElement>("#filter-room");
  const ideSelect = document.querySelector<HTMLSelectElement>("#filter-ide");
  const providerSelect = document.querySelector<HTMLSelectElement>("#filter-provider");
  const previewEl = document.querySelector<HTMLElement>("#docked-conversation-preview");
  const previewFullscreen = document.querySelector<HTMLButtonElement>("#preview-fullscreen");
  const previewClear = document.querySelector<HTMLButtonElement>("#preview-clear");
  let searchBar: ReturnType<typeof mountSearchBar> | undefined;
  let conversationPreview: ConversationPreview | undefined;
  if (searchInput && resultsEl && previewEl) {
    conversationPreview = new ConversationPreview(resultsEl, previewEl, (selection) => {
      if (previewFullscreen) previewFullscreen.disabled = !selection;
      if (previewClear) previewClear.disabled = !selection;
    });
    if (ideSelect && providerSelect) {
      mountResultFilters(ideSelect, providerSelect, resultsEl);
    }
    searchBar = mountSearchBar(
      searchInput,
      (response, error, loading) => renderResults(resultsEl, response, error, loading),
      () => ({ wing: wingSelect?.value || undefined, room: roomSelect?.value || undefined }),
    );
    resultsEl.addEventListener("click", (e) => {
      const target = e.target as HTMLElement;
      if (target.closest(".cancel-search")) searchBar?.cancelCurrent();
      if (target.closest(".retry-search")) searchBar?.retryCurrent();
      const resultCard = target.closest<HTMLElement>(".result[data-source]");
      if (resultCard) {
        conversationPreview?.selectCard(resultCard, true);
      }
    });
    resultsEl.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      const resultCard = (event.target as HTMLElement).closest<HTMLElement>(".result[data-source]");
      if (!resultCard) return;
      event.preventDefault();
      conversationPreview?.selectCard(resultCard, true);
    });
  }

  previewFullscreen?.addEventListener("click", () => {
    const selection = conversationPreview?.getSelection();
    if (selection) void viewer?.open(selection.sourcePath, selection.matchText);
  });
  previewClear?.addEventListener("click", () => conversationPreview?.clear());

  wingSelect?.addEventListener("change", () => {
    populateRoomFilter(wingSelect.value);
    searchBar?.rerunCurrent();
  });
  roomSelect?.addEventListener("change", () => searchBar?.rerunCurrent());
  window.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
      e.preventDefault();
      if (viewer?.isOpen()) {
        viewer.focusSearch();
      } else {
        searchInput?.focus();
        searchInput?.select();
      }
    }
  });

  setupTabs();

  window.addEventListener("memolith:sync-complete", () => {
    wingTreeLoaded = false;
    wingTreeData = null;
    void pollStatus();
  });
});

let statsLoaded = false;

function setupTabs() {
  const exploreBtn = document.querySelector<HTMLButtonElement>("#tab-btn-explore");
  const statsBtn = document.querySelector<HTMLButtonElement>("#tab-btn-stats");
  const exploreSection = document.querySelector<HTMLElement>("#tab-explore");
  const statsSection = document.querySelector<HTMLElement>("#tab-stats");
  if (!exploreBtn || !statsBtn || !exploreSection || !statsSection) return;

  exploreBtn.addEventListener("click", () => {
    exploreBtn.classList.add("active");
    statsBtn.classList.remove("active");
    exploreBtn.setAttribute("aria-pressed", "true");
    statsBtn.setAttribute("aria-pressed", "false");
    exploreSection.hidden = false;
    statsSection.hidden = true;
  });

  statsBtn.addEventListener("click", () => {
    statsBtn.classList.add("active");
    exploreBtn.classList.remove("active");
    statsBtn.setAttribute("aria-pressed", "true");
    exploreBtn.setAttribute("aria-pressed", "false");
    exploreSection.hidden = true;
    statsSection.hidden = false;
    if (!statsLoaded) {
      statsLoaded = true;
      mountStatsView(statsSection);
    }
  });
}
