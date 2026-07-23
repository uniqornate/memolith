import { ideLabel, providerLabel, renderSourceBadges } from "./SourceBadges";

export interface SearchResult {
  text: string;
  wing: string;
  room: string;
  source_file: string;
  source_path: string;
  created_at: string;
  authored_at?: string | null;
  similarity: number | null;
  distance: number | null;
  bm25_score?: number;
  matched_via: string | null;
  ide: string | null;
  provider: string | null;
  model: string | null;
}

let currentResponse: SearchResponse | null = null;
let currentContainer: HTMLElement | null = null;
let selectedIde = "";
let selectedProvider = "";

export function mountResultFilters(
  ideSelect: HTMLSelectElement,
  providerSelect: HTMLSelectElement,
  container: HTMLElement,
) {
  ideSelect.addEventListener("change", () => {
    selectedIde = ideSelect.value;
    renderCurrentFiltered(container);
  });
  providerSelect.addEventListener("change", () => {
    selectedProvider = providerSelect.value;
    renderCurrentFiltered(container);
  });
}

export interface SearchResponse {
  query: string;
  results: SearchResult[];
}

export function renderResults(
  container: HTMLElement,
  response: SearchResponse | null,
  error: string | null,
  loading = false,
) {
  const summary = document.querySelector<HTMLElement>("#results-summary");
  currentContainer = container;
  container.setAttribute("aria-busy", String(loading));

  if (loading) {
    setResultFiltersDisabled(true);
    if (summary) summary.textContent = "Searching your palace…";
    container.innerHTML = `
      <div class="loading-state" aria-label="Searching">
        <div class="search-progress">
          <div>
            <strong>Looking through your memories</strong>
            <span data-search-elapsed>Preparing semantic search…</span>
          </div>
          <button type="button" class="small-button cancel-search">Cancel</button>
        </div>
        <div class="result-skeleton"></div>
        <div class="result-skeleton"></div>
        <div class="result-skeleton"></div>
      </div>`;
    return;
  }

  if (error) {
    setResultFiltersDisabled(true);
    if (summary) summary.textContent = "Search unavailable";
    container.innerHTML = `
      <div class="error-state">
        <div class="empty-orbit" aria-hidden="true"><span></span></div>
        <h3>We couldn't search your memories</h3>
        <p>${escapeHtml(error)}</p>
        <button type="button" class="small-button retry-search">Try again</button>
      </div>`;
    return;
  }

  if (!response) {
    setResultFiltersDisabled(true);
    if (summary) summary.textContent = "Ready when you are";
    container.innerHTML = `
      <div class="empty-state">
        <div class="empty-orbit" aria-hidden="true"><span></span></div>
        <h3>Find a thread worth returning to</h3>
        <p>Search across every indexed session, then open the full conversation without losing your place.</p>
      </div>`;
    return;
  }

  currentResponse = response;
  populateResultFilters(response.results);
  renderCurrentFiltered(container);
}

function renderCurrentFiltered(container = currentContainer) {
  if (!container || !currentResponse) return;
  const response = currentResponse;
  const filteredResults = response.results.filter((result) =>
    (!selectedIde || result.ide === selectedIde)
    && (!selectedProvider || result.provider === selectedProvider),
  );
  const summary = document.querySelector<HTMLElement>("#results-summary");

  if (response.results.length === 0) {
    if (summary) summary.textContent = "No matches";
    container.innerHTML = `
      <div class="empty-state">
        <div class="empty-orbit" aria-hidden="true"><span></span></div>
        <h3>No memory matched “${escapeHtml(response.query)}”</h3>
        <p>Try a broader phrase, another room, or search for a decision, tool, or project name.</p>
      </div>`;
    return;
  }

  if (filteredResults.length === 0) {
    if (summary) summary.textContent = "No matches for these filters";
    container.innerHTML = `
      <div class="empty-state compact-empty">
        <div class="empty-orbit" aria-hidden="true"><span></span></div>
        <h3>No result has this source combination</h3>
        <p>Change the IDE or provider filter to see the other semantic matches.</p>
      </div>`;
    return;
  }

  if (summary) {
    const visible = filteredResults.length;
    summary.textContent = visible === response.results.length
      ? `${visible} ${visible === 1 ? "memory" : "memories"} found`
      : `${visible} of ${response.results.length} memories`;
  }

  const items = filteredResults
    .map((r) => {
      const exactMatch = r.matched_via === "bm25_sqlite" || r.matched_via === "bm25_backend";
      const pct = Math.max(0, Math.min(100, Math.round((r.similarity || 0) * 100)));
      const snippet = r.text.length > 520 ? `${r.text.slice(0, 520).trimEnd()}…` : r.text;
      const conversationDate = usableDate(r.authored_at) || usableDate(r.created_at);
      const date = formatDate(conversationDate);
      const sourceLabel = r.source_file || fileName(r.source_path) || "Unknown source";
      const canOpen = Boolean(r.source_path);
      const interactionAttributes = canOpen
        ? `role="button" tabindex="0" data-source="${escapeAttribute(r.source_path)}" data-text="${escapeAttribute(r.text)}" aria-label="Preview ${escapeAttribute(sourceLabel)}"`
        : 'aria-label="Indexed memory without an attached source"';
      return `
        <li
          class="result${canOpen ? "" : " result-static"}"
          ${interactionAttributes}
        >
          <div class="result-meta">
            <div class="result-path" title="${escapeAttribute(`${r.wing} / ${r.room}`)}">
              <span>${escapeHtml(r.wing || "Unsorted")}</span>
              <span class="path-separator">/</span>
              <span>${escapeHtml(r.room || "General")}</span>
            </div>
            <span class="score-badge" title="${exactMatch ? "Exact text match" : "Semantic similarity"}">
              <span class="score-dot" aria-hidden="true"></span>${exactMatch ? "Exact match" : `${pct}% match`}
            </span>
          </div>
          ${renderSourceBadges(r.ide, r.provider, r.model)}
          <div class="result-text">${highlightTerms(snippet, response.query)}</div>
          <div class="result-footer">
            <div class="source-line" title="${escapeAttribute(r.source_path || sourceLabel)}">
              <span>${escapeHtml(sourceLabel)}</span>${date ? ` · <time datetime="${escapeAttribute(conversationDate)}">${date}</time>` : ""}
            </div>
            ${canOpen
              ? `<span class="result-open-hint" aria-hidden="true">
                  Preview
                  <svg viewBox="0 0 24 24"><path d="m9 18 6-6-6-6"></path></svg>
                </span>`
              : '<span class="result-source-missing">Source unavailable</span>'}
          </div>
        </li>`;
    })
    .join("");

  container.innerHTML = `<ul class="results">${items}</ul>`;
}

