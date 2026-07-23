import { invoke } from "@tauri-apps/api/core";
import { marked } from "marked";
import type { ConversationMessage } from "../viewer/ConversationViewer";

interface PreviewResponse {
  source_path: string;
  kind: string;
  messages: ConversationMessage[];
  message_count: number;
}

export interface PreviewSelection {
  sourcePath: string;
  matchText?: string;
}

const HOVER_DELAY_MS = 260;
const cache = new Map<string, Promise<PreviewResponse>>();

export class ConversationPreview {
  private showTimer: number | undefined;
  private requestId = 0;
  private activeCard: HTMLElement | null = null;
  private selection: PreviewSelection | null = null;

  constructor(
    resultsEl: HTMLElement,
    private previewEl: HTMLElement,
    private onSelectionChange: (selection: PreviewSelection | null) => void,
  ) {
    resultsEl.addEventListener("pointerover", (event) => {
      if (event.pointerType === "touch") return;
      const card = (event.target as HTMLElement).closest<HTMLElement>(".result[data-source]");
      if (!card || card === this.activeCard) return;
      this.schedule(card);
    });
    resultsEl.addEventListener("pointerout", (event) => {
      const card = (event.target as HTMLElement).closest<HTMLElement>(".result[data-source]");
      if (!card) return;
      const next = event.relatedTarget as Node | null;
      if (next && card.contains(next)) return;
      window.clearTimeout(this.showTimer);
    });
    resultsEl.addEventListener("focusin", (event) => {
      const card = (event.target as HTMLElement).closest<HTMLElement>(".result[data-source]");
      if (card) this.schedule(card);
    });
    resultsEl.addEventListener("scroll", () => window.clearTimeout(this.showTimer), { passive: true });
  }

  getSelection(): PreviewSelection | null {
    return this.selection;
  }

  selectCard(card: HTMLElement, immediate = false): void {
    window.clearTimeout(this.showTimer);
    if (immediate) {
      void this.show(card);
    } else {
      this.schedule(card);
    }
  }

  clear(): void {
    window.clearTimeout(this.showTimer);
    this.requestId += 1;
    this.activeCard?.classList.remove("preview-selected");
    this.activeCard = null;
    this.selection = null;
    this.onSelectionChange(null);
    this.previewEl.innerHTML = `
      <div class="preview-empty">
        <div class="empty-orbit" aria-hidden="true"><span></span></div>
        <strong>Conversation preview</strong>
        <p>Hover over a result to read its beginning here. Select it, then use fullscreen for the complete conversation.</p>
      </div>`;
  }

  private schedule(card: HTMLElement): void {
    window.clearTimeout(this.showTimer);
    this.showTimer = window.setTimeout(() => void this.show(card), HOVER_DELAY_MS);
  }

  private async show(card: HTMLElement): Promise<void> {
    const sourcePath = card.dataset.source;
    if (!sourcePath) return;

    this.activeCard?.classList.remove("preview-selected");
    this.activeCard = card;
    card.classList.add("preview-selected");
    this.selection = { sourcePath, matchText: card.dataset.text };
    this.onSelectionChange(this.selection);

    const requestId = ++this.requestId;
    this.previewEl.innerHTML = `
      <div class="preview-loading">
        <span class="preview-pulse" aria-hidden="true"></span>
        Reading conversation…
      </div>`;

    try {
      let request = cache.get(sourcePath);
      if (!request) {
        request = invoke<PreviewResponse>("get_conversation_preview", { sourcePath });
        cache.set(sourcePath, request);
        request.catch(() => cache.delete(sourcePath));
      }
      const preview = await request;
      if (requestId !== this.requestId || this.activeCard !== card) return;
      this.render(preview);
    } catch {
      if (requestId !== this.requestId || this.activeCard !== card) return;
      const fallback = card.dataset.text || "";
      this.previewEl.innerHTML = `
        <div class="preview-heading">
          <span>Conversation preview</span>
          <span>Indexed excerpt</span>
        </div>
        <div class="preview-messages">
          <div class="preview-fallback">${escapeHtml(fallback)}</div>
        </div>
        <div class="preview-hint">Use fullscreen to open the complete conversation</div>`;
    }
  }

  private render(preview: PreviewResponse): void {
    const messages = preview.messages.map((message) => {
      const role = message.role.toLowerCase() === "user" ? "You" : "Assistant";
      const body = marked.parse(message.text, { async: false }) as string;
      const model = message.model ? `<span>${escapeHtml(message.model)}</span>` : "";
      return `
        <section class="preview-message">
          <header class="preview-message-heading">
            <span class="preview-role">${role}</span>
            ${model}
          </header>
          <div class="preview-body">${body}</div>
        </section>`;
    }).join("");

    this.previewEl.innerHTML = `
      <div class="preview-heading">
        <span>Conversation preview</span>
        <span>${preview.message_count} ${preview.message_count === 1 ? "message" : "messages"}</span>
      </div>
      <div class="preview-messages">${messages || '<div class="preview-fallback">No readable beginning was found.</div>'}</div>
      <div class="preview-hint">Use fullscreen to search and read the complete conversation</div>`;
  }
}

function escapeHtml(value: string): string {
  const element = document.createElement("div");
  element.textContent = value;
  return element.innerHTML;
}
