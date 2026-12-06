// In-app help: a guided tour and the first-run offer to take it.
//
// Each tour step is a small bubble whose arrow points at one part of the
// screen, with Back, Next and a button that ends the tour. While the tour
// runs, the rest of the window is dimmed, clicks outside the bubble do
// nothing and keyboard focus stays in the bubble; Escape ends it, and so does
// the browser's Back or Forward. A step whose element is missing or hidden is
// skipped, so one list of steps can cover the example workspace and an open
// project. A tour can have parts on different screens, such as the home
// screen and then the examples, each with its own count.
//
// The offer is a small card in the corner that asks once whether the user
// wants the tour, and remembers the answer. The Help page can start the tour
// again at any time.

export interface Box {
  top: number;
  left: number;
  width: number;
  height: number;
}

export interface Size {
  width: number;
  height: number;
}

export type BubbleSide = "top" | "bottom" | "left" | "right";

export interface BubblePlacement {
  /** The side of the target the bubble sits on; its arrow points back at the target. */
  side: BubbleSide;
  top: number;
  left: number;
  /** Where the arrow sits along the bubble's edge, in pixels from that edge's start. */
  arrow: number;
}

/** Room for the arrow between the target and the bubble. */
const GAP = 14;
/** The closest the bubble comes to the window's edge. */
const EDGE = 12;
/** Keeps the arrow clear of the bubble's rounded corners. */
const ARROW_INSET = 20;
/** Space between the target and the ring drawn around it. */
const RING = 6;
/** How long the bubble follows its target after a step changes, while the layout settles. */
const SETTLE_MS = 700;

const clamp = (value: number, min: number, max: number) => Math.min(Math.max(value, min), Math.max(min, max));

/**
 * Where a bubble of `bubble` size goes beside `target` in a window of
 * `viewport` size: below or above the target, on whichever has more room,
 * when it fits there; else to the right or left, again on the roomier side.
 * Choosing by room keeps the bubble on the same side for targets in a row,
 * whatever each step's text length. When no side fits, it goes on the
 * roomier of below and above. The bubble always stays inside the window.
 */
export function placeBubble(target: Box, bubble: Size, viewport: Size): BubblePlacement {
  const room: Record<BubbleSide, number> = {
    bottom: viewport.height - target.top - target.height,
    top: target.top,
    right: viewport.width - target.left - target.width,
    left: target.left,
  };
  const needs = (side: BubbleSide) => (side === "top" || side === "bottom" ? bubble.height : bubble.width) + GAP + EDGE;
  const vertical: BubbleSide[] = room.bottom >= room.top ? ["bottom", "top"] : ["top", "bottom"];
  const horizontal: BubbleSide[] = room.right >= room.left ? ["right", "left"] : ["left", "right"];
  const side = [...vertical, ...horizontal].find((candidate) => room[candidate] >= needs(candidate)) ?? vertical[0];
  const middleX = target.left + target.width / 2;
  const middleY = target.top + target.height / 2;
  if (side === "top" || side === "bottom") {
    const left = clamp(middleX - bubble.width / 2, EDGE, viewport.width - bubble.width - EDGE);
    const top = clamp(
      side === "bottom" ? target.top + target.height + GAP : target.top - GAP - bubble.height,
      EDGE,
      viewport.height - bubble.height - EDGE,
    );
    return { side, top, left, arrow: clamp(middleX - left, ARROW_INSET, bubble.width - ARROW_INSET) };
  }
  const top = clamp(middleY - bubble.height / 2, EDGE, viewport.height - bubble.height - EDGE);
  const left = side === "right" ? target.left + target.width + GAP : target.left - GAP - bubble.width;
  return { side, top, left, arrow: clamp(middleY - top, ARROW_INSET, bubble.height - ARROW_INSET) };
}

/** True when the element takes up space on screen: neither it nor a parent is hidden. */
export function isShown(element: Element | null | undefined): element is HTMLElement {
  if (!element?.isConnected) return false;
  const box = element.getBoundingClientRect();
  return element.getClientRects().length > 0 && box.width > 0 && box.height > 0;
}

export interface TourStep {
  /** The element the arrow points at. The step is skipped while it is missing or hidden. */
  target(): HTMLElement | null | undefined;
  title: string;
  body: string;
  /** Runs before the step shows, such as opening the page the step describes. */
  prepare?(target: HTMLElement): void;
  /** Runs when the user chooses Next on this step, before the next step shows. */
  leave?(target: HTMLElement): void;
  /** The Next button's label on this step, when Next also does something. */
  nextLabel?: string;
}

