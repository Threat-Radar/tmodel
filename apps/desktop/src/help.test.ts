import { describe, expect, it, vi } from "vitest";
import { FakeDocument, FakeElement } from "./fake-dom.test-support";
import { GuidedTour, placeBubble, TOUR_OFFER_KEY, TourOffer, type TourStep } from "./guided-tour";
import { installHelp, tourPlace, tourSteps } from "./help";
import type { AppView } from "./app-navigation";

// The shared fakes stay as they are; the tour also needs sizes, styles and
// document-level key events, so it gets its own small extension of them.
class TourElement extends FakeElement {
  title = "";
  box = { top: 0, left: 0, width: 0, height: 0 };
  readonly style: Record<string, string> & { setProperty(name: string, value: string): void } = Object.assign(
    {} as Record<string, string>,
    { setProperty(this: Record<string, string>, name: string, value: string) { this[name] = value; } },
  );
  readonly dataset: Record<string, string> = {};

  /** On screen: connected, no hidden element on the way up, and a size. */
  get shown(): boolean {
    let node: FakeElement | undefined = this;
    while (node) {
      if (node.hidden) return false;
      node = node.parent;
    }
    return this.isConnected && this.box.width > 0 && this.box.height > 0;
  }

  getBoundingClientRect() {
    return this.shown ? { ...this.box, right: this.box.left + this.box.width, bottom: this.box.top + this.box.height }
      : { top: 0, left: 0, width: 0, height: 0, right: 0, bottom: 0 };
  }

  getClientRects() {
    return this.shown ? [this.getBoundingClientRect()] : [];
  }

  contains(node: unknown): boolean {
    return node === this || this.all().includes(node as FakeElement);
  }
}

type KeyListener = (event: { key: string; shiftKey: boolean; preventDefault(): void; stopPropagation(): void }) => void;

class TourDocument extends FakeDocument {
  private readonly listeners = new Map<string, Set<KeyListener>>();

  override createElement(tagName: string): TourElement {
    return new TourElement(tagName, this);
  }

  addEventListener(type: string, listener: KeyListener): void {
    if (!this.listeners.has(type)) this.listeners.set(type, new Set());
    this.listeners.get(type)!.add(listener);
  }

  removeEventListener(type: string, listener: KeyListener): void {
    this.listeners.get(type)?.delete(listener);
  }

  /** Presses a key; true when a listener prevented its default action. */
  key(key: string, shiftKey = false): boolean {
    let prevented = false;
    for (const listener of this.listeners.get("keydown") ?? []) {
      listener({ key, shiftKey, preventDefault: () => { prevented = true; }, stopPropagation: () => {} });
    }
    return prevented;
  }

  listening(type: string): number {
    return this.listeners.get(type)?.size ?? 0;
  }

  /** A target on the page: shown at `box` unless the test hides it. */
  target(id: string, box = { top: 100, left: 200, width: 120, height: 32 }): TourElement {
    const element = this.createElement("button");
    element.id = id;
    element.box = box;
    this.body.append(element);
    return element;
  }
}

const view = () => ({
  innerWidth: 1280,
  innerHeight: 800,
  addEventListener: vi.fn(),
  removeEventListener: vi.fn(),
  requestAnimationFrame: vi.fn(() => 1),
  cancelAnimationFrame: vi.fn(),
});

function tour(doc: TourDocument, options = {}) {
  const guided = new GuidedTour(doc.as<Document>(), view() as unknown as Window, options);
  const layer = guided.element as unknown as TourElement;
  const find = (className: string) => layer.all().find((element) => element.classList.contains(className)) as TourElement;
  return {
    guided,
    layer,
    count: () => find("tour-count").textContent,
    title: () => find("tour-title").textContent,
    next: () => find("tour-next"),
    back: () => find("tour-back"),
    close: () => find("tour-close"),
    bubble: () => find("tour-bubble"),
    spotlight: () => find("tour-spotlight"),
  };
}

const step = (target: () => FakeElement | null | undefined, title: string, extra: Partial<TourStep> = {}): TourStep => ({
  target: target as unknown as TourStep["target"], title, body: `${title} explained.`, ...extra,
});

