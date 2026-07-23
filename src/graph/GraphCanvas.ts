import { Graph } from "@cosmos.gl/graph";
import { invoke } from "@tauri-apps/api/core";
import { DrillState } from "./drillState";

export interface GraphNode {
  id: string;
  label: string;
  size: number;
  kind: "wing" | "room" | "drawer";
  meta: unknown;
}

export interface GraphEdge {
  source: string;
  target: string;
  weight: number;
}

export interface GraphData {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

const KIND_COLOR: Record<GraphNode["kind"], [number, number, number, number]> = {
  wing: [0.31, 0.78, 1.0, 1.0], // cyan
  room: [0.68, 0.42, 1.0, 1.0], // violet
  drawer: [0.42, 1.0, 0.62, 1.0], // green
};

const SPACE_SIZE = 4096;
const SPACE_CENTER = SPACE_SIZE / 2;
const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));

function sizeToRadius(size: number): number {
  return 3 + Math.log2(1 + Math.max(size, 0)) * 1.6;
}

export class GraphCanvas {
  private graph: Graph;
  private container: HTMLDivElement;
  private tooltipEl: HTMLDivElement;
  private drill = new DrillState();
  private currentNodes: GraphNode[] = [];
  private onBreadcrumbChange: (breadcrumb: string, canGoBack: boolean) => void;
  private onDrawerSelect: (label: string, sourcePath: string | null) => void;
  private autoFitTimer: number | undefined;
  private renderSequence = 0;

  constructor(
    container: HTMLDivElement,
    onBreadcrumbChange: (breadcrumb: string, canGoBack: boolean) => void,
    onDrawerSelect: (label: string, sourcePath: string | null) => void = () => {},
  ) {
    this.container = container;
    this.onBreadcrumbChange = onBreadcrumbChange;
    this.onDrawerSelect = onDrawerSelect;
    this.graph = new Graph(container, {
      backgroundColor: "#05060a",
      spaceSize: SPACE_SIZE,
      curvedLinks: true,
      linkBlending: true,
      fitViewOnInit: false,
      rescalePositions: false,
      randomSeed: "memolith",
      enableDrag: true,
      enableZoom: true,
      enableSimulationDuringZoom: false,
      simulationDecay: 2400,
      simulationFriction: 0.08,
      simulationGravity: 0.08,
      simulationCenter: 0.04,
      simulationRepulsion: 0.72,
      simulationLinkSpring: 0.72,
      simulationLinkDistance: 34,
      simulationCollision: 0.75,
      simulationCollisionPadding: 5,
      pointSizeScale: 1,
      linkWidthScale: 1,
      renderHoveredPointRing: true,
      hoveredPointRingColor: "#8ff3e4",
      focusedPointRingColor: "#ffffff",
      onPointClick: (index, _position, event) => {
        event.stopPropagation();
        this.cancelAutoFit();
        this.graph.setConfigPartial({ focusedPointIndex: index });
        this.handleClick(index);
      },
      onBackgroundClick: () => {
        this.graph.setConfigPartial({ focusedPointIndex: undefined });
        this.hideTooltip();
      },
      onMouseMove: (index, _position, event) => this.updateTooltip(index, event),
      onPointMouseOut: () => this.hideTooltip(),
      onZoomStart: (_event, userDriven) => {
        if (userDriven) this.cancelAutoFit();
      },
      onDragStart: () => this.cancelAutoFit(),
    });

    this.tooltipEl = document.createElement("div");
    this.tooltipEl.className = "graph-tooltip";
    this.tooltipEl.setAttribute("role", "tooltip");
    container.appendChild(this.tooltipEl);
  }

  async loadRoot() {
    this.drill = new DrillState();
    await this.loadCurrent();
  }

  async goBack() {
    if (!this.drill.canGoBack()) return;
    this.drill.back();
    await this.loadCurrent();
  }

  async refresh() {
    const level = this.drill.current();
    const scope = level.kind === "root" ? "all" : level.kind === "wing" ? `wing:${level.wing}` : `room:${level.wing}/${level.room}`;
    await invoke("rebuild_graph_cache", { scope });
    await this.loadCurrent();
  }

  resetView() {
    this.cancelAutoFit();
    this.hideTooltip();
    this.graph.fitView(350, 0.18, false);
  }

  private async loadCurrent() {
    const sequence = ++this.renderSequence;
    const level = this.drill.current();
    let data: GraphData;
    if (level.kind === "root") {
      data = await invoke<GraphData>("get_room_graph", { wing: null });
    } else if (level.kind === "wing") {
      data = await invoke<GraphData>("get_room_graph", { wing: level.wing });
    } else {
      data = await invoke<GraphData>("get_drawer_neighbors", { wing: level.wing, room: level.room });
    }
    await this.render(data, sequence);
    if (sequence !== this.renderSequence) return;
    this.onBreadcrumbChange(this.drill.breadcrumb(), this.drill.canGoBack());
  }