/**
 * The steps on one screen. When the Next of a part's last step takes the app
 * to another screen for good (the home screen closes once the examples open),
 * the next part starts there: its count starts again and Back stays within it.
 */
export interface TourPart {
  /** Names the part in the step count, such as "Home screen", when the tour has more than one part. */
  label?: string;
  /**
   * The screen the part's steps are on. The part starts only while it is on
   * view, so no step opens a page behind another screen, such as an import.
   */
  screen?(): HTMLElement | null | undefined;
  steps: readonly TourStep[];
}

export interface TourStartOptions {
  /**
   * Takes focus back when the tour ends, such as the button that started it.
   * WebKit does not focus a button the user clicks, so the focus the tour
   * finds when it starts may be a container around the button, or the page.
   */
  returnFocus?: HTMLElement | null;
}

type TourWindow = Pick<Window, "innerWidth" | "innerHeight" | "addEventListener" | "removeEventListener"
  | "requestAnimationFrame" | "cancelAnimationFrame" | "location">;

export interface GuidedTourOptions {
  /**
   * Where focus goes when the tour ends and the element it would go back to is
   * gone or hidden: the first of these that is on screen and takes focus.
   */
  fallbackFocus?(): readonly (HTMLElement | null | undefined)[];
  /** Called once each time the tour ends, however it ends. */
  ended?(): void;
}

/** The element itself, unless it is the page (body or root), which gives no useful focus. */
function focusTarget(element: Element | null | undefined): HTMLElement | undefined {
  if (!element) return undefined;
  const page = element.ownerDocument;
  return element === page?.body || element === page?.documentElement ? undefined : element as HTMLElement;
}

let tourIds = 0;

export class GuidedTour {
  /** The tour's layer: the dimmed backdrop, the ring around the target and the bubble. */
  readonly element: HTMLElement;
  private readonly spotlight: HTMLElement;
  private readonly bubble: HTMLElement;
  private readonly count: HTMLElement;
  private readonly heading: HTMLElement;
  private readonly text: HTMLElement;
  private readonly announcer: HTMLElement;
  private readonly backButton: HTMLButtonElement;
  private readonly nextButton: HTMLButtonElement;
  private readonly closeButton: HTMLButtonElement;
  private parts: readonly TourPart[] = [];
  private part = -1;
  /** The steps of the part on screen that can show. */
  private steps: readonly TourStep[] = [];
  private index = -1;
  private target?: HTMLElement;
  private returnFocus?: HTMLElement;
  private frame = 0;
  private followUntil = 0;
  private readonly reposition = () => this.follow(0);
  private readonly keydown = (event: KeyboardEvent) => this.handleKey(event);
  /** The address's hash when the tour last showed a step, after any page it opened for that step. */
  private shownHash = "";
  // The tour opens its pages without adding history entries, so Back or
  // Forward means the user is leaving: the page changes under the bubble. The
  // app changes pages on hashchange, with a listener added at start-up, so by
  // the time the tour's runs the new page is on screen and takes the focus.
  private readonly historyChanged = () => this.end();
  // Back or Forward to an entry with the same hash fires popstate and no
  // hashchange. The tour's own page changes make such entries: once it opens
  // Attack paths from Help, Help's entry has the hash of the entry before it.
  // When the hash did change, the hashchange that follows ends the tour, once
  // the new page is on screen.
  private readonly historyPopped = () => {
    if (this.view.location.hash === this.shownHash) this.end();
  };

