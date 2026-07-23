import { invoke } from "@tauri-apps/api/core";
import { marked } from "marked";
import type { Highlighter } from "shiki";

export interface ConversationMessage {
  role: string;
  text: string;
  timestamp: string | null;
  model: string | null;
}

export interface Conversation {
  source_path: string;
  kind: string;
  messages: ConversationMessage[];
}

const SHIKI_THEME = "github-dark";
const SHIKI_LANGS = [
  "typescript",
  "javascript",
  "python",
  "rust",
  "bash",
  "json",
  "markdown",
  "html",
  "css",
  "sql",
];

const LANG_ALIASES: Record<string, string> = {
  ts: "typescript",
  tsx: "typescript",
  js: "javascript",
  jsx: "javascript",
  py: "python",
  rs: "rust",
  sh: "bash",
  shell: "bash",
  md: "markdown",
};

let highlighterPromise: Promise<Highlighter> | null = null;

/** Pay Shiki's WASM/grammar init cost once, in parallel with sidecar warm-up. */
export function preWarmHighlighter(): Promise<Highlighter> {
  if (!highlighterPromise) {
    highlighterPromise = import("shiki").then(({ createHighlighter }) =>
      createHighlighter({ themes: [SHIKI_THEME], langs: SHIKI_LANGS }),
    );
  }
  return highlighterPromise;
}

export class ConversationViewer {
  private overlayEl: HTMLElement;
  private messagesEl: HTMLElement;
  private conversationWellEl: HTMLElement;
  private titleEl: HTMLElement;
  private subtitleEl: HTMLElement;
  private searchInputEl: HTMLInputElement;
  private searchCountEl: HTMLElement;
  private currentConversation: Conversation | null = null;
  private searchMatches: number[] = [];
  private activeSearchMatch = -1;
  private lastFocusedElement: HTMLElement | null = null;
  private openRequest = 0;
  private loadingTimer: number | undefined;
  private lastSourcePath = "";
  private lastMatchText: string | undefined;

