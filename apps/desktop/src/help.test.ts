import { describe, expect, it, vi } from "vitest";
import { FakeDocument, FakeElement } from "./fake-dom.test-support";
import { GuidedTour, placeBubble, TOUR_OFFER_KEY, TourOffer, type TourPart, type TourStep } from "./guided-tour";
import { installHelp, tourParts, tourPlace } from "./help";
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

  constructor() {
    super();
    // Like a real page, the body is on screen: only the tour's own rules keep focus off it.
    Object.assign(this.body, {
      getBoundingClientRect: () => ({ top: 0, left: 0, width: 1280, height: 800, right: 1280, bottom: 800 }),
      getClientRects: () => [{}],
    });
  }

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

/** The window: its size, frames, and its events, such as the browser's Back (popstate). */
const view = () => {
  const listeners = new Map<string, Set<() => void>>();
  return {
    innerWidth: 1280,
    innerHeight: 800,
    /** The address: a browser updates its hash before it fires popstate. */
    location: { hash: "" },
    addEventListener: vi.fn((type: string, listener: () => void) => {
      if (!listeners.has(type)) listeners.set(type, new Set());
      listeners.get(type)!.add(listener);
    }),
    removeEventListener: vi.fn((type: string, listener: () => void) => {
      listeners.get(type)?.delete(listener);
    }),
    requestAnimationFrame: vi.fn(() => 1),
    cancelAnimationFrame: vi.fn(),
    fire(type: string) {
      for (const listener of [...(listeners.get(type) ?? [])]) listener();
    },
    listening(type: string) {
      return listeners.get(type)?.size ?? 0;
    },
  };
};

