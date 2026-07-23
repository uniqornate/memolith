const DAY_MS = 24 * 60 * 60 * 1000;
const DAY_LABELS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

export function renderHeatmap(container: HTMLElement, heatmap: Record<string, number>, rangeDays: number | null) {
  const dates = Object.keys(heatmap);
  if (dates.length === 0) {
    container.innerHTML = "<p>no activity recorded yet</p>";
    return;
  }

  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const earliest = rangeDays ? new Date(today.getTime() - (rangeDays - 1) * DAY_MS) : new Date(dates.sort()[0]);
  earliest.setHours(0, 0, 0, 0);

  // Align the grid to start on a Sunday so day-of-week rows line up.
  const gridStart = new Date(earliest);
  gridStart.setDate(gridStart.getDate() - gridStart.getDay());

  const maxCount = Math.max(...Object.values(heatmap), 1);

  const weeks: { date: Date; count: number }[][] = [];
  let cursor = new Date(gridStart);
  let week: { date: Date; count: number }[] = [];
  while (cursor <= today) {
    const key = toDateKey(cursor);
    week.push({ date: new Date(cursor), count: heatmap[key] ?? 0 });
    if (cursor.getDay() === 6) {
      weeks.push(week);
      week = [];
    }
    cursor = new Date(cursor.getTime() + DAY_MS);
  }
  if (week.length > 0) weeks.push(week);

  const cols = weeks
    .map((w) => {
      const cells = w
        .map((cell) => {
          const inRange = cell.date >= earliest && cell.date <= today;
          if (!inRange) return `<div class="heat-cell" data-level="-1"></div>`;
          const level = levelFor(cell.count, maxCount);
          const title = `${cell.count} messages on ${toDateKey(cell.date)}`;
          return `<div class="heat-cell" data-level="${level}" title="${title}"></div>`;
        })
        .join("");
      return `<div class="heat-week">${cells}</div>`;
    })
    .join("");

  container.innerHTML = `
    <div class="heatmap-wrap">
      <div class="heat-day-labels">${DAY_LABELS.map((d) => `<span>${d}</span>`).join("")}</div>
      <div class="heatmap">${cols}</div>
    </div>`;
}

function levelFor(count: number, maxCount: number): number {
  if (count === 0) return 0;
  const ratio = count / maxCount;
  if (ratio > 0.75) return 4;
  if (ratio > 0.5) return 3;
  if (ratio > 0.25) return 2;
  return 1;
}

function toDateKey(d: Date): string {
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${y}-${m}-${day}`;
}