  constructor(overlayEl: HTMLElement) {
    this.overlayEl = overlayEl;
    this.messagesEl = requiredElement(overlayEl, "#viewer-messages");
    this.conversationWellEl = requiredElement(overlayEl, ".conversation-well");
    this.titleEl = requiredElement(overlayEl, "#viewer-title");
    this.subtitleEl = requiredElement(overlayEl, "#viewer-subtitle");
    this.searchInputEl = requiredElement<HTMLInputElement>(overlayEl, "#viewer-search");
    this.searchCountEl = requiredElement(overlayEl, "#viewer-search-count");

    overlayEl.querySelector("#viewer-close")?.addEventListener("click", () => this.close());
    overlayEl.querySelector("#viewer-search-prev")?.addEventListener("click", () => this.stepSearch(-1));
    overlayEl.querySelector("#viewer-search-next")?.addEventListener("click", () => this.stepSearch(1));
    this.searchInputEl.addEventListener("input", () => this.updateSearch());

    overlayEl.addEventListener("click", (event) => {
      if (event.target === overlayEl) this.close();
    });

    this.messagesEl.addEventListener("click", (event) => {
      const target = event.target as HTMLElement;
      const retryButton = target.closest<HTMLButtonElement>(".viewer-retry");
      if (retryButton) {
        void this.open(this.lastSourcePath, this.lastMatchText);
        return;
      }
      const messageButton = target.closest<HTMLButtonElement>(".copy-message");
      if (messageButton) {
        const index = Number(messageButton.dataset.messageIndex);
        const message = this.currentConversation?.messages[index];
        if (message) void this.copyWithFeedback(message.text, messageButton);
        return;
      }

      const codeButton = target.closest<HTMLButtonElement>(".copy-code");
      if (codeButton) {
        const code = codeButton.closest(".code-shell")?.querySelector("pre")?.textContent ?? "";
        if (code) void this.copyWithFeedback(code, codeButton);
      }
    });

    window.addEventListener("keydown", (event) => {
      if (!this.isOpen()) return;

      if (event.key === "Escape") {
        event.preventDefault();
        this.close();
        return;
      }

      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "f") {
        event.preventDefault();
        event.stopImmediatePropagation();
        this.focusSearch();
        return;
      }

      if (event.key === "Enter" && document.activeElement === this.searchInputEl) {
        event.preventDefault();
        this.stepSearch(event.shiftKey ? -1 : 1);
      }
    }, true);
  }

  isOpen(): boolean {
    return this.overlayEl.classList.contains("open");
  }

  focusSearch(): void {
    this.searchInputEl.focus();
    this.searchInputEl.select();
  }

  async open(sourcePath: string, matchText?: string) {
    const requestId = ++this.openRequest;
    this.lastSourcePath = sourcePath;
    this.lastMatchText = matchText;
    window.clearInterval(this.loadingTimer);

    if (!this.isOpen()) {
      this.lastFocusedElement = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    }

    this.currentConversation = null;
    this.searchMatches = [];
    this.activeSearchMatch = -1;
    this.searchInputEl.value = "";
    this.searchCountEl.textContent = "";
    this.titleEl.textContent = displayFileName(sourcePath);
    this.subtitleEl.textContent = "Loading source…";
    this.messagesEl.innerHTML = `
      <div class="viewer-loading">
        <strong>Opening conversation</strong>
        <span data-conversation-elapsed>Reading the archive and preparing Markdown…</span>
      </div>`;
    this.messagesEl.setAttribute("aria-busy", "true");
    this.overlayEl.classList.add("open");
    document.body.classList.add("modal-open");
    const startedAt = performance.now();
    this.loadingTimer = window.setInterval(() => {
      const elapsed = Math.max(1, Math.round((performance.now() - startedAt) / 1000));
      const status = this.messagesEl.querySelector<HTMLElement>("[data-conversation-elapsed]");
      if (status) {
        status.textContent = elapsed < 5
          ? `Reading the archive · ${elapsed}s`
          : `Large conversation, still working · ${elapsed}s`;
      }
    }, 500);

    try {
      const conversation = await invoke<Conversation>("get_conversation", { sourcePath });
      if (requestId !== this.openRequest) return;
      this.currentConversation = conversation;
      await this.render(conversation, matchText, requestId);
    } catch (error) {
      if (requestId !== this.openRequest) return;
      this.subtitleEl.textContent = sourcePath;
      this.messagesEl.innerHTML = `
        <div class="viewer-error">
          <strong class="error">Conversation could not be loaded</strong>
          <span>The source is still indexed. You can retry without closing this window.</span>
          <button type="button" class="small-button viewer-retry">Try again</button>
          <details class="viewer-error-details">
            <summary>Technical details</summary>
            <code>${escapeHtml(String(error))}</code>
          </details>
        </div>`;
    } finally {
      if (requestId === this.openRequest) {
        window.clearInterval(this.loadingTimer);
        this.loadingTimer = undefined;
        this.messagesEl.setAttribute("aria-busy", "false");
      }
    }
  }

  close() {
    this.openRequest += 1;
    window.clearInterval(this.loadingTimer);
    this.loadingTimer = undefined;
    this.overlayEl.classList.remove("open");
    document.body.classList.remove("modal-open");
    this.searchInputEl.value = "";
    this.searchCountEl.textContent = "";
    this.lastFocusedElement?.focus();
  }

  private async render(conversation: Conversation, matchText: string | undefined, requestId: number) {
    let highlighter: Highlighter | null = null;
    try {
      highlighter = await preWarmHighlighter();
    } catch {
      // The conversation remains readable if syntax highlighting cannot initialize.
    }
    if (requestId !== this.openRequest) return;

    marked.use({
      renderer: {
        code({ text, lang }) {
          const requestedLanguage = (lang || "").split(/\s+/)[0].toLowerCase();
          const normalizedLanguage = LANG_ALIASES[requestedLanguage] ?? requestedLanguage;
          const languageLabel = requestedLanguage || "plain text";
          let codeHtml: string;

          if (highlighter && SHIKI_LANGS.includes(normalizedLanguage)) {
            try {
              codeHtml = highlighter.codeToHtml(text, {
                lang: normalizedLanguage,
                theme: SHIKI_THEME,
              });
            } catch {
              codeHtml = plainCode(text);
            }
          } else {
            codeHtml = plainCode(text);
          }

          return `
            <div class="code-shell">
              <div class="code-toolbar">
                <span>${escapeHtml(languageLabel)}</span>
                <button type="button" class="copy-code">Copy code</button>
              </div>
              ${codeHtml}
            </div>`;
        },
      },
    });

    this.titleEl.textContent = displayFileName(conversation.source_path);
    this.subtitleEl.textContent = [
      humanizeKind(conversation.kind),
      `${conversation.messages.length} ${conversation.messages.length === 1 ? "message" : "messages"}`,
      conversation.source_path,
    ].filter(Boolean).join("  ·  ");

    let matchedIndex = -1;
    const html = conversation.messages
      .map((message, index) => {
        const role = message.role.toLowerCase();
        const isUser = role === "user";
        const isMatch = Boolean(matchText && message.text.includes(matchText));
        if (isMatch && matchedIndex === -1) matchedIndex = index;
        const bodyHtml = marked.parse(message.text, { async: false }) as string;
        const details = [
          message.timestamp ? formatTimestamp(message.timestamp) : null,
          message.model,
        ].filter(Boolean);

        return `
          <article
            class="msg ${isUser ? "msg-user" : "msg-assistant"}${isMatch ? " msg-highlight" : ""}"
            data-index="${index}"
          >
            <header class="message-heading">
              <div class="message-identity">
                <span class="role-label">${escapeHtml(roleLabel(message.role))}</span>
                ${details.length > 0 ? `<span class="message-detail">${escapeHtml(details.join(" · "))}</span>` : ""}
              </div>
              <div class="message-actions">
                <button type="button" class="copy-message" data-message-index="${index}">Copy message</button>
              </div>
            </header>
            <div class="msg-body">${bodyHtml}</div>
          </article>`;
      })
      .join("");

    this.messagesEl.innerHTML = html || `
      <div class="viewer-empty">
        No readable messages were found in this ${escapeHtml(humanizeKind(conversation.kind).toLowerCase())}.
      </div>`;

    requestAnimationFrame(() => {
      if (matchedIndex >= 0) {
        this.scrollToMessage(matchedIndex);
      } else {
        this.conversationWellEl.scrollTop = 0;
      }
    });
  }

  private updateSearch() {
    const query = this.searchInputEl.value.trim().toLocaleLowerCase();
    const messageElements = [...this.messagesEl.querySelectorAll<HTMLElement>(".msg")];
    messageElements.forEach((element) => {
      element.classList.remove("msg-search-match", "msg-search-current", "msg-search-muted");
    });

    if (!query || !this.currentConversation) {
      this.searchMatches = [];
      this.activeSearchMatch = -1;
      this.searchCountEl.textContent = "";
      return;
    }

    this.searchMatches = this.currentConversation.messages
      .map((message, index) => message.text.toLocaleLowerCase().includes(query) ? index : -1)
      .filter((index) => index >= 0);
    this.activeSearchMatch = this.searchMatches.length > 0 ? 0 : -1;

    const matchSet = new Set(this.searchMatches);
    messageElements.forEach((element) => {
      const index = Number(element.dataset.index);
      element.classList.add(matchSet.has(index) ? "msg-search-match" : "msg-search-muted");
    });

    this.paintActiveSearchMatch();
  }

  private stepSearch(direction: 1 | -1) {
    if (this.searchMatches.length === 0) return;
    this.activeSearchMatch =
      (this.activeSearchMatch + direction + this.searchMatches.length) % this.searchMatches.length;
    this.paintActiveSearchMatch();
  }

  private paintActiveSearchMatch() {
    this.messagesEl.querySelectorAll(".msg-search-current").forEach((element) => {
      element.classList.remove("msg-search-current");
    });

    if (this.searchMatches.length === 0 || this.activeSearchMatch < 0) {
      this.searchCountEl.textContent = this.searchInputEl.value.trim() ? "No matches" : "";
      return;
    }

    const messageIndex = this.searchMatches[this.activeSearchMatch];
    const element = this.messagesEl.querySelector<HTMLElement>(`.msg[data-index="${messageIndex}"]`);
    element?.classList.add("msg-search-current");
    this.searchCountEl.textContent = `${this.activeSearchMatch + 1} / ${this.searchMatches.length}`;
    this.scrollToMessage(messageIndex);
  }

  private scrollToMessage(index: number) {
    const element = this.messagesEl.querySelector<HTMLElement>(`.msg[data-index="${index}"]`);
    element?.scrollIntoView({ block: "center", behavior: "smooth" });
  }

  private async copyWithFeedback(text: string, button: HTMLButtonElement) {
    const originalLabel = button.textContent ?? "Copy";
    const copied = await copyText(text);
    button.textContent = copied ? "Copied" : "Copy failed";
    button.classList.toggle("copied", copied);
    window.setTimeout(() => {
      button.textContent = originalLabel;
      button.classList.remove("copied");
    }, 1400);
  }
}