function populateResultFilters(results: SearchResult[]) {
  const ideSelect = document.querySelector<HTMLSelectElement>("#filter-ide");
  const providerSelect = document.querySelector<HTMLSelectElement>("#filter-provider");
  if (!ideSelect || !providerSelect) return;

  const ideValues = [...new Set(results.map((result) => result.ide).filter(isPresent))].sort((a, b) =>
    ideLabel(a).localeCompare(ideLabel(b)),
  );
  const providerValues = [...new Set(results.map((result) => result.provider).filter(isPresent))].sort((a, b) =>
    providerLabel(a).localeCompare(providerLabel(b)),
  );

  ideSelect.innerHTML = [
    '<option value="">All IDEs</option>',
    ...ideValues.map((value) => `<option value="${escapeAttribute(value)}">${escapeHtml(ideLabel(value))}</option>`),
  ].join("");
  providerSelect.innerHTML = [
    '<option value="">All providers</option>',
    ...providerValues.map((value) =>
      `<option value="${escapeAttribute(value)}">${escapeHtml(providerLabel(value))}</option>`,
    ),
  ].join("");

  if (!ideValues.includes(selectedIde)) selectedIde = "";
  if (!providerValues.includes(selectedProvider)) selectedProvider = "";
  ideSelect.value = selectedIde;
  providerSelect.value = selectedProvider;
  ideSelect.disabled = ideValues.length === 0;
  providerSelect.disabled = providerValues.length === 0;
}

function setResultFiltersDisabled(disabled: boolean) {
  const ideSelect = document.querySelector<HTMLSelectElement>("#filter-ide");
  const providerSelect = document.querySelector<HTMLSelectElement>("#filter-provider");
  if (ideSelect) ideSelect.disabled = disabled;
  if (providerSelect) providerSelect.disabled = disabled;
}

function isPresent(value: string | null): value is string {
  return Boolean(value);
}

function usableDate(value?: string | null): string {
  if (!value || value === "unknown") return "";
  return value;
}

function highlightTerms(text: string, query: string): string {
  const terms = [...new Set(query.trim().split(/\s+/).filter((term) => term.length > 1))]
    .sort((a, b) => b.length - a.length);
  if (terms.length === 0) return escapeHtml(text);

  const pattern = terms.map(escapeRegExp).join("|");
  const matcher = new RegExp(`(${pattern})`, "giu");
  return text
    .split(matcher)
    .map((part) => terms.some((term) => term.localeCompare(part, undefined, { sensitivity: "accent" }) === 0)
      ? `<mark>${escapeHtml(part)}</mark>`
      : escapeHtml(part))
    .join("");
}

function formatDate(value: string): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat(undefined, {
    day: "numeric",
    month: "short",
    year: date.getFullYear() === new Date().getFullYear() ? undefined : "numeric",
  }).format(date);
}

function fileName(path: string): string {
  return path.split(/[\\/]/).filter(Boolean).pop() ?? "";
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function escapeHtml(s: string): string {
  const div = document.createElement("div");
  div.textContent = s;
  return div.innerHTML;
}

function escapeAttribute(value: string): string {
  return escapeHtml(value)
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}