  constructor(
    private readonly documentRoot: Document,
    private readonly view: TourWindow = window,
    private readonly options: GuidedTourOptions = {},
  ) {
    const id = `guided-tour-${++tourIds}`;
    const make = <K extends keyof HTMLElementTagNameMap>(tag: K, className: string, text = ""): HTMLElementTagNameMap[K] => {
      const element = documentRoot.createElement(tag);
      element.className = className;
      if (text) element.textContent = text;
      return element;
    };
    this.element = make("div", "tour-layer");
    this.element.hidden = true;
    // Clicks outside the bubble do nothing, and must not take focus out of it.
    this.element.addEventListener("mousedown", (event) => {
      if (!this.bubble.contains(event.target as Node)) event.preventDefault();
    });
    this.spotlight = make("div", "tour-spotlight");
    this.spotlight.setAttribute("aria-hidden", "true");

    this.bubble = make("section", "tour-bubble");
    this.bubble.setAttribute("role", "dialog");
    this.bubble.setAttribute("aria-modal", "true");
    this.bubble.setAttribute("aria-labelledby", `${id}-title`);
    this.bubble.setAttribute("aria-describedby", `${id}-body`);
    const arrow = make("span", "tour-arrow");
    arrow.setAttribute("aria-hidden", "true");
    const top = make("div", "tour-bubble-top");
    this.count = make("p", "tour-count");
    this.closeButton = make("button", "tour-close");
    this.closeButton.type = "button";
    this.closeButton.setAttribute("aria-label", "End the tour");
    this.closeButton.title = "End the tour";
    this.closeButton.innerHTML = `<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>`;
    this.closeButton.addEventListener("click", () => this.end());
    top.append(this.count, this.closeButton);
    this.heading = make("h2", "tour-title");
    this.heading.id = `${id}-title`;
    this.text = make("p", "tour-body");
    this.text.id = `${id}-body`;
    const actions = make("div", "tour-actions");
    this.backButton = make("button", "tour-back", "Back");
    this.backButton.type = "button";
    this.backButton.addEventListener("click", () => this.back());
    this.nextButton = make("button", "primary-button tour-next", "Next");
    this.nextButton.type = "button";
    this.nextButton.addEventListener("click", () => this.next());
    actions.append(this.backButton, this.nextButton);
    // Focus stays on the buttons from step to step, so each new step is also announced.
    this.announcer = make("p", "visually-hidden");
    this.announcer.setAttribute("aria-live", "polite");
    this.bubble.append(arrow, top, this.heading, this.text, actions, this.announcer);
    this.element.append(this.spotlight, this.bubble);
  }

  get isOpen(): boolean {
    return this.index >= 0;
  }

  /** The title of the step on screen, if the tour is running. */
  get currentTitle(): string | undefined {
    return this.isOpen ? this.steps[this.index]?.title : undefined;
  }

  /**
   * Starts the tour at the first step that can show, in the first part whose
   * screen is on view. Returns false, and shows nothing, when no step can show.
   */
  start(parts: readonly TourPart[], options: TourStartOptions = {}): boolean {
    if (this.isOpen) this.close(false);
    this.parts = parts;
    const focused = focusTarget(this.documentRoot.activeElement);
    this.returnFocus = options.returnFocus ?? (focused && !this.element.contains(focused) ? focused : undefined);
    if (!this.element.isConnected) this.documentRoot.body.append(this.element);
    // The first placement jumps straight to the target; later steps glide.
    this.element.classList.add("tour-fresh");
    this.element.hidden = false;
    this.documentRoot.addEventListener("keydown", this.keydown, true);
    this.view.addEventListener("resize", this.reposition);
    this.view.addEventListener("hashchange", this.historyChanged);
    this.view.addEventListener("popstate", this.historyPopped);
    this.documentRoot.addEventListener("scroll", this.reposition, true);
    if (this.startPart(0)) {
      this.view.requestAnimationFrame(() => this.element.classList.remove("tour-fresh"));
      return true;
    }
    this.close(false);
    return false;
  }

  next(): void {
    if (!this.isOpen) return;
    const step = this.steps[this.index];
    if (step.leave && this.target) step.leave(this.target);
    if (!this.show(this.index + 1, 1) && !this.startPart(this.part + 1)) this.end();
  }

  back(): void {
    if (this.isOpen) this.show(this.index - 1, -1);
  }

  /** Ends the tour and gives focus back. */
  end(): void {
    if (this.isOpen) this.close(true);
  }

  /**
   * Starts the first part from `from` whose screen is on view and has a step
   * that can show; false if none has. A step whose element is not in the page,
   * or is itself marked hidden (an option this build or screen does not
   * offer), is left out, so the count stays right.
   */
  private startPart(from: number): boolean {
    for (let part = from; part < this.parts.length; part += 1) {
      const { screen, steps } = this.parts[part];
      // A part whose screen is not on view runs no step, so nothing opens a page behind another screen.
      if (screen && !isShown(screen())) continue;
      this.part = part;
      this.steps = steps.filter((step) => {
        const target = step.target();
        return !!target?.isConnected && !target.hidden;
      });
      if (this.show(0, 1)) return true;
    }
    return false;
  }