function requiredElement<T extends HTMLElement = HTMLElement>(root: ParentNode, selector: string): T {
  const element = root.querySelector<T>(selector);
  if (!element) throw new Error(`Conversation viewer is missing ${selector}`);
  return element;
}

function plainCode(text: string): string {
  return `<pre class="plain-code"><code>${escapeHtml(text)}</code></pre>`;
}

function displayFileName(path: string): string {
  const file = path.split(/[\\/]/).filter(Boolean).pop() ?? "Conversation";
  return file.replace(/\.(json|jsonl|md|txt)$/i, "") || "Conversation";
}

function humanizeKind(kind: string): string {
  if (!kind) return "Archived conversation";
  return kind
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, (character) => character.toUpperCase());
}

function roleLabel(role: string): string {
  const normalized = role.toLowerCase();
  if (normalized === "user") return "You";
  if (normalized === "assistant") return "Assistant";
  return humanizeKind(role);
}

function formatTimestamp(timestamp: string): string {
  const date = new Date(timestamp);
  if (Number.isNaN(date.getTime())) return timestamp;
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.setAttribute("readonly", "");
    textarea.style.position = "fixed";
    textarea.style.opacity = "0";
    document.body.appendChild(textarea);
    textarea.select();
    const copied = document.execCommand("copy");
    textarea.remove();
    return copied;
  }
}

function escapeHtml(value: string): string {
  const element = document.createElement("div");
  element.textContent = value;
  return element.innerHTML;
}