  private async render(data: GraphData, sequence: number) {
    await this.graph.ready;
    if (sequence !== this.renderSequence) return;

    this.cancelAutoFit();
    this.hideTooltip();
    this.currentNodes = data.nodes;
    const idToIndex = new Map(data.nodes.map((n, i) => [n.id, i]));

    const positions = new Float32Array(data.nodes.length * 2);
    const sizes = new Float32Array(data.nodes.length);
    const colors = new Float32Array(data.nodes.length * 4);

    data.nodes.forEach((node, i) => {
      const normalizedIndex = (i + 0.5) / Math.max(data.nodes.length, 1);
      const angle = i * GOLDEN_ANGLE + stableJitter(node.id);
      const radius = 150 + Math.sqrt(normalizedIndex) * 720;
      positions[i * 2] = SPACE_CENTER + Math.cos(angle) * radius;
      positions[i * 2 + 1] = SPACE_CENTER + Math.sin(angle) * radius;
      sizes[i] = sizeToRadius(node.size);
      const [r, g, b, a] = KIND_COLOR[node.kind] ?? [0.7, 0.7, 0.7, 1.0];
      colors[i * 4] = r;
      colors[i * 4 + 1] = g;
      colors[i * 4 + 2] = b;
      colors[i * 4 + 3] = a;
    });

    const linkPairs: number[] = [];
    const linkWidths: number[] = [];
    for (const edge of data.edges) {
      const sourceIdx = idToIndex.get(edge.source);
      const targetIdx = idToIndex.get(edge.target);
      if (sourceIdx === undefined || targetIdx === undefined) continue;
      linkPairs.push(sourceIdx, targetIdx);
      linkWidths.push(0.5 + edge.weight * 2.5);
    }

    this.graph.setPointPositions(positions);
    this.graph.setPointSizes(sizes);
    this.graph.setPointColors(colors);
    this.graph.setLinks(new Float32Array(linkPairs));
    this.graph.setLinkWidths(new Float32Array(linkWidths));
    this.graph.setConfigPartial({ focusedPointIndex: undefined });
    this.graph.render(0.72);
    this.graph.start(0.72);

    requestAnimationFrame(() => {
      if (sequence === this.renderSequence) {
        this.graph.fitView(0, 0.18, false);
      }
    });
    this.autoFitTimer = window.setTimeout(() => {
      if (sequence === this.renderSequence) {
        this.graph.fitView(320, 0.18, false);
      }
    }, 650);
  }

  private handleClick(index?: number) {
    if (index === undefined) return;
    const node = this.currentNodes[index];
    if (!node) return;

    const level = this.drill.current();
    if (node.kind === "wing") {
      this.drill.pushWing(node.id);
      this.loadCurrent();
    } else if (node.kind === "room" && level.kind === "wing") {
      this.drill.pushRoom(level.wing, node.id);
      this.loadCurrent();
    } else if (node.kind === "drawer") {
      const sourcePath = (node.meta as { source_path?: string } | undefined)?.source_path ?? null;
      this.onDrawerSelect(node.label, sourcePath);
    }
  }

  private updateTooltip(index: number | undefined, event: MouseEvent) {
    if (index === undefined) {
      this.hideTooltip();
      return;
    }

    const node = this.currentNodes[index];
    if (!node) {
      this.hideTooltip();
      return;
    }

    const kind = node.kind === "wing" ? "Collection" : node.kind === "room" ? "Room" : "Conversation";
    this.tooltipEl.replaceChildren();
    const title = document.createElement("strong");
    title.textContent = node.label;
    const meta = document.createElement("span");
    meta.textContent = `${kind} · ${formatNodeSize(node.size)}`;
    this.tooltipEl.append(title, meta);

    const bounds = this.container.getBoundingClientRect();
    const maxLeft = Math.max(8, bounds.width - 230);
    const maxTop = Math.max(8, bounds.height - 70);
    const left = Math.min(maxLeft, Math.max(8, event.clientX - bounds.left + 14));
    const top = Math.min(maxTop, Math.max(8, event.clientY - bounds.top + 14));
    this.tooltipEl.style.transform = `translate(${left}px, ${top}px)`;
    this.tooltipEl.classList.add("visible");
  }

  private hideTooltip() {
    this.tooltipEl?.classList.remove("visible");
  }

  private cancelAutoFit() {
    window.clearTimeout(this.autoFitTimer);
    this.autoFitTimer = undefined;
  }
}

function stableJitter(value: string): number {
  let hash = 2166136261;
  for (let i = 0; i < value.length; i += 1) {
    hash ^= value.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  return ((hash >>> 0) / 0xffffffff - 0.5) * 0.4;
}

function formatNodeSize(size: number): string {
  const rounded = Math.max(0, Math.round(size));
  return `${rounded.toLocaleString()} ${rounded === 1 ? "memory" : "memories"}`;
}
