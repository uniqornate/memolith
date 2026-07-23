import { getCurrentWebview } from "@tauri-apps/api/webview";

const STORAGE_KEY = "memolith:interface-scale";
const MIN_SCALE = 0.8;
const MAX_SCALE = 1.3;
const SCALE_STEP = 0.1;
const DEFAULT_SCALE = 1;

function clampScale(value: number) {
  return Math.min(MAX_SCALE, Math.max(MIN_SCALE, Math.round(value * 10) / 10));
}

function readSavedScale() {
  const saved = Number.parseFloat(localStorage.getItem(STORAGE_KEY) ?? "");
  return Number.isFinite(saved) ? clampScale(saved) : DEFAULT_SCALE;
}

async function applyScale(scale: number) {
  try {
    await getCurrentWebview().setZoom(scale);
  } catch {
    // Keep browser preview usable when the Tauri runtime is unavailable.
    document.documentElement.style.zoom = String(scale);
  }
}

export function mountInterfaceScale() {
  const decreaseButton = document.querySelector<HTMLButtonElement>("#ui-scale-down");
  const increaseButton = document.querySelector<HTMLButtonElement>("#ui-scale-up");
  if (!decreaseButton || !increaseButton) return;

  let scale = readSavedScale();

  const updateControls = () => {
    const percent = Math.round(scale * 100);
    decreaseButton.disabled = scale <= MIN_SCALE;
    increaseButton.disabled = scale >= MAX_SCALE;
    decreaseButton.title = `Make interface smaller · ${percent}%`;
    increaseButton.title = `Make interface larger · ${percent}%`;
    decreaseButton.setAttribute("aria-label", `Make interface smaller. Current size ${percent}%`);
    increaseButton.setAttribute("aria-label", `Make interface larger. Current size ${percent}%`);
  };

  const setScale = (nextScale: number) => {
    scale = clampScale(nextScale);
    localStorage.setItem(STORAGE_KEY, String(scale));
    updateControls();
    void applyScale(scale);
  };

  decreaseButton.addEventListener("click", () => setScale(scale - SCALE_STEP));
  increaseButton.addEventListener("click", () => setScale(scale + SCALE_STEP));

  updateControls();
  void applyScale(scale);
}
