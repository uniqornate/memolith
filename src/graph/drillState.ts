export type DrillLevel =
  | { kind: "root" }
  | { kind: "wing"; wing: string }
  | { kind: "room"; wing: string; room: string };

export class DrillState {
  private stack: DrillLevel[] = [{ kind: "root" }];

  current(): DrillLevel {
    return this.stack[this.stack.length - 1];
  }

  pushWing(wing: string) {
    this.stack.push({ kind: "wing", wing });
  }

  pushRoom(wing: string, room: string) {
    this.stack.push({ kind: "room", wing, room });
  }

  canGoBack(): boolean {
    return this.stack.length > 1;
  }

  back(): DrillLevel {
    if (this.canGoBack()) this.stack.pop();
    return this.current();
  }

  breadcrumb(): string {
    return this.stack
      .map((level) => {
        if (level.kind === "root") return "all";
        if (level.kind === "wing") return level.wing;
        return `${level.wing} / ${level.room}`;
      })
      .join(" > ");
  }
}