function tour(doc: TourDocument, options = {}) {
  const win = view();
  const guided = new GuidedTour(doc.as<Document>(), win as unknown as Window, options);
  const layer = guided.element as unknown as TourElement;
  const find = (className: string) => layer.all().find((element) => element.classList.contains(className)) as TourElement;
  return {
    guided,
    win,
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

/** A tour with one part. */
const one = (...steps: TourStep[]): TourPart[] => [{ steps }];

/** Navigation that notes whether each page opened without adding a history entry. */
function recordingNavigation() {
  let quiet = 0;
  const opened: string[] = [];
  return {
    opened,
    get quiet() {
      return quiet > 0;
    },
    activate: (view: AppView) => {
      opened.push(quiet > 0 ? `${view}, quietly` : view);
    },
    withoutHistory: (change: () => void) => {
      quiet += 1;
      try {
        change();
      } finally {
        quiet -= 1;
      }
    },
  };
}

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

    expect(t.guided.start(one(
      step(() => first, "First"),
      step(() => null, "Missing"),
      step(() => hidden, "Hidden option"),
      step(() => last, "Last"),
    ))).toBe(true);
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

  it("carries on in the next part once a step leaves its screen, with its own count and Back", () => {
    const doc = new TourDocument();
    const homeScreen = doc.target("home-screen");
    const importAction = doc.target("import-action");
    const start = doc.target("start");
    homeScreen.append(importAction, start);
    // Like the workspace while the home screen shows: in the page, but hidden.
    const workspace = doc.target("workspace");
    workspace.hidden = true;
    const panel = doc.target("panel");
    const closedParent = doc.target("closed-parent");
    closedParent.hidden = true;
    const closed = doc.target("closed");
    closedParent.append(closed);
    const tab = doc.target("tab");
    workspace.append(panel, closedParent, tab);
    const opened: string[] = [];
    const t = tour(doc);
    t.guided.start([
      {
        label: "Home screen",
        screen: () => homeScreen as unknown as HTMLElement,
        steps: [
          step(() => importAction, "Import"),
          step(() => start, "Home", {
            nextLabel: "Open the examples",
            leave: () => {
              opened.push("left home");
              homeScreen.remove();
              workspace.hidden = false;
            },
          }),
        ],
      },
      {
        label: "Examples",
        screen: () => workspace as unknown as HTMLElement,
        steps: [
          step(() => panel, "Panel"),
          step(() => closed, "Never opens", { prepare: () => opened.push("tried") }),
          step(() => tab, "Tab", { prepare: () => opened.push("tab") }),
        ],
      },
    ]);
    expect(t.count()).toBe("Home screen · 1 of 2");
    expect(t.back().disabled).toBe(true);
    t.next().click();
    expect(t.count()).toBe("Home screen · 2 of 2");
    expect(t.next().textContent).toBe("Open the examples");
    expect(t.bubble().text).toContain("Step 2 of 2, Home screen: Home. Home explained.");

    t.next().click();
    expect(opened).toEqual(["left home"]);
    expect(t.title()).toBe("Panel");
    // A new part: its count starts again, and Back stays within it, since the home screen has closed.
    expect(t.count()).toBe("Examples · 1 of 3");
    expect(t.back().disabled).toBe(true);
    t.next().click();
    expect(opened).toEqual(["left home", "tried", "tab"]);
    expect(t.title()).toBe("Tab");
    expect(t.count()).toBe("Examples · 3 of 3");
    expect(t.next().textContent).toBe("Done");
    t.back().click();
    expect(t.title()).toBe("Panel");
  });

  it("starts no part whose screen is not on view, so no step opens a page behind another screen", () => {
    const doc = new TourDocument();
    const homeScreen = doc.target("home-screen");
    const start = doc.target("start");
    homeScreen.append(start);
    const workspace = doc.target("workspace");
    workspace.hidden = true;
    const tab = doc.target("tab");
    workspace.append(tab);
    const opened: string[] = [];
    const parts = (): TourPart[] => [
      { label: "Home screen", screen: () => homeScreen as unknown as HTMLElement, steps: [step(() => start, "Home", { leave: () => opened.push("left") })] },
      { label: "Examples", screen: () => workspace as unknown as HTMLElement, steps: [step(() => tab, "Tab", { prepare: () => opened.push("opened a tab") })] },
    ];
    const t = tour(doc);
    // Another screen, such as an import, covers both: nothing starts and nothing opens.
    homeScreen.hidden = true;
    expect(t.guided.start(parts())).toBe(false);
    expect(opened).toEqual([]);
    expect(t.layer.hidden).toBe(true);
    // A Next that does not leave the home screen ends the tour without opening the examples' pages.
    homeScreen.hidden = false;
    expect(t.guided.start(parts())).toBe(true);
    t.next().click();
    expect(opened).toEqual(["left"]);
    expect(t.guided.isOpen).toBe(false);
  });

  it("ends on Escape or the close button, keeps Tab inside the bubble and restores focus to a fallback", () => {
    const doc = new TourDocument();
    const starter = doc.target("starter");
    starter.focus();
    const fallback = doc.target("fallback");
    const a = doc.target("a");
    const b = doc.target("b");
    const t = tour(doc, { fallbackFocus: () => [fallback] });
    t.guided.start(one(step(() => a, "A"), step(() => b, "B")));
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
    t.guided.start(one(step(() => a, "A")));
    t.close().click();
    expect(t.guided.isOpen).toBe(false);
    expect(doc.activeElement).toBe(starter);
    expect(doc.key("Escape")).toBe(false);
  });

  it("gives focus back to the control that started it, even when clicking it gave it no focus, as in WebKit", () => {
    const doc = new TourDocument();
    const starter = doc.target("starter");
    const a = doc.target("a");
    // WebKit leaves focus on the page when the user clicks a button.
    doc.body.focus();
    const t = tour(doc);
    t.guided.start(one(step(() => a, "A")), { returnFocus: starter.as() });
    expect(doc.key("Escape")).toBe(true);
    expect(doc.activeElement).toBe(starter);
  });

  it("never leaves focus on the page: it tries each fallback until one takes focus", () => {
    const doc = new TourDocument();
    const a = doc.target("a");
    const gone = doc.target("gone");
    gone.remove();
    // On screen, but focusing it does nothing, like an element that cannot take focus.
    const refuses = doc.target("refuses");
    refuses.focus = () => {};
    const takes = doc.target("takes");
    doc.body.focus();
    const t = tour(doc, { fallbackFocus: () => [gone, null, refuses, takes] });
    t.guided.start(one(step(() => a, "A")));
    t.close().click();
    expect(doc.activeElement).toBe(takes);
  });

  it("ends when Back or Forward changes the page, after the app has switched, and gives focus to the new page", () => {
    const doc = new TourDocument();
    const left = doc.target("paths-tab");
    const reached = doc.target("report-tab");
    let selected = left;
    const a = doc.target("a");
    const ended = vi.fn();
    const t = tour(doc, { ended, fallbackFocus: () => [selected] });
    // Like the app: it changes pages on hashchange, with a listener added at start-up, before the tour's.
    t.win.addEventListener("hashchange", () => {
      selected = reached;
    });
    t.win.location.hash = "#paths";
    t.guided.start(one(step(() => a, "A")));
    // popstate comes first: the address already has the new hash, but the app
    // has changed nothing yet, so it is not the tour's cue.
    t.win.location.hash = "#report";
    t.win.fire("popstate");
    expect(t.guided.isOpen).toBe(true);
    t.win.fire("hashchange");
    expect(t.guided.isOpen).toBe(false);
    expect(t.layer.hidden).toBe(true);
    expect(doc.activeElement).toBe(reached);
    expect(ended).toHaveBeenCalledTimes(1);
    // Only the app's own listener is left.
    expect(t.win.listening("hashchange")).toBe(1);
    expect(t.win.listening("popstate")).toBe(0);
  });

  it("ends when Back or Forward reaches an entry with the same hash, which fires popstate and no hashchange", () => {
    const doc = new TourDocument();
    const selected = doc.target("paths-tab");
    const a = doc.target("a");
    const ended = vi.fn();
    const t = tour(doc, { ended, fallbackFocus: () => [selected] });
    // Started from Help, the tour opens Attack paths in place of Help's entry,
    // so that entry now has the hash of the entry before it.
    t.win.location.hash = "#help";
    t.guided.start(one(step(() => a, "A", { prepare: () => { t.win.location.hash = "#paths"; } })));
    expect(t.guided.isOpen).toBe(true);
    // Back to that entry: the hash stays #paths, so the browser fires popstate alone.
    t.win.fire("popstate");
    expect(t.guided.isOpen).toBe(false);
    expect(t.layer.hidden).toBe(true);
    expect(doc.activeElement).toBe(selected);
    expect(ended).toHaveBeenCalledTimes(1);
    expect(t.win.listening("popstate")).toBe(0);
    expect(t.win.listening("hashchange")).toBe(0);
  });

  it("remembers the hash at each step, so the same-hash Back still ends it after a later step opens a page", () => {
    const doc = new TourDocument();
    const selected = doc.target("paths-tab");
    const a = doc.target("a");
    const b = doc.target("b");
    const ended = vi.fn();
    const t = tour(doc, { ended, fallbackFocus: () => [selected] });
    // The first step stays on Help; only the second opens Attack paths.
    t.win.location.hash = "#help";
    t.guided.start(one(
      step(() => a, "A"),
      step(() => b, "B", { prepare: () => { t.win.location.hash = "#paths"; } }),
    ));
    t.next().click();
    expect(t.title()).toBe("B");
    // Back to Help's entry, which now reads #paths: popstate alone.
    t.win.fire("popstate");
    expect(t.guided.isOpen).toBe(false);
    expect(doc.activeElement).toBe(selected);
    expect(ended).toHaveBeenCalledTimes(1);
    expect(t.win.listening("popstate")).toBe(0);
  });

  it("shows nothing when no step can show", () => {
    const doc = new TourDocument();
    const gone = doc.target("gone");
    gone.remove();
    const t = tour(doc);
    expect(t.guided.start(one(step(() => gone, "Gone"), step(() => null, "Missing")))).toBe(false);
    expect(t.layer.hidden).toBe(true);
    expect(doc.listening("keydown")).toBe(0);
    expect(t.win.listening("hashchange")).toBe(0);
    expect(t.win.listening("popstate")).toBe(0);
  });

  it("ignores clicks outside the bubble without moving focus", () => {
    const doc = new TourDocument();
    const a = doc.target("a");
    const t = tour(doc);
    t.guided.start(one(step(() => a, "A")));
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

  it("steps aside while a screen the tour does not cover is on view, and comes back until answered", () => {
    const store = storage();
    const offer = new TourOffer(new FakeDocument().as(), store, () => false);
    offer.showIfNew();
    buttons(offer)[1].click();
    expect((offer.element as unknown as FakeElement).text).toContain("The tour starts from the home screen");
    offer.setAvailable(false);
    expect(offer.element.hidden).toBe(true);
    expect((offer.element as unknown as FakeElement).text).not.toContain("The tour starts from the home screen");
    offer.setAvailable(true);
    expect(offer.element.hidden).toBe(false);
    buttons(offer)[0].click();
    offer.setAvailable(false);
    offer.setAvailable(true);
    expect(offer.element.hidden).toBe(true);
    const later = new TourOffer(new FakeDocument().as(), store, () => true);
    later.setAvailable(true);
    expect(later.showIfNew()).toBe(false);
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
    return { doc, elements, add, lookup, navigation: recordingNavigation() };
  }

  it("knows whether it starts on the home screen, in the examples or in a project, and when it cannot start", () => {
    const { doc, add, lookup } = page();
    const workspace = doc.target("workspace");
    expect(tourPlace(lookup, workspace.as())).toBe("workspace");
    const welcome = add("#welcome");
    expect(tourPlace(lookup, workspace.as())).toBe("home");
    // Import New Product hides the home screen and shows its own.
    const importScreen = doc.target("import-screen");
    welcome.hidden = true;
    expect(tourPlace(lookup, workspace.as(), [importScreen.as()])).toBeUndefined();
    importScreen.hidden = true;
    workspace.hidden = true;
    expect(tourPlace(lookup, workspace.as(), [importScreen.as()])).toBeUndefined();
    workspace.hidden = false;
    workspace.classList.add("is-project");
    expect(tourPlace(lookup, workspace.as(), [importScreen.as()])).toBe("project");
  });

  it("tours the home screen, then the examples as a second part, opening pages without adding history", () => {
    const { doc, add, lookup, navigation } = page();
    const welcome = add("#welcome");
    const exploreExamples = add('[data-home-action="examples"]');
    const workspace = doc.target("workspace");
    const clicks: string[] = [];
    exploreExamples.addEventListener("click", () => clicks.push(navigation.quiet ? "explore examples, quietly" : "explore examples"));
    const parts = tourParts("home", lookup, navigation, workspace.as());
    expect(parts.map((part) => part.label)).toEqual(["Home screen", "Examples"]);
    expect(parts[0].screen?.()).toBe(welcome);
    expect(parts[1].screen?.()).toBe(workspace);
    expect(parts.map((part) => part.steps.map((candidate) => candidate.title))).toEqual([
      ["Import your product", "Open a threat model file", "Open a project", "Explore Example Models"],
      ["Choose a model", "Engine status", "Open your own work", "Model report", "Attack paths", "Explore graph", "Library", "Help"],
    ]);
    expect(parts[0].steps[1].body).toContain("read-only mode. Choose Start a project from this file to create an editable project.");
    const leaving = parts[0].steps[3];
    expect(leaving.target()).toBe(exploreExamples);
    expect(leaving.nextLabel).toBe("Open the examples");
    expect(leaving.body).toContain("Choose Open the examples to continue the tour in the example workspace.");
    leaving.leave?.(exploreExamples.as());
    expect(clicks).toEqual(["explore examples, quietly"]);
    for (const candidate of parts[1].steps.slice(3)) candidate.prepare?.(add("#x").as());
    expect(navigation.opened).toEqual(["report", "paths", "graph", "library", "help"].map((view) => `${view}, quietly`));
    expect(parts[0].steps[0].body).toContain("a starter model, with no attack paths yet, and saves it as a project in a new or empty folder");
    const examples = tourParts("workspace", lookup, navigation, workspace.as());
    expect(examples.map((part) => [part.label, part.steps[0].title])).toEqual([[undefined, "Choose a model"]]);
    expect(examples[0].screen?.()).toBe(workspace);
  });

  it("shows a project's bar and pages, opening Attack Paths before the AI button, without adding history", () => {
    const { doc, add, lookup, navigation } = page();
    const clicks: string[] = [];
    for (const name of ["report", "paths", "graph", "risk", "review", "help"]) {
      add(`.project-navigation [data-project-page="${name}"]`)
        .addEventListener("click", () => clicks.push(navigation.quiet ? name : `${name} (adds history)`));
    }
    const parts = tourParts("project", lookup, navigation, doc.target("workspace").as());
    expect(parts).toHaveLength(1);
    expect(parts[0].label).toBeUndefined();
    const steps = parts[0].steps;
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
    const body = (title: string) => steps.find((candidate) => candidate.title === title)?.body;
    expect(body("Suggest Attack Paths")).toContain("nothing counts as reviewed until a person accepts it in Review & Edit");
    expect(body("Suggest Attack Paths")).toContain("from the vulnerabilities it records");
    expect(body("Suggest Attack Paths")).toContain("an imported model, which has none at first, gets its first ones, as long as the import included a scan");
    expect(body("Risk Score")).toContain("1 to 5 for each kind of damage, looked up from the feasibility and impact ratings people entered");
    expect(body("Review & Edit")).toContain("rate how feasible each route is and rate how bad the damage would be");
  });
});

describe("help page wiring", () => {
  /** The Help page's parts and an import screen, with Help installed; watchers stand in for the browser's. */
  function helpPage(preview = false) {
    const doc = new TourDocument();
    const elements = new Map<string, TourElement>();
    const workspace = doc.target("workspace");
    const startButton = doc.target("help-start-tour");
    const previewNote = doc.createElement("p");
    const importScreen = doc.target("import-screen");
    importScreen.hidden = true;
    const store = new Map<string, string>();
    const watchers = new Map<unknown, () => void>();
    const navigation = recordingNavigation();
    const root = Object.assign(doc, {
      defaultView: view(),
      getElementById: (id: string) => elements.get(`#${id}`) ?? null,
      querySelector: (selector: string) => elements.get(selector) ?? null,
    });
    const help = installHelp({
      documentRoot: root.as<Document>(),
      navigation,
      workspace: workspace.as(),
      startButton: startButton.as(),
      previewNote: previewNote.as(),
      preview,
      storage: { getItem: (key) => store.get(key) ?? null, setItem: (key, value) => { store.set(key, value); } },
      otherScreens: [importScreen.as()],
      watchHidden: (element, changed) => { watchers.set(element, changed); },
    });
    /** Shows or hides a screen as the app does, and lets the page's watcher know. */
    const setHidden = (element: TourElement, hidden: boolean) => {
      element.hidden = hidden;
      watchers.get(element)?.();
    };
    const layer = help.tour.element as unknown as TourElement;
    const part = (className: string) => layer.all().find((element) => element.classList.contains(className)) as TourElement;
    return { doc, elements, workspace, startButton, previewNote, importScreen, navigation, help, watchers, setHidden, part };
  }

  it("wires the Help page's button, the preview note and the first-run offer", () => {
    const { doc, elements, startButton, previewNote, navigation, help } = helpPage(true);
    expect(previewNote.hidden).toBe(false);
    expect(help.offer.element.hidden).toBe(false);
    expect(doc.body.children).toContain(help.offer.element as unknown as FakeElement);
    expect(doc.body.children).toContain(help.tour.element as unknown as FakeElement);
    startButton.click();
    expect(help.tour.isOpen).toBe(false);
    elements.set("#help-tab", doc.target("help-tab"));
    startButton.click();
    expect(help.tour.isOpen).toBe(true);
    expect(help.tour.currentTitle).toBe("Help");
    expect(navigation.opened).toEqual(["help, quietly"]);
  });

  it("does not start, or open any page, while Import New Product shows, and hides the offer until the user is back", () => {
    const { doc, elements, workspace, startButton, importScreen, navigation, help, watchers, setHidden } = helpPage();
    elements.set("#help-tab", doc.target("help-tab"));
    expect([...watchers.keys()]).toEqual([importScreen, workspace]);
    expect(help.offer.element.hidden).toBe(false);
    setHidden(importScreen, false);
    expect(help.offer.element.hidden).toBe(true);
    expect(help.startTour()).toBe(false);
    startButton.click();
    expect(help.tour.isOpen).toBe(false);
    expect(navigation.opened).toEqual([]);
    // Back from the import: the offer shows again, and the tour can start.
    setHidden(importScreen, true);
    expect(help.offer.element.hidden).toBe(false);
    expect(help.startTour()).toBe(true);
    expect(navigation.opened).toEqual(["help, quietly"]);
  });

  it("tours the home screen, then carries on in the examples as a second part with its own count", () => {
    const { doc, elements, workspace, help, part } = helpPage();
    const welcome = doc.target("welcome", { top: 0, left: 0, width: 1280, height: 800 });
    elements.set("#welcome", welcome);
    for (const action of ["import", "threat-model", "project"]) {
      const button = doc.target(`home-${action}`);
      welcome.append(button);
      elements.set(`[data-home-action="${action}"]`, button);
    }
    const exploreExamples = doc.target("home-examples");
    welcome.append(exploreExamples);
    elements.set('[data-home-action="examples"]', exploreExamples);
    workspace.hidden = true;
    for (const id of ["model-select", "help-tab"]) {
      const target = doc.target(id);
      workspace.append(target);
      elements.set(`#${id}`, target);
    }
    exploreExamples.addEventListener("click", () => {
      welcome.remove();
      workspace.hidden = false;
    });
    const offer = help.offer.element as unknown as TourElement;
    expect(offer.hidden).toBe(false);
    offer.all().find((element) => element.textContent === "Take the tour")?.click();
    expect(help.tour.isOpen).toBe(true);
    expect(offer.hidden).toBe(true);
    expect(part("tour-count").textContent).toBe("Home screen · 1 of 4");
    for (let step = 0; step < 3; step += 1) part("tour-next").click();
    expect(help.tour.currentTitle).toBe("Explore Example Models");
    part("tour-next").click();
    expect(help.tour.currentTitle).toBe("Choose a model");
    expect(part("tour-count").textContent).toBe("Examples · 1 of 2");
    expect(part("tour-back").disabled).toBe(true);
    part("tour-next").click();
    expect(part("tour-count").textContent).toBe("Examples · 2 of 2");
    expect(part("tour-back").disabled).toBe(false);
  });

  it("gives focus back to the Help page's button after the tour, though clicking it gave it no focus, as in WebKit", () => {
    const { doc, elements, workspace, startButton, help } = helpPage();
    elements.set("#help-tab", doc.target("help-tab"));
    // WebKit leaves focus on the nearest container that can take it, such as the workspace, or on the page.
    for (const holder of [workspace, doc.body]) {
      holder.focus();
      startButton.click();
      expect(help.tour.isOpen).toBe(true);
      expect(doc.key("Escape")).toBe(true);
      expect(doc.activeElement).toBe(startButton);
    }
  });
});
