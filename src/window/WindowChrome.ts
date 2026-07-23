import { invoke } from "@tauri-apps/api/core";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { renderBrandIcon } from "../search/SourceBadges";
import type { RecentChat } from "../sync/SyncController";

const IDE_ICON: Record<string, string> = {
  codex: "openai",
  chatgpt: "openai",
  claude_code: "claude",
  cursor: "cursor",
  antigravity: "antigravity",
  windsurf: "windsurf",
};

export function mountWindowChrome() {
  const appWindow = getCurrentWindow();
  document.querySelector("#window-minimize")?.addEventListener("click", () => void appWindow.minimize());
  document.querySelector("#window-maximize")?.addEventListener("click", () => void appWindow.toggleMaximize());
  document.querySelector("#window-close")?.addEventListener("click", () => void appWindow.close());

  const commandBar = document.querySelector<HTMLElement>("#command-bar");
  commandBar?.addEventListener("dblclick", (event) => {
    if ((event.target as HTMLElement).closest("button, input, select, .window-controls")) return;
    void appWindow.toggleMaximize();
  });

  const refresh = () => void renderRecentChats();
  refresh();
  window.setInterval(refresh, 30_000);
  window.addEventListener("memolith:sync-complete", refresh);
}

async function renderRecentChats() {
  const track = document.querySelector<HTMLElement>("#recent-chat-track");
  if (!track) return;
  try {
    const response = await invoke<{ chats: RecentChat[] }>("get_recent_chats", { limit: 10 });
    if (!response.chats.length) {
      track.classList.add("static");
      return;
    }
    const strip = response.chats.map(makeMarqueeItem);
    track.replaceChildren(...strip, ...response.chats.map(makeMarqueeItem));
    track.classList.toggle("static", response.chats.length < 3);
  } catch {
    // The marquee stays intentionally quiet while the sidecar is warming.
  }
}

function makeMarqueeItem(chat: RecentChat): HTMLElement {
  const item = document.createElement("span");
  item.className = "recent-chat-item";
  const icon = document.createElement("span");
  icon.className = "recent-chat-icon";
  icon.innerHTML = renderBrandIcon(IDE_ICON[chat.ide || ""] || chat.provider || undefined);
  const text = document.createElement("span");
  text.textContent = compact(chat.summary);
  item.append(icon, text);
  return item;
}

function compact(value: string): string {
  const text = value.replace(/\s+/g, " ").trim();
  return text.length > 74 ? `${text.slice(0, 73).trimEnd()}…` : text;
}
