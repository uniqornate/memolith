import { invoke } from "@tauri-apps/api/core";
import { open } from "@tauri-apps/plugin-dialog";
import { renderSourceBadges } from "../search/SourceBadges";

export interface RecentChat {
  source_path: string;
  summary: string;
  synced_at: number;
  ide?: string | null;
  provider?: string | null;
  model?: string | null;
}

interface SyncEvent {
  kind: string;
  title: string;
  detail: string;
  timestamp: number;
}

interface SyncTask {
  id: string;
  status: "queued" | "running" | "complete" | "error";
  stage: string;
  progress: number;
  completed_sources: number;
  total_sources: number;
  events: SyncEvent[];
  new_items: RecentChat[];
  warnings: string[];
  error: string | null;
}

interface AddSourceResponse {
  added?: boolean;
  source?: { id: string; path: string };
  error?: string;
  diagnostic_prompt?: string;
}

export class SyncController {
  private taskId: string | null = null;
  private pollTimer: number | null = null;
  private readonly addButton = document.querySelector<HTMLButtonElement>("#add-source");
  private readonly syncButton = document.querySelector<HTMLButtonElement>("#sync-sources");
  private readonly syncOverlay = document.querySelector<HTMLElement>("#sync-overlay");
  private readonly errorOverlay = document.querySelector<HTMLElement>("#source-error-overlay");
  private readonly progress = document.querySelector<HTMLElement>("#sync-progress-bar");
  private readonly stage = document.querySelector<HTMLElement>("#sync-stage");
  private readonly events = document.querySelector<HTMLElement>("#sync-events");
  private readonly items = document.querySelector<HTMLElement>("#sync-new-items");
  private readonly itemCount = document.querySelector<HTMLElement>("#sync-new-count");
  private readonly summary = document.querySelector<HTMLElement>("#sync-summary");
  private readonly done = document.querySelector<HTMLButtonElement>("#sync-done");
  private readonly diagnostic = document.querySelector<HTMLElement>("#source-error-copy");

  constructor(private readonly onOpenConversation: (sourcePath: string, summary?: string) => void) {
    this.addButton?.addEventListener("click", () => void this.chooseSource());
    this.syncButton?.addEventListener("click", () => void this.start());
    document.querySelector("#sync-close")?.addEventListener("click", () => this.hideSync());
    this.done?.addEventListener("click", () => this.hideSync());
    document.querySelector("#source-error-close")?.addEventListener("click", () => this.hideError());
    document.querySelector("#source-error-copy-button")?.addEventListener("click", () => void this.copyDiagnostic());
    this.errorOverlay?.addEventListener("mousedown", (event) => {
      if (event.target === this.errorOverlay) this.hideError();
    });
    this.syncOverlay?.addEventListener("mousedown", (event) => {
      if (event.target === this.syncOverlay) this.hideSync();
    });
    this.items?.addEventListener("click", (event) => {
      const card = (event.target as HTMLElement).closest<HTMLElement>("[data-sync-source]");
      if (!card) return;
      this.hideSync();
      this.onOpenConversation(card.dataset.syncSource!, card.dataset.syncSummary);
    });
  }

  private async chooseSource() {
    if (!this.addButton) return;
    this.addButton.disabled = true;
    try {
      const selected = await open({
        directory: true,
        multiple: false,
        title: "Add a conversation archive",
      });
      if (!selected || Array.isArray(selected)) return;
      const result = await invoke<AddSourceResponse>("add_source", { path: selected });
      if (result.error) {
        this.showError(result.diagnostic_prompt || result.error);
        return;
      }
      const sourceId = result.source?.id;
      await this.start(sourceId ? [sourceId] : undefined);
    } catch (error) {
      this.showError(this.fallbackDiagnostic(String(error)));
    } finally {
      this.addButton.disabled = false;
    }
  }

  private async start(sourceIds?: string[]) {
    this.showSync();
    this.setBusy(true);
    this.renderPending();
    try {
      const task = await invoke<SyncTask>("start_sync", { sourceIds });
      this.taskId = task.id;
      this.render(task);
      this.schedulePoll(300);
    } catch (error) {
      this.renderFailure(String(error));
    }
  }

  private schedulePoll(delay = 650) {
    if (this.pollTimer !== null) window.clearTimeout(this.pollTimer);
    this.pollTimer = window.setTimeout(() => void this.poll(), delay);
  }

