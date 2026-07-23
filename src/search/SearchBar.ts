import { invoke } from "@tauri-apps/api/core";
import type { SearchResponse } from "./ResultsList";

export interface SearchFilters {
  wing?: string;
  room?: string;
}

const DEBOUNCE_MS = 360;
const MIN_QUERY_LENGTH = 2;

export function mountSearchBar(
  inputEl: HTMLInputElement,
  onResults: (response: SearchResponse | null, error: string | null, loading?: boolean) => void,
  getFilters: () => SearchFilters = () => ({}),
) {
  let debounceTimer: number | undefined;
  let progressTimer: number | undefined;
  let requestSeq = 0;
  let lastResponse: SearchResponse | null = null;

  function stopProgress() {
    window.clearInterval(progressTimer);
    progressTimer = undefined;
  }

  function updateProgress(startedAt: number) {
    const elapsedSeconds = Math.max(1, Math.round((performance.now() - startedAt) / 1000));
    const copy = document.querySelector<HTMLElement>("[data-search-elapsed]");
    if (!copy) return;
    copy.textContent = elapsedSeconds < 8
      ? `Searching · ${elapsedSeconds}s`
      : `Still searching · ${elapsedSeconds}s`;
  }

  async function runSearch(query: string) {
    const normalizedQuery = query.trim();
    const mySeq = ++requestSeq;
    stopProgress();
    if (normalizedQuery.length < MIN_QUERY_LENGTH) {
      onResults(null, null, false);
      return;
    }
    onResults(null, null, true);
    const startedAt = performance.now();
    progressTimer = window.setInterval(() => updateProgress(startedAt), 500);
    try {
      const response = await invoke<SearchResponse>("search", {
        query: normalizedQuery,
        filters: getFilters(),
      });
      if (mySeq === requestSeq) {
        stopProgress();
        lastResponse = response;
        onResults(response, null, false);
      }
    } catch (e) {
      if (mySeq === requestSeq) {
        stopProgress();
        onResults(null, String(e), false);
      }
    }
  }

  function rerunCurrent() {
    window.clearTimeout(debounceTimer);
    requestSeq += 1;
    stopProgress();
    debounceTimer = window.setTimeout(() => runSearch(inputEl.value), DEBOUNCE_MS);
  }

  function cancelCurrent() {
    window.clearTimeout(debounceTimer);
    requestSeq += 1;
    stopProgress();
    onResults(lastResponse, null, false);
    inputEl.focus();
  }

  function retryCurrent() {
    window.clearTimeout(debounceTimer);
    void runSearch(inputEl.value);
  }

  inputEl.addEventListener("input", rerunCurrent);

  return { rerunCurrent, cancelCurrent, retryCurrent };
}
