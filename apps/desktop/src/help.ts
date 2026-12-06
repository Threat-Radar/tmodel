// In-app help: the Help page, the tour's steps and the first-run tour offer.
//
// The tour fits where the user is when it starts:
// - on the home screen, it shows the three ways in, then opens the example
//   workspace through Get started and carries on there, as a second part;
// - in the example workspace, it shows the header and each tab;
// - in an open project, it shows the project bar and the project's pages.
// It ends on the Help page, which can start it again. On another screen, such
// as Import New Product, it does not start and the offer hides.

import type { AppNavigation, AppView } from "./app-navigation";
import { GuidedTour, TourOffer, type TourPart, type TourStep } from "./guided-tour";

export type TourPlace = "home" | "workspace" | "project";

type Lookup = Pick<Document, "getElementById" | "querySelector">;
type TourNavigation = Pick<AppNavigation, "activate" | "withoutHistory">;

/**
 * Where the tour would start: the home screen, the example workspace or an
 * open project. Nowhere while another screen is on view, such as Import New
 * Product, or while neither the home screen nor the workspace shows.
 */
export function tourPlace(
  documentRoot: Pick<Document, "getElementById">,
  workspace: HTMLElement,
  otherScreens: readonly HTMLElement[] = [],
): TourPlace | undefined {
  if (otherScreens.some((screen) => screen.isConnected && !screen.hidden)) return undefined;
  const welcome = documentRoot.getElementById("welcome");
  if (welcome?.isConnected && !welcome.hidden) return "home";
  if (workspace.hidden) return undefined;
  return workspace.classList.contains("is-project") ? "project" : "workspace";
}

/**
 * The tour for one place, in parts. From the home screen it has two: the home
 * screen, then the examples that Get started opens, because the home screen
 * closes for good once they open.
 */
export function tourParts(place: TourPlace, documentRoot: Lookup, navigation: TourNavigation, workspaceScreen: HTMLElement): TourPart[] {
  const byId = (id: string) => () => documentRoot.getElementById(id);
  const find = (selector: string) => () => documentRoot.querySelector<HTMLElement>(selector);
  // The tour opens pages without adding history entries, so the browser's Back still leaves for where the user was.
  const quietly = (change: () => void) => navigation.withoutHistory(change);
  const tab = (view: AppView, id: string, title: string, body: string): TourStep => ({
    target: byId(id), title, body, prepare: () => quietly(() => navigation.activate(view)),
  });
  const page = (name: string) => find(`.project-navigation [data-project-page="${name}"]`);
  const projectPage = (name: string, title: string, body: string): TourStep => ({
    target: page(name), title, body, prepare: (button) => quietly(() => button.click()),
  });

  const home: TourStep[] = [
    {
      target: find('[data-home-action="import"]'),
      title: "Import your product",
      body: "Start here with your own product. Choose its SBOM (the list of software parts inside it) and, if you have one, a vulnerability scan. tmodel turns them into a starter model, with no attack paths yet, and saves it as a project in a new or empty folder.",
    },
    {
      target: find('[data-home-action="threat-model"]'),
      title: "Open a threat model file",
      body: "Open a single threat model file (YAML) to read it. You can start a project from it later.",
    },
    {
      target: find('[data-home-action="project"]'),
      title: "Open a project",
      body: "Pick up a project you saved before. A project keeps every version of its threat model, so you can see how it changed.",
    },
    {
      target: byId("get-started"),
      title: "Look around first",
      body: "Get started opens the built-in example models, so you can explore without your own product. Choose Open the examples to go there now. The home screen closes, and the tour carries on with the examples.",
      nextLabel: "Open the examples",
      leave: (button) => quietly(() => button.click()),
    },
  ];

  const workspace: TourStep[] = [
    {
      target: byId("model-select"),
      title: "Choose a model",
      body: "Switch between the example threat models here. Each one describes a product, what could go wrong with it and what stops it.",
    },
    {
      target: byId("engine-panel"),
      title: "Engine status",
      body: "The engine is the part of tmodel that does the analysis, right on this computer. Wait until it says connected.",
    },
    {
      target: find(".workspace-project-actions"),
      title: "Open your own work",
      body: "Open a saved project or threat model file from here at any time.",
    },
    tab("report", "report-tab", "Model report",
      "Start here. It sums up what the model protects, the threats against it and how risky they are."),
    tab("paths", "paths-tab", "Attack paths",
      "Each drawing shows one way an attacker could cause harm, step by step, and the mitigations that stop it."),
    tab("graph", "graph-tab", "Explore graph",
      "The whole model as a web of linked objects. Select one to see its details. This view is mostly for people who build models."),
    tab("library", "library-tab", "Library",
      "The reference catalogs behind the models: CWE weaknesses, CAPEC attack patterns, security requirements and SDL practices."),
    tab("help", "help-tab", "Help",
      "How-tos, the words tmodel uses and fixes for common problems. You can take this tour again from here."),
  ];

  const project: TourStep[] = [
    {
      target: byId("project-bar-name"),
      title: "Your project",
      body: "This is the project you're working on. Close project takes you back to the example models.",
    },
    {
      target: byId("project-version-select"),
      title: "Versions",
      body: "Every save makes a new version, so nothing is overwritten. Choose an older version to look back at it. Older versions are read-only.",
    },
    projectPage("report", "Model Report",
      "Start here. It sums up what the product contains, the threats against it and how risky they are."),
    projectPage("paths", "Attack Paths",
      "Each drawing shows one way an attacker could cause harm, step by step, and the mitigations that stop it."),
    {
      target: find(".ai-entry"),
      title: "Suggest Attack Paths",
      body: "A local AI model can draft attack paths for this version from the vulnerabilities it records. That's how an imported model, which has none at first, gets its first ones, as long as the import included a scan. Its drafts are only proposals: nothing counts as reviewed until a person accepts it in Review & Edit.",
      prepare: () => quietly(() => page("paths")()?.click()),
    },
    projectPage("graph", "Graph",
      "The whole model as a web of linked objects. Select one to see its details."),
    projectPage("risk", "Risk Score",
      "The risk of the version on screen: 1 to 5 for each kind of damage, looked up from the feasibility and impact ratings people entered."),
    projectPage("review", "Review & Edit",
      "Accept or reject each attack path, rate how feasible each route is and rate how bad the damage would be. Save New Version keeps your decisions as a new version."),
    projectPage("help", "Help",
      "How-tos, the words tmodel uses and fixes for common problems. You can take this tour again from here."),
  ];

  const screen = () => workspaceScreen;
  if (place === "home") {
    return [
      { label: "Home screen", screen: byId("welcome"), steps: home },
      { label: "Examples", screen, steps: workspace },
    ];
  }
  return [{ screen, steps: place === "project" ? project : workspace }];
}

