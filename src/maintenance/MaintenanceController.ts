import { invoke } from "@tauri-apps/api/core";

interface MaintenanceStat {
  pending_drawers: number;
  pending_sources?: number;
  unresolved_sources?: number;
}

interface MaintenancePlan {
  mempalace_version: string;
  authored_at: MaintenanceStat;
  tool_results: MaintenanceStat;
  backup_required: boolean;
}

interface MaintenanceResult {
  backup_path: string;
}

export class MaintenanceController {
  private checked = false;
  private completed = false;
  private readonly overlay = document.querySelector<HTMLElement>("#maintenance-overlay");
  private readonly note = document.querySelector<HTMLElement>("#maintenance-note");
  private readonly result = document.querySelector<HTMLElement>("#maintenance-result");
  private readonly authored = document.querySelector<HTMLInputElement>("#maintenance-authored");
  private readonly toolResults = document.querySelector<HTMLInputElement>("#maintenance-tool-results");
  private readonly authoredDetail = document.querySelector<HTMLElement>("#maintenance-authored-detail");
  private readonly toolResultsDetail = document.querySelector<HTMLElement>("#maintenance-tool-results-detail");
  private readonly applyButton = document.querySelector<HTMLButtonElement>("#maintenance-apply");
  private readonly laterButton = document.querySelector<HTMLButtonElement>("#maintenance-later");

  constructor() {
    this.laterButton?.addEventListener("click", () => this.close());
    this.applyButton?.addEventListener("click", () => {
      if (this.completed) {
        this.close();
        return;
      }
      void this.apply();
    });
  }

  async check() {
    if (this.checked || sessionStorage.getItem("memolith:maintenance-later") === "1") return;
    this.checked = true;
    try {
      const plan = await invoke<MaintenancePlan>("get_maintenance_plan");
      const authoredPending = plan.authored_at.pending_drawers;
      const toolPending = plan.tool_results.pending_drawers;
      if (!authoredPending && !toolPending) return;

      if (this.authoredDetail) {
        this.authoredDetail.textContent = authoredPending
          ? `${authoredPending.toLocaleString()} memories can receive their original date`
          : "Already up to date";
      }
      if (this.toolResultsDetail) {
        this.toolResultsDetail.textContent = toolPending
          ? `${toolPending.toLocaleString()} machine-only memories from ${plan.tool_results.pending_sources ?? 0} sources`
          : "No machine-only memories found";
      }
      if (this.authored) {
        this.authored.checked = authoredPending > 0;
        this.authored.disabled = authoredPending === 0;
      }
      if (this.toolResults) {
        this.toolResults.checked = toolPending > 0;
        this.toolResults.disabled = toolPending === 0;
      }
      if (this.note) {
        this.note.textContent = `Dry-run complete with MemPalace ${plan.mempalace_version}. A verified local backup is created before any change.`;
      }
      this.overlay?.classList.add("open");
    } catch (error) {
      // Maintenance is optional; normal search and sync remain available.
      console.warn("Maintenance plan could not be prepared", error);
    }
  }

  private async apply() {
    const actions: string[] = [];
    if (this.authored?.checked) actions.push("authored_at");
    if (this.toolResults?.checked) actions.push("tool_results");
    if (!actions.length || !this.applyButton) return;

    this.applyButton.disabled = true;
    if (this.laterButton) this.laterButton.disabled = true;
    this.applyButton.textContent = "Backing up…";
    if (this.result) this.result.textContent = "Keep Memolith open while the verified backup and maintenance complete.";
    try {
      const response = await invoke<MaintenanceResult>("apply_maintenance", {
        actions,
        confirmed: true,
      });
      if (this.result) this.result.textContent = `Complete. Backup: ${response.backup_path}`;
      this.applyButton.textContent = "Done";
      this.applyButton.disabled = false;
      this.completed = true;
      window.dispatchEvent(new CustomEvent("memolith:sync-complete"));
    } catch (error) {
      if (this.result) this.result.textContent = String(error);
      this.applyButton.textContent = "Try again";
      this.applyButton.disabled = false;
      if (this.laterButton) this.laterButton.disabled = false;
    }
  }

  private close() {
    sessionStorage.setItem("memolith:maintenance-later", "1");
    this.overlay?.classList.remove("open");
  }
}