describe("bubble placement", () => {
  const viewport = { width: 1280, height: 800 };
  const bubble = { width: 320, height: 160 };

  it("goes below the target, centred on it, with the arrow on the target's middle", () => {
    const placement = placeBubble({ top: 80, left: 400, width: 200, height: 40 }, bubble, viewport);
    expect(placement).toEqual({ side: "bottom", top: 134, left: 340, arrow: 160 });
  });

  it("keeps targets in one row on the same side, whatever the bubble's height", () => {
    const card = { top: 456, left: 280, width: 240, height: 132 };
    expect(placeBubble(card, { width: 336, height: 181 }, viewport).side).toBe("top");
    expect(placeBubble(card, { width: 336, height: 243 }, viewport).side).toBe("top");
  });

  it("goes above when there is no room below, and beside when neither fits", () => {
    expect(placeBubble({ top: 700, left: 400, width: 200, height: 40 }, bubble, viewport).side).toBe("top");
    const tall = { width: 320, height: 700 };
    expect(placeBubble({ top: 300, left: 100, width: 100, height: 200 }, tall, viewport)).toMatchObject({ side: "right", left: 214 });
    expect(placeBubble({ top: 300, left: 1000, width: 200, height: 200 }, tall, viewport)).toMatchObject({ side: "left", left: 666 });
  });

  it("stays inside the window and keeps the arrow pointing at a target near the edge", () => {
    const placement = placeBubble({ top: 20, left: 1220, width: 50, height: 30 }, bubble, viewport);
    expect(placement.left).toBe(1280 - 320 - 12);
    // The arrow sits on the target's middle (1245), clear of the bubble's corner.
    expect(placement.left + placement.arrow).toBe(1245);
    expect(placement.arrow).toBeLessThanOrEqual(300);
  });

  it("falls back to the roomier side, inside the window, when nothing fits", () => {
    const huge = { width: 1200, height: 700 };
    const placement = placeBubble({ top: 500, left: 600, width: 80, height: 40 }, huge, viewport);
    expect(placement.side).toBe("top");
    expect(placement.top).toBe(12);
    expect(placement.left).toBe(40);
  });
});

describe("guided tour", () => {
  it("counts and shows only the steps it can show, then ends on Done and gives focus back", () => {
    const doc = new TourDocument();
    const starter = doc.target("starter");
    starter.focus();
    const first = doc.target("first");
    const hidden = doc.target("hidden");
    hidden.hidden = true;
    const last = doc.target("last", { top: 700, left: 600, width: 100, height: 40 });
    const ended = vi.fn();
    const t = tour(doc, { ended });

    expect(t.guided.start([
      step(() => first, "First"),
      step(() => null, "Missing"),
      step(() => hidden, "Hidden option"),
      step(() => last, "Last"),
    ])).toBe(true);
    expect(t.layer.hidden).toBe(false);
    expect(t.count()).toBe("1 of 2");
    expect(t.title()).toBe("First");
    expect(t.back().disabled).toBe(true);
    expect(t.next().textContent).toBe("Next");
    expect(doc.activeElement).toBe(t.next());
    expect(t.bubble().getAttribute("role")).toBe("dialog");
    expect(t.bubble().getAttribute("aria-modal")).toBe("true");
    expect(t.bubble().dataset.side).toBe("bottom");
    expect(t.spotlight().style.top).toBe("94px");
    expect(t.bubble().text).toContain("Step 1 of 2: First. First explained.");

    t.next().click();
    expect(t.count()).toBe("2 of 2");
    expect(t.title()).toBe("Last");
    expect(t.bubble().dataset.side).toBe("top");
    expect(t.back().disabled).toBe(false);
    expect(t.next().textContent).toBe("Done");

    t.back().click();
    expect(t.title()).toBe("First");
    t.next().click();
    t.next().click();
    expect(t.guided.isOpen).toBe(false);
    expect(t.layer.hidden).toBe(true);
    expect(doc.activeElement).toBe(starter);
    expect(ended).toHaveBeenCalledTimes(1);
    expect(doc.listening("keydown")).toBe(0);
  });

  it("prepares each step, runs a step's own Next action and skips a target that stays hidden", () => {
    const doc = new TourDocument();
    const home = doc.target("home");
    // Like the workspace while the home screen shows: in the page, inside a hidden parent.
    const workspace = doc.target("workspace");
    workspace.hidden = true;
    const panel = doc.target("panel");
    workspace.append(panel);
    const closedParent = doc.target("closed-parent");
    closedParent.hidden = true;
    const closed = doc.target("closed");
    closedParent.append(closed);
    const tab = doc.target("tab");
    const opened: string[] = [];
    const t = tour(doc);
    t.guided.start([
      step(() => home, "Home", { nextLabel: "Open the examples", leave: () => { opened.push("left home"); workspace.hidden = false; } }),
      step(() => panel, "Panel"),
      step(() => closed, "Never opens", { prepare: () => opened.push("tried") }),
      step(() => tab, "Tab", { prepare: () => opened.push("tab") }),
    ]);
    expect(t.count()).toBe("1 of 4");
    expect(t.next().textContent).toBe("Open the examples");
    t.next().click();
    expect(opened).toEqual(["left home"]);
    expect(t.title()).toBe("Panel");
    expect(t.count()).toBe("2 of 4");
    t.next().click();
    expect(opened).toEqual(["left home", "tried", "tab"]);
    expect(t.title()).toBe("Tab");
    expect(t.count()).toBe("4 of 4");
    expect(t.next().textContent).toBe("Done");
  });

  it("ends on Escape or the close button, keeps Tab inside the bubble and restores focus to a fallback", () => {
    const doc = new TourDocument();
    const starter = doc.target("starter");
    starter.focus();
    const fallback = doc.target("fallback");
    const a = doc.target("a");
    const b = doc.target("b");
    const t = tour(doc, { fallbackFocus: () => fallback });
    t.guided.start([step(() => a, "A"), step(() => b, "B")]);
    expect(doc.activeElement).toBe(t.next());
    expect(doc.key("Tab")).toBe(true);
    expect(doc.activeElement).toBe(t.close());
    expect(doc.key("Tab", true)).toBe(true);
    expect(doc.activeElement).toBe(t.next());
    starter.hidden = true;
    expect(doc.key("Escape")).toBe(true);
    expect(t.guided.isOpen).toBe(false);
    expect(doc.activeElement).toBe(fallback);

    starter.hidden = false;
    starter.focus();
    t.guided.start([step(() => a, "A")]);
    t.close().click();
    expect(t.guided.isOpen).toBe(false);
    expect(doc.activeElement).toBe(starter);
    expect(doc.key("Escape")).toBe(false);
  });

  it("shows nothing when no step can show", () => {
    const doc = new TourDocument();
    const gone = doc.target("gone");
    gone.remove();
    const t = tour(doc);
    expect(t.guided.start([step(() => gone, "Gone"), step(() => null, "Missing")])).toBe(false);
    expect(t.layer.hidden).toBe(true);
    expect(doc.listening("keydown")).toBe(0);
  });

  it("ignores clicks outside the bubble without moving focus", () => {
    const doc = new TourDocument();
    const a = doc.target("a");
    const t = tour(doc);
    t.guided.start([step(() => a, "A")]);
    const outside = { preventDefault: vi.fn() };
    const inside = { preventDefault: vi.fn() };
    for (const listener of (t.layer as unknown as { listeners: Map<string, ((event: unknown) => void)[]> }).listeners.get("mousedown") ?? []) {
      listener({ target: t.layer, ...outside });
      listener({ target: t.next(), ...inside });
    }
    expect(outside.preventDefault).toHaveBeenCalled();
    expect(inside.preventDefault).not.toHaveBeenCalled();
    expect(t.guided.isOpen).toBe(true);
  });
});