export interface HelpOptions {
  documentRoot: Document;
  navigation: TourNavigation;
  workspace: HTMLElement;
  /** The Help page's "Take the tour" button. */
  startButton: HTMLButtonElement;
  /** The Help page's note that the browser preview has the example models only. */
  previewNote: HTMLElement;
  preview: boolean;
  storage?: Pick<Storage, "getItem" | "setItem">;
  /**
   * Screens the tour does not cover, such as Import New Product. While one is
   * on view, the tour does not start and the offer hides.
   */
  otherScreens?: readonly HTMLElement[];
  /** Calls `changed` after `element` is shown or hidden; a MutationObserver watches unless a test passes its own. */
  watchHidden?(element: HTMLElement, changed: () => void): void;
}

export interface InstalledHelp {
  tour: GuidedTour;
  offer: TourOffer;
  /**
   * Starts the tour where the user is, with focus going back to `returnFocus`
   * when it ends; false, with nothing opened, when no screen it covers is on view.
   */
  startTour(returnFocus?: HTMLElement): boolean;
}

/** Wires the Help page, the tour and the first-run offer, and shows the offer to a new user. */
export function installHelp({
  documentRoot, navigation, workspace, startButton, previewNote, preview, storage, otherScreens = [],
  watchHidden = watchHiddenAttribute,
}: HelpOptions): InstalledHelp {
  const view = documentRoot.defaultView ?? window;
  // When the tour ends and the control that started it is gone (such as the
  // offer card) or hidden (such as the Help page's button after the tour
  // moved on), focus goes to the page the tour left on screen.
  const tour = new GuidedTour(documentRoot, view, {
    fallbackFocus: () => [
      documentRoot.querySelector<HTMLElement>('.app-navigation [role="tab"][aria-selected="true"]'),
      documentRoot.querySelector<HTMLElement>('.project-navigation [aria-current="page"]'),
      documentRoot.getElementById("welcome"),
      workspace,
    ],
  });
  const place = () => tourPlace(documentRoot, workspace, otherScreens);
  const startTour = (returnFocus?: HTMLElement) => {
    const where = place();
    return where !== undefined && tour.start(tourParts(where, documentRoot, navigation, workspace), { returnFocus });
  };
  const offer = new TourOffer(documentRoot, storage, () => startTour());
  documentRoot.body.append(offer.element, tour.element);
  // WebKit does not focus a button the user clicks, so the tour is told where focus goes back to.
  startButton.addEventListener("click", () => {
    startTour(startButton);
  });
  previewNote.hidden = !preview;
  const screensChanged = () => offer.setAvailable(place() !== undefined);
  for (const screen of [...otherScreens, workspace, documentRoot.getElementById("welcome")]) {
    if (screen) watchHidden(screen, screensChanged);
  }
  screensChanged();
  offer.showIfNew();
  return { tour, offer, startTour };
}

/** Calls `changed` after the element's `hidden` attribute changes, where the browser can watch it. */
function watchHiddenAttribute(element: HTMLElement, changed: () => void): void {
  const Observer = element.ownerDocument?.defaultView?.MutationObserver;
  if (!Observer) return;
  new Observer(() => changed()).observe(element, { attributes: true, attributeFilter: ["hidden"] });
}

/** Local storage, or nothing when the browser refuses it. */
export function helpStorage(view: Pick<Window, "localStorage"> = window): Pick<Storage, "getItem" | "setItem"> | undefined {
  try {
    return view.localStorage;
  } catch {
    return undefined;
  }
}
