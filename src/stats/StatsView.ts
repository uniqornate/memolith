import { invoke } from "@tauri-apps/api/core";
import { renderHeatmap } from "./Heatmap";

export interface UsageStats {
  sessions: number;
  messages: number;
  total_tokens: number;
  active_days: number;
  current_streak: number;
  longest_streak: number;
  peak_hour: number | null;
  favorite_model: string | null;
  heatmap: Record<string, number>;
  date_range: { first: string | null; last: string | null };
}

const RANGES: { key: string; label: string; days: number | null }[] = [
  { key: "all", label: "All", days: null },
  { key: "30d", label: "30d", days: 30 },
  { key: "7d", label: "7d", days: 7 },
];

export async function mountStatsView(container: HTMLElement) {
  container.innerHTML = `<p>loading stats…</p>`;
  try {
    const stats = await invoke<UsageStats>("get_usage_stats", { force: false });
    render(container, stats, "all");
  } catch (e) {
    container.innerHTML = `<p class="error">stats error: ${e}</p>`;
  }
}

function render(container: HTMLElement, stats: UsageStats, activeRange: string) {
  const range = RANGES.find((r) => r.key === activeRange) ?? RANGES[0];
  const sliced = sliceHeatmap(stats.heatmap, range.days);

  const cards = buildCards(sliced, stats);

  container.innerHTML = `
    <div class="stats-header">
      <div class="range-tabs">
        ${RANGES.map((r) => `<button class="range-tab${r.key === activeRange ? " active" : ""}" data-range="${r.key}">${r.label}</button>`).join("")}
      </div>
      <button id="stats-refresh">&#x21bb; refresh</button>
    </div>
    <div class="stat-grid">
      ${cards.map((c) => `<div class="stat-card"><div class="stat-value">${c.value}</div><div class="stat-label">${c.label}</div></div>`).join("")}
    </div>
    <div id="heatmap-container"></div>
  `;

  const heatmapEl = container.querySelector<HTMLElement>("#heatmap-container");
  if (heatmapEl) renderHeatmap(heatmapEl, stats.heatmap, range.days);

  container.querySelectorAll<HTMLButtonElement>(".range-tab").forEach((btn) => {
    btn.addEventListener("click", () => render(container, stats, btn.dataset.range!));
  });

  container.querySelector<HTMLButtonElement>("#stats-refresh")?.addEventListener("click", async () => {
    container.innerHTML = `<p>refreshing…</p>`;
    try {
      await invoke("rebuild_stats_cache");
      const fresh = await invoke<UsageStats>("get_usage_stats", { force: false });
      render(container, fresh, activeRange);
    } catch (e) {
      container.innerHTML = `<p class="error">refresh error: ${e}</p>`;
    }
  });
}

function sliceHeatmap(heatmap: Record<string, number>, days: number | null): Record<string, number> {
  if (days === null) return heatmap;
  const cutoff = new Date();
  cutoff.setHours(0, 0, 0, 0);
  cutoff.setDate(cutoff.getDate() - (days - 1));
  const sliced: Record<string, number> = {};
  for (const [date, count] of Object.entries(heatmap)) {
    if (new Date(date) >= cutoff) sliced[date] = count;
  }
  return sliced;
}

function buildCards(sliced: Record<string, number>, stats: UsageStats) {
  const slicedMessages = Object.values(sliced).reduce((a, b) => a + b, 0);
  const slicedActiveDays = Object.keys(sliced).length;
  return [
    { value: fmt(stats.sessions), label: "Sessions" },
    { value: fmt(slicedMessages), label: "Messages" },
    { value: fmt(stats.total_tokens), label: "Total tokens" },
    { value: fmt(slicedActiveDays), label: "Active days" },
    { value: `${stats.current_streak}d`, label: "Current streak" },
    { value: `${stats.longest_streak}d`, label: "Longest streak" },
    { value: stats.peak_hour !== null ? formatHour(stats.peak_hour) : "—", label: "Peak hour" },
    { value: stats.favorite_model ?? "—", label: "Favorite model" },
  ];
}

function fmt(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(1)}K`;
  return String(n);
}

function formatHour(hour: number): string {
  const h = hour % 12 === 0 ? 12 : hour % 12;
  const suffix = hour < 12 ? "AM" : "PM";
  return `${h} ${suffix}`;
}