describe("tour offer", () => {
  const storage = () => {
    const values = new Map<string, string>();
    return { values, getItem: (key: string) => values.get(key) ?? null, setItem: (key: string, value: string) => { values.set(key, value); } };
  };
  const buttons = (offer: TourOffer) => (offer.element as unknown as FakeElement).all().filter((element) => element.tagName === "button");

  it("asks a new user once and remembers a no", () => {
    const store = storage();
    const take = vi.fn(() => true);
    const offer = new TourOffer(new FakeDocument().as(), store, take);
    expect(offer.showIfNew()).toBe(true);
    expect((offer.element as unknown as FakeElement).text).toContain("Want a quick tour?");
    expect(buttons(offer).map((button) => button.textContent)).toEqual(["No thanks", "Take the tour"]);
    buttons(offer)[0].click();
    expect(offer.element.hidden).toBe(true);
    expect(take).not.toHaveBeenCalled();
    expect(store.values.get(TOUR_OFFER_KEY)).toBe("declined");
    expect(new TourOffer(new FakeDocument().as(), store, take).showIfNew()).toBe(false);
  });

  it("starts the tour on yes, and stays when the tour cannot start on this screen", () => {
    const store = storage();
    let canStart = false;
    const take = vi.fn(() => canStart);
    const offer = new TourOffer(new FakeDocument().as(), store, take);
    offer.showIfNew();
    buttons(offer)[1].click();
    expect(take).toHaveBeenCalledTimes(1);
    expect(offer.element.hidden).toBe(false);
    expect((offer.element as unknown as FakeElement).text).toContain("The tour starts from the home screen or the workspace.");
    expect(store.values.has(TOUR_OFFER_KEY)).toBe(false);
    canStart = true;
    buttons(offer)[1].click();
    expect(offer.element.hidden).toBe(true);
    expect(store.values.get(TOUR_OFFER_KEY)).toBe("taken");
  });

  it("asks again next time when storage is unavailable", () => {
    const broken = { getItem: () => { throw new Error("denied"); }, setItem: () => { throw new Error("denied"); } };
    const offer = new TourOffer(new FakeDocument().as(), broken, () => true);
    expect(offer.showIfNew()).toBe(true);
    expect(() => buttons(offer)[0].click()).not.toThrow();
    expect(offer.element.hidden).toBe(true);
    expect(new TourOffer(new FakeDocument().as(), undefined, () => true).showIfNew()).toBe(true);
  });
});

