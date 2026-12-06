import { describe, expect, it, vi } from "vitest";
import { AppNavigation, type AppView, type LibraryView } from "./app-navigation";
import type { EngineState } from "./engine";
import { GraphStartup } from "./graph-startup";

const VIEWS: readonly AppView[] = ["report", "paths", "graph", "library"];

describe("application navigation", () => {
  it("defaults to the model report and initializes each view only when selected", () => {
    const harness = navigationHarness("");
    harness.navigation.start();
    expect(harness.panel("report").hidden).toBe(false);
    for (const view of VIEWS.slice(1)) {
      expect(harness.panel(view).hidden).toBe(true);
      expect(harness.activated(view)).not.toHaveBeenCalled();
    }
    expect(harness.activated("report")).toHaveBeenCalledTimes(1);
    expect(harness.navigation.currentView).toBe("report");

    harness.button("graph").click();
    expect(harness.panel("graph").hidden).toBe(false);
    expect(harness.panel("report").hidden).toBe(true);
    expect(harness.activated("graph")).toHaveBeenCalledTimes(1);
    expect(harness.location.hash).toBe("#graph");

    harness.button("library").click();
    harness.button("graph").click();
    expect(harness.activated("graph")).toHaveBeenCalledTimes(2);
    expect(harness.activated("library")).toHaveBeenCalledTimes(1);
  });

  it("replaces the history entry instead of adding one while the guided tour opens tabs", () => {
    const history = { state: { model: "mvp-01" }, replaceState: vi.fn() };
    const harness = navigationHarness("", {}, history);
    harness.navigation.start();
    harness.navigation.withoutHistory(() => harness.navigation.activate("graph"));
    expect(harness.panel("graph").hidden).toBe(false);
    expect(harness.activated("graph")).toHaveBeenCalledTimes(1);
    // The entry is replaced, keeping its state; a hash assignment would add one.
    expect(history.replaceState).toHaveBeenCalledWith({ model: "mvp-01" }, "", "#graph");
    expect(harness.location.hash).toBe("");

    harness.navigation.activate("paths");
    expect(harness.location.hash).toBe("#paths");
    expect(history.replaceState).toHaveBeenCalledTimes(1);

    expect(() => harness.navigation.withoutHistory(() => {
      throw new Error("a step failed");
    })).toThrow("a step failed");
    harness.navigation.activate("library");
    expect(harness.location.hash).toBe("#library");
    expect(history.replaceState).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["#library", "records"],
    ["#weaknesses", "weaknesses"],
    ["#attack-patterns", "attack-patterns"],
    ["#requirements", "requirements"],
    ["#sdl", "sdl"],
  ] as const)("opens deep link %s inside Library", (hash, view) => {
    const harness = navigationHarness(hash);
    harness.navigation.start();
    expect(harness.panel("library").hidden).toBe(false);
    expect(harness.panel("report").hidden).toBe(true);
    expect(harness.button("library").getAttribute("aria-selected")).toBe("true");
    expect(harness.navigation.currentView).toBe("library");
    expect(harness.navigation.currentLibraryView).toBe(view);
    expect(harness.activated("library")).toHaveBeenCalledExactlyOnceWith(view);
    expect(harness.location.hash).toBe(hash);
  });

  it("starts on the graph for its hash and falls back to the report for unknown hashes", () => {
    const graph = navigationHarness("#graph");
    graph.navigation.start();
    expect(graph.panel("graph").hidden).toBe(false);

    const unknown = navigationHarness("#report-components");
    unknown.navigation.start();
    expect(unknown.panel("report").hidden).toBe(false);
  });

  it("does not reactivate when the active tab is clicked again", () => {
    const harness = navigationHarness("");
    harness.navigation.start();

    harness.button("report").click();
    harness.button("report").click();

    expect(harness.activated("report")).toHaveBeenCalledTimes(1);
  });

  it("moves focus and activates tabs with Arrow keys, Home, and End", () => {
    const harness = navigationHarness("");
    harness.navigation.start();

    harness.button("report").keydown("ArrowRight");
    expect(harness.button("paths").focused).toBe(true);
    expect(harness.button("paths").getAttribute("aria-selected")).toBe("true");
    expect(harness.button("paths").tabIndex).toBe(0);
    expect(harness.button("report").tabIndex).toBe(-1);
    expect(harness.panel("paths").hidden).toBe(false);

    harness.button("paths").keydown("End");
    expect(harness.button("library").focused).toBe(true);
    expect(harness.panel("library").hidden).toBe(false);

    harness.button("library").keydown("ArrowRight");
    expect(harness.button("report").focused).toBe(true);
    expect(harness.panel("report").hidden).toBe(false);

    harness.button("report").keydown("ArrowLeft");
    expect(harness.button("library").focused).toBe(true);
    harness.button("library").keydown("Home");
    expect(harness.button("report").focused).toBe(true);
    expect(harness.panel("report").hidden).toBe(false);
  });

  it("updates history on Library switches and restores the correct view on Back and Forward", () => {
    const harness = navigationHarness("#library");
    harness.navigation.start();
    harness.navigation.activateLibrary("weaknesses");
    expect(harness.location.hash).toBe("#weaknesses");
    harness.navigation.activateLibrary("requirements");
    expect(harness.location.hash).toBe("#requirements");
    harness.navigation.activateLibrary("sdl");
    expect(harness.location.hash).toBe("#sdl");
    expect(harness.button("library").getAttribute("aria-selected")).toBe("true");

    harness.hashEvents.navigate("#requirements");
    harness.hashEvents.navigate("#weaknesses");
    expect(harness.navigation.currentLibraryView).toBe("weaknesses");
    harness.hashEvents.navigate("#requirements");
    harness.hashEvents.navigate("#sdl");
    harness.hashEvents.navigate("#sdl");
    expect(harness.activated("library").mock.calls.flat()).toEqual([
      "records", "weaknesses", "requirements", "sdl", "requirements", "weaknesses", "requirements", "sdl",
    ]);

    harness.button("graph").click();
    expect(harness.navigation.currentLibraryView).toBeUndefined();
    expect(harness.panel("library").hidden).toBe(true);
    harness.button("library").click();
    expect(harness.navigation.currentLibraryView).toBe("records");
    expect(harness.location.hash).toBe("#library");
  });

  it("keeps the CAPEC view's hash in history beside the CWE view", () => {
    const harness = navigationHarness("#weaknesses");
    harness.navigation.start();
    harness.navigation.activateLibrary("attack-patterns");
    expect(harness.location.hash).toBe("#attack-patterns");
    expect(harness.navigation.currentLibraryView).toBe("attack-patterns");
    expect(harness.navigation.hasDestination("#attack-patterns")).toBe(true);

    harness.hashEvents.navigate("#weaknesses");
    harness.hashEvents.navigate("#attack-patterns");
    harness.hashEvents.navigate("#attack-patterns");
    expect(harness.activated("library").mock.calls.flat()).toEqual([
      "weaknesses", "attack-patterns", "weaknesses", "attack-patterns",
    ]);
  });

  it("starts the graph only once and resizes it across repeated view switches", async () => {
    const start = vi.fn(async () => undefined);
    const resize = vi.fn();
    const startup = new GraphStartup({ start, onWaiting: vi.fn(), onFailure: vi.fn() }, false);
    const harness = navigationHarness("", {
      graph: () => {
        if (startup.started) resize();
        else void startup.startNow();
      },
    });
    harness.navigation.start();

    harness.button("graph").click();
    await settle();
    harness.button("library").click();
    harness.button("graph").click();
    harness.navigation.activateLibrary("sdl");
    harness.button("graph").click();

    expect(start).toHaveBeenCalledTimes(1);
    expect(resize).toHaveBeenCalledTimes(2);
  });

  it("starts a visible graph when the engine recovers after startup", async () => {
    const start = vi.fn(async () => undefined);
    const startup = new GraphStartup({ start, onWaiting: vi.fn(), onFailure: vi.fn() });
    let engineState: EngineState = { kind: "unreachable", error: "connection refused" };
    const harness = navigationHarness("", {
      graph: () => void startup.engineStateChanged(engineState),
    });
    harness.navigation.start();
    harness.button("graph").click();
    await settle();
    expect(start).not.toHaveBeenCalled();
    engineState = { kind: "connected", health: { status: "ok", engine: "tmodel", version: "0.1.0" } };
    await startup.engineStateChanged(engineState);
    expect(start).toHaveBeenCalledTimes(1);
    expect(startup.started).toBe(true);
  });
});