  private async poll() {
    if (!this.taskId) return;
    try {
      const task = await invoke<SyncTask>("get_sync_status", { taskId: this.taskId });
      this.render(task);
      if (task.status === "queued" || task.status === "running") {
        this.schedulePoll();
      } else {
        this.taskId = null;
        this.setBusy(false, task.status === "complete");
        window.dispatchEvent(new CustomEvent("memolith:sync-complete", { detail: task }));
      }
    } catch (error) {
      this.renderFailure(String(error));
    }
  }

  private render(task: SyncTask) {
    if (this.stage) this.stage.textContent = task.stage;
    if (this.progress) this.progress.style.width = `${Math.max(2, Math.min(100, task.progress))}%`;
    if (this.events) {
      this.events.replaceChildren(
        ...task.events.slice(-8).reverse().map((event) => {
          const row = document.createElement("div");
          row.className = `sync-event sync-event-${event.kind}`;
          const dot = document.createElement("span");
          dot.className = "sync-event-dot";
          const copy = document.createElement("div");
          const title = document.createElement("strong");
          title.textContent = event.title;
          const detail = document.createElement("p");
          detail.textContent = event.detail;
          copy.append(title, detail);
          row.append(dot, copy);
          return row;
        }),
      );
    }
    this.renderItems(task.new_items || []);
    if (this.summary) {
      const sources = task.total_sources
        ? `${task.completed_sources}/${task.total_sources} sources`
        : "Discovering sources";
      this.summary.textContent = task.error
        ? task.error
        : task.warnings.length
          ? `${sources} · ${task.warnings.length} warning${task.warnings.length === 1 ? "" : "s"}`
          : sources;
    }
  }

  private renderItems(items: RecentChat[]) {
    if (!this.items || !this.itemCount) return;
    this.itemCount.textContent = items.length ? `${items.length} found` : "None yet";
    if (!items.length) {
      this.items.innerHTML = '<p class="sync-empty">New and changed conversations will collect here.</p>';
      return;
    }
    this.items.replaceChildren(
      ...items.slice(0, 30).map((item) => {
        const card = document.createElement("button");
        card.type = "button";
        card.className = "sync-result-card";
        card.dataset.syncSource = item.source_path;
        card.dataset.syncSummary = item.summary;
        const badges = document.createElement("div");
        badges.className = "sync-result-badges";
        badges.innerHTML = renderSourceBadges(item.ide, item.provider, item.model);
        const summary = document.createElement("p");
        summary.textContent = item.summary;
        const hint = document.createElement("span");
        hint.textContent = "Open conversation";
        card.append(badges, summary, hint);
        return card;
      }),
    );
  }

  private renderPending() {
    if (this.stage) this.stage.textContent = "Preparing registered sources…";
    if (this.progress) this.progress.style.width = "3%";
    if (this.events) this.events.innerHTML = '<div class="sync-event"><span class="sync-event-dot"></span><div><strong>Starting sync</strong><p>Checking registered archives</p></div></div>';
    this.renderItems([]);
    if (this.summary) this.summary.textContent = "Sync continues safely if this window is hidden.";
  }

  private renderFailure(error: string) {
    this.taskId = null;
    if (this.stage) this.stage.textContent = "Sync could not continue";
    if (this.summary) this.summary.textContent = error;
    if (this.progress) this.progress.style.width = "100%";
    this.syncOverlay?.classList.add("sync-error");
    this.setBusy(false, false);
  }

  private setBusy(busy: boolean, success = false) {
    this.syncButton?.classList.toggle("syncing", busy);
    this.syncOverlay?.classList.toggle("sync-complete", !busy && success);
    this.syncOverlay?.classList.toggle("sync-error", !busy && !success);
    if (this.done) {
      this.done.disabled = busy;
      this.done.textContent = busy ? "Working…" : success ? "Done" : "Close";
    }
  }

  private showSync() {
    this.syncOverlay?.classList.add("open");
  }

  private hideSync() {
    this.syncOverlay?.classList.remove("open");
  }

  private showError(message: string) {
    if (this.diagnostic) this.diagnostic.textContent = message;
    this.errorOverlay?.classList.add("open");
  }

  private hideError() {
    this.errorOverlay?.classList.remove("open");
  }

  private async copyDiagnostic() {
    const text = this.diagnostic?.textContent || "";
    if (!text) return;
    await navigator.clipboard.writeText(text);
    const button = document.querySelector<HTMLButtonElement>("#source-error-copy-button");
    if (button) {
      button.textContent = "Copied";
      window.setTimeout(() => (button.textContent = "Copy message"), 1400);
    }
  }

  private fallbackDiagnostic(error: string): string {
    return `I am debugging a Memolith manual archive import.\n\nMemolith error:\n${error}\n\nPlease identify the likely archive layout or access problem and propose the smallest safe fix. Do not modify or delete the original archive.`;
  }
}
