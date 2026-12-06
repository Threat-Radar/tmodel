// In-app help: the Help page, the tour's steps and the first-run tour offer.
//
// The tour fits where the user is when it starts:
// - on the home screen, it shows the three ways in, then opens the example
//   workspace through Get started and carries on there;
// - in the example workspace, it shows the header and each tab;
// - in an open project, it shows the project bar and the project's pages.
// It ends on the Help page, which can start it again.

import type { AppNavigation, AppView } from "./app-navigation";
import { GuidedTour, isShown, TourOffer, type TourStep } from "./guided-tour";

export type TourPlace = "home" | "workspace" | "project";

type Lookup = Pick<Document, "getElementById" | "querySelector">;

/** Where the tour would start: the home screen, the example workspace or an open project. */
export function tourPlace(documentRoot: Pick<Document, "getElementById">, workspace: HTMLElement): TourPlace {
  const welcome = documentRoot.getElementById("welcome");
  if (welcome?.isConnected && !welcome.hidden) return "home";
  return workspace.classList.contains("is-project") ? "project" : "workspace";
}

/** The tour's steps for one place, in order. */
export function tourSteps(place: TourPlace, documentRoot: Lookup, navigation: Pick<AppNavigation, "activate">): TourStep[] {
  const byId = (id: string) => () => documentRoot.getElementById(id);
  const find = (selector: string) => () => documentRoot.querySelector<HTMLElement>(selector);
  const tab = (view: AppView, id: string, title: string, body: string): TourStep => ({
    target: byId(id), title, body, prepare: () => navigation.activate(view),
  });
  const page = (name: string) => find(`.project-navigation [data-project-page="${name}"]`);
  const projectPage = (name: string, title: string, body: string): TourStep => ({
    target: page(name), title, body, prepare: (button) => button.click(),
  });

  const home: TourStep[] = [
    {
      target: find('[data-home-action="import"]'),
      title: "Import your product",
      body: "Start here with your own product. Choose its SBOM (the list of software parts inside it) and, if you have one, a vulnerability scan. tmodel builds a threat model from them and saves it as a project.",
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
      body: "Get started opens the built-in example models, so you can explore without your own product. Choose Next to go there now.",
      nextLabel: "Open the examples",
      leave: (button) => button.click(),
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
      body: "A local AI model can draft more attack paths for this version. Its drafts are only proposals: nothing counts as reviewed until a person accepts it in Review & Edit.",
      prepare: () => page("paths")()?.click(),
    },
    projectPage("graph", "Graph",
      "The whole model as a web of linked objects. Select one to see its details."),
    projectPage("risk", "Risk Score",
      "The risk tmodel calculates for the version on screen, from the impact and feasibility ratings people entered."),
    projectPage("review", "Review & Edit",
      "Accept or reject each attack path and rate its impact and feasibility. Save New Version keeps your decisions as a new version."),
    projectPage("help", "Help",
      "How-tos, the words tmodel uses and fixes for common problems. You can take this tour again from here."),
  ];

  if (place === "home") return [...home, ...workspace];
  return place === "project" ? project : workspace;
}

export interface HelpOptions {
  documentRoot: Document;
  navigation: Pick<AppNavigation, "activate">;
  workspace: HTMLElement;
  /** The Help page's "Take the tour" button. */
  startButton: HTMLButtonElement;
  /** The Help page's note that the browser preview has the example models only. */
  previewNote: HTMLElement;
  preview: boolean;
  storage?: Pick<Storage, "getItem" | "setItem">;
}

export interface InstalledHelp {
  tour: GuidedTour;
  offer: TourOffer;
  /** Starts the tour where the user is; false when nothing it covers is on screen. */
  startTour(): boolean;
}

/** Wires the Help page, the tour and the first-run offer, and shows the offer to a new user. */
export function installHelp({ documentRoot, navigation, workspace, startButton, previewNote, preview, storage }: HelpOptions): InstalledHelp {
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
    ].find((element) => isShown(element)),
  });
  const startTour = () => tour.start(tourSteps(tourPlace(documentRoot, workspace), documentRoot, navigation));
  const offer = new TourOffer(documentRoot, storage, startTour);
  documentRoot.body.append(offer.element, tour.element);
  startButton.addEventListener("click", () => {
    startTour();
  });
  previewNote.hidden = !preview;
  offer.showIfNew();
  return { tour, offer, startTour };
}

/** Local storage, or nothing when the browser refuses it. */
export function helpStorage(view: Pick<Window, "localStorage"> = window): Pick<Storage, "getItem" | "setItem"> | undefined {
  try {
    return view.localStorage;
  } catch {
    return undefined;
  }
}