  /** Shows the first step of the part on screen from `from` in `direction` that can show; false if none can. */
  private show(from: number, direction: 1 | -1): boolean {
    for (let index = from; index >= 0 && index < this.steps.length; index += direction) {
      const step = this.steps[index];
      const target = step.target();
      if (!target?.isConnected) continue;
      step.prepare?.(target);
      if (!isShown(target)) continue;
      this.index = index;
      this.target = target;
      this.render(step);
      return true;
    }
    return false;
  }

  private render(step: TourStep): void {
    this.shownHash = this.view.location.hash;
    const position = `${this.index + 1} of ${this.steps.length}`;
    const label = this.parts.length > 1 ? this.parts[this.part]?.label : undefined;
    const connected = (later: TourStep) => !!later.target()?.isConnected;
    const last = !this.steps.slice(this.index + 1).some(connected)
      && !this.parts.slice(this.part + 1).some((later) => later.steps.some(connected));
    this.count.textContent = label ? `${label} · ${position}` : position;
    this.heading.textContent = step.title;
    this.text.textContent = step.body;
    // Back stays within the part: the screen of an earlier part has closed.
    this.backButton.disabled = !this.steps.slice(0, this.index).some(connected);
    this.nextButton.textContent = step.nextLabel ?? (last ? "Done" : "Next");
    this.announcer.textContent = `Step ${position}${label ? `, ${label}` : ""}: ${step.title}. ${step.body}`;
    this.target?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
    this.follow(SETTLE_MS);
    // Keep focus where the user is working: on Back if they pressed Back and can go further.
    const focusBack = this.documentRoot.activeElement === this.backButton && !this.backButton.disabled;
    (focusBack ? this.backButton : this.nextButton).focus({ preventScroll: true });
  }

  /** Places the ring and the bubble now, then keeps them on the target for `ms` while the page settles. */
  private follow(ms: number): void {
    this.followUntil = Math.max(this.followUntil, Date.now() + ms);
    this.place();
    if (this.frame || ms <= 0) return;
    const tick = () => {
      this.frame = 0;
      if (!this.isOpen) return;
      this.place();
      if (Date.now() < this.followUntil) this.frame = this.view.requestAnimationFrame(tick);
    };
    this.frame = this.view.requestAnimationFrame(tick);
  }

  private place(): void {
    const target = this.target;
    if (!target || !isShown(target)) return;
    const box = target.getBoundingClientRect();
    const ring: Box = { top: box.top - RING, left: box.left - RING, width: box.width + 2 * RING, height: box.height + 2 * RING };
    const viewport = { width: this.view.innerWidth, height: this.view.innerHeight };
    const bubble = { width: this.bubble.offsetWidth || 320, height: this.bubble.offsetHeight || 160 };
    const placement = placeBubble(ring, bubble, viewport);
    Object.assign(this.spotlight.style, {
      top: `${ring.top}px`, left: `${ring.left}px`, width: `${ring.width}px`, height: `${ring.height}px`,
    });
    Object.assign(this.bubble.style, { top: `${placement.top}px`, left: `${placement.left}px` });
    this.bubble.style.setProperty("--tour-arrow", `${placement.arrow}px`);
    this.bubble.dataset.side = placement.side;
  }