describe("tour steps", () => {
  function page() {
    const doc = new TourDocument();
    const elements = new Map<string, TourElement>();
    const add = (selector: string) => {
      const element = doc.target(selector);
      elements.set(selector, element);
      return element;
    };
    const lookup = {
      getElementById: (id: string) => elements.get(`#${id}`) ?? null,
      querySelector: (selector: string) => elements.get(selector) ?? null,
    } as unknown as Pick<Document, "getElementById" | "querySelector">;
    const activated: AppView[] = [];
    return { doc, elements, add, lookup, activated, navigation: { activate: (view: AppView) => { activated.push(view); } } };
  }

  it("knows whether it starts on the home screen, in the examples or in a project", () => {
    const { add, lookup } = page();
    const workspace = new TourDocument().createElement("main");
    expect(tourPlace(lookup, workspace.as())).toBe("workspace");
    const welcome = add("#welcome");
    expect(tourPlace(lookup, workspace.as())).toBe("home");
    welcome.hidden = true;
    workspace.classList.add("is-project");
    expect(tourPlace(lookup, workspace.as())).toBe("project");
  });

  it("walks from the home screen into the examples and opens each tab it describes", () => {
    const { add, lookup, navigation, activated } = page();
    const getStarted = add("#get-started");
    const clicks: string[] = [];
    getStarted.addEventListener("click", () => clicks.push("get started"));
    const steps = tourSteps("home", lookup, navigation);
    expect(steps.map((candidate) => candidate.title)).toEqual([
      "Import your product", "Open a threat model file", "Open a project", "Look around first",
      "Choose a model", "Engine status", "Open your own work",
      "Model report", "Attack paths", "Explore graph", "Library", "Help",
    ]);
    const leaving = steps[3];
    expect(leaving.target()).toBe(getStarted);
    expect(leaving.nextLabel).toBe("Open the examples");
    leaving.leave?.(getStarted.as());
    expect(clicks).toEqual(["get started"]);
    for (const candidate of steps.slice(7)) candidate.prepare?.(add("#x").as());
    expect(activated).toEqual(["report", "paths", "graph", "library", "help"]);
    expect(tourSteps("workspace", lookup, navigation).map((candidate) => candidate.title)[0]).toBe("Choose a model");
  });

  it("shows a project's bar and pages, opening Attack Paths before the AI button", () => {
    const { add, lookup, navigation } = page();
    const clicks: string[] = [];
    for (const name of ["report", "paths", "graph", "risk", "review", "help"]) {
      add(`.project-navigation [data-project-page="${name}"]`).addEventListener("click", () => clicks.push(name));
    }
    const steps = tourSteps("project", lookup, navigation);
    expect(steps.map((candidate) => candidate.title)).toEqual([
      "Your project", "Versions", "Model Report", "Attack Paths", "Suggest Attack Paths",
      "Graph", "Risk Score", "Review & Edit", "Help",
    ]);
    for (const candidate of steps.slice(2)) {
      const target = candidate.target();
      if (target) candidate.prepare?.(target);
      else candidate.prepare?.(add(".ai-entry").as());
    }
    expect(clicks).toEqual(["report", "paths", "paths", "graph", "risk", "review", "help"]);
    expect(steps.find((candidate) => candidate.title === "Suggest Attack Paths")?.body)
      .toContain("nothing counts as reviewed until a person accepts it in Review & Edit");
  });

  it("wires the Help page's button, the preview note and the first-run offer", () => {
    const doc = new TourDocument();
    const elements = new Map<string, TourElement>();
    const workspace = doc.createElement("main");
    doc.body.append(workspace);
    const startButton = doc.createElement("button");
    const previewNote = doc.createElement("p");
    const store = new Map<string, string>();
    const root = Object.assign(doc, {
      defaultView: view(),
      getElementById: (id: string) => elements.get(`#${id}`) ?? null,
      querySelector: (selector: string) => elements.get(selector) ?? null,
    });
    const help = installHelp({
      documentRoot: root.as<Document>(),
      navigation: { activate: vi.fn() },
      workspace: workspace.as(),
      startButton: startButton.as(),
      previewNote: previewNote.as(),
      preview: true,
      storage: { getItem: (key) => store.get(key) ?? null, setItem: (key, value) => { store.set(key, value); } },
    });
    expect(previewNote.hidden).toBe(false);
    expect(help.offer.element.hidden).toBe(false);
    expect(doc.body.children).toContain(help.offer.element as unknown as FakeElement);
    expect(doc.body.children).toContain(help.tour.element as unknown as FakeElement);
    startButton.click();
    expect(help.tour.isOpen).toBe(false);
    const tab = doc.target("help-tab");
    elements.set("#help-tab", tab);
    startButton.click();
    expect(help.tour.isOpen).toBe(true);
    expect(help.tour.currentTitle).toBe("Help");
  });
});