function navigationHarness(
  initialHash: string,
  overrides: Partial<Record<AppView, () => void>> = {},
  history?: Pick<History, "replaceState" | "state">,
) {
  const buttons: FakeButton[] = [];
  const entries = VIEWS.map((view, index) => {
    const button = new FakeButton(buttons);
    buttons.push(button);
    return {
      view,
      button,
      panel: { hidden: index !== 0 } as HTMLElement,
      spy: vi.fn(),
    };
  });
  const location = { hash: initialHash };
  const hashEvents = new FakeHashEvents(location);
  const navigation = new AppNavigation(entries.map((entry) => ({
    view: entry.view,
    button: entry.button as unknown as HTMLButtonElement,
    panel: entry.panel,
    activated: (libraryView: LibraryView) => {
      entry.spy(libraryView);
      overrides[entry.view]?.();
    },
  })), location as Location, hashEvents, history);
  const find = (view: AppView) => entries.find((entry) => entry.view === view) as (typeof entries)[number];
  return {
    navigation,
    button: (view: AppView) => find(view).button,
    panel: (view: AppView) => find(view).panel,
    activated: (view: AppView) => find(view).spy,
    location,
    hashEvents,
  };
}

class FakeButton {
  tabIndex = 0;
  focused = false;
  private readonly attributes = new Map<string, string>();
  private readonly listeners = new Map<string, Array<(event: Event) => void>>();

  constructor(private readonly group: readonly FakeButton[]) {}

  addEventListener(type: string, listener: EventListenerOrEventListenerObject): void {
    const callbacks = this.listeners.get(type) ?? [];
    callbacks.push((event) => typeof listener === "function"
      ? listener(event)
      : listener.handleEvent(event));
    this.listeners.set(type, callbacks);
  }

  click(): void {
    this.dispatch(new Event("click"));
  }

  keydown(key: string): void {
    const event = new Event("keydown", { cancelable: true });
    Object.defineProperty(event, "key", { value: key });
    this.dispatch(event);
  }

  focus(): void {
    for (const button of this.group) button.focused = false;
    this.focused = true;
  }

  setAttribute(name: string, value: string): void {
    this.attributes.set(name, value);
  }

  getAttribute(name: string): string | null {
    return this.attributes.get(name) ?? null;
  }

  private dispatch(event: Event): void {
    for (const listener of this.listeners.get(event.type) ?? []) listener(event);
  }
}

class FakeHashEvents extends EventTarget {
  constructor(private readonly location: { hash: string }) {
    super();
  }

  navigate(hash: string): void {
    this.location.hash = hash;
    this.dispatchEvent(new Event("hashchange"));
  }
}

async function settle(): Promise<void> {
  await Promise.resolve();
  await Promise.resolve();
}