  private handleKey(event: KeyboardEvent): void {
    if (!this.isOpen) return;
    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      this.end();
      return;
    }
    if (event.key !== "Tab") return;
    // Keep focus on the bubble's buttons.
    const buttons = [this.closeButton, this.backButton, this.nextButton].filter((button) => !button.disabled);
    const at = buttons.indexOf(this.documentRoot.activeElement as HTMLButtonElement);
    const next = at < 0
      ? buttons[event.shiftKey ? buttons.length - 1 : 0]
      : buttons[(at + (event.shiftKey ? -1 : 1) + buttons.length) % buttons.length];
    event.preventDefault();
    next.focus();
  }

  private close(restoreFocus: boolean): void {
    this.index = -1;
    this.part = -1;
    this.target = undefined;
    this.followUntil = 0;
    if (this.frame) this.view.cancelAnimationFrame(this.frame);
    this.frame = 0;
    this.element.hidden = true;
    this.documentRoot.removeEventListener("keydown", this.keydown, true);
    this.view.removeEventListener("resize", this.reposition);
    this.view.removeEventListener("hashchange", this.historyChanged);
    this.view.removeEventListener("popstate", this.historyPopped);
    this.documentRoot.removeEventListener("scroll", this.reposition, true);
    if (restoreFocus) {
      this.giveFocusBack();
      this.options.ended?.();
    }
    this.returnFocus = undefined;
  }

  /**
   * Gives focus back where it came from, else to the first fallback that is on
   * screen and takes it. It checks that focus moved, because focusing an
   * element that cannot take focus does nothing; it never settles on the page.
   */
  private giveFocusBack(): void {
    for (const candidate of [this.returnFocus, ...(this.options.fallbackFocus?.() ?? [])]) {
      const element = focusTarget(candidate);
      if (!element || !isShown(element)) continue;
      element.focus({ preventScroll: true });
      if (this.documentRoot.activeElement === element) return;
    }
  }
}

export const TOUR_OFFER_KEY = "tmodel.tour.offer";

type OfferStorage = Pick<Storage, "getItem" | "setItem">;

/**
 * The first-run card that asks whether the user wants the tour. It shows
 * until the user answers, and once answered it does not come back: the
 * answer is kept in local storage. When storage is unavailable, the card
 * shows on each launch instead. It steps aside while a screen the tour does
 * not cover is on view, such as an import, and comes back after.
 */
export class TourOffer {
  readonly element: HTMLElement;
  private readonly status: HTMLElement;
  /** From showIfNew until the user answers. */
  private asking = false;
  private available = true;

  constructor(
    documentRoot: Pick<Document, "createElement">,
    private readonly storage: OfferStorage | undefined,
    /** Starts the tour; false when it cannot start on this screen. */
    private readonly takeTour: () => boolean,
  ) {
    const make = <K extends keyof HTMLElementTagNameMap>(tag: K, className: string, text = ""): HTMLElementTagNameMap[K] => {
      const element = documentRoot.createElement(tag);
      element.className = className;
      if (text) element.textContent = text;
      return element;
    };
    this.element = make("aside", "tour-offer");
    this.element.setAttribute("aria-labelledby", "tour-offer-title");
    this.element.hidden = true;
    const eyebrow = make("p", "eyebrow", "New to tmodel?");
    const title = make("h2", "tour-offer-title", "Want a quick tour?");
    title.id = "tour-offer-title";
    const text = make("p", "tour-offer-text",
      "We'll point out the main parts of the app, one at a time. It takes about a minute, and you can take it again from Help.");
    const actions = make("div", "tour-actions");
    const take = make("button", "primary-button tour-next", "Take the tour");
    take.type = "button";
    take.addEventListener("click", () => this.answer(true));
    const skip = make("button", "tour-back", "No thanks");
    skip.type = "button";
    skip.addEventListener("click", () => this.answer(false));
    actions.append(skip, take);
    this.status = make("p", "tour-offer-status");
    this.status.setAttribute("role", "status");
    this.element.append(eyebrow, title, text, actions, this.status);
  }

  get answered(): boolean {
    try {
      return (this.storage?.getItem(TOUR_OFFER_KEY) ?? null) !== null;
    } catch {
      return false;
    }
  }

  /** Shows the card unless the user has answered it before; true when it shows. */
  showIfNew(): boolean {
    this.asking = !this.answered;
    this.update();
    return !this.element.hidden;
  }

  /**
   * False while the screen on view is not one the tour covers, such as Import
   * New Product: the card hides, so it cannot be used to start the tour there,
   * and it shows again once the user is back, until they answer it.
   */
  setAvailable(available: boolean): void {
    this.available = available;
    if (!available) this.status.textContent = "";
    this.update();
  }

  answer(takeTour: boolean): void {
    if (takeTour && !this.takeTour()) {
      this.status.textContent = "The tour starts from the home screen or the workspace. Go back to one of them, then choose Take the tour.";
      return;
    }
    try {
      this.storage?.setItem(TOUR_OFFER_KEY, takeTour ? "taken" : "declined");
    } catch {
      // Without storage the card simply asks again next time.
    }
    this.status.textContent = "";
    this.asking = false;
    this.update();
  }

  private update(): void {
    this.element.hidden = !(this.asking && this.available);
  }
}
