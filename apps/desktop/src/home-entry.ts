// #290: the home page entry points of the team's design, added to #278's
// welcome screen in the desktop app only (the browser preview removes the
// welcome screen and never loads this module).
//
// An option that cannot work in this build says so and stays unavailable,
// rather than pretending to work.

export interface HomeActions {
  /** Opens the Import New Product screen; absent when the import screen is not part of the build. */
  importProduct?(opener: HTMLElement): void;
  openThreatModel(): Promise<boolean>;
  openProject(): Promise<boolean>;
  exploreExamples(): void;
}

/** Projects need the workspace (#288) and a verified review session (#289). */
export type HomeAvailability =
  | { kind: "connecting" }
  | { kind: "available" }
  | { kind: "unavailable"; reason: string };

const CONNECTING = "Connecting to local engine…";

type HomeAction = "import" | "threat-model" | "project" | "examples";

interface HomeOption {
  action: HomeAction;
  title: string;
  help: string;
  available: boolean;
  unavailable?: string;
}

function homeOptions(actions: HomeActions, availability: HomeAvailability): HomeOption[] {
  return [
    {
      action: "import",
      title: "Import New Product",
      help: "Create an editable project from an SBOM and an optional vulnerability scan.",
      available: Boolean(actions.importProduct),
      unavailable: "Coming soon to the app. For now, import from a terminal with tmodel import-sbom.",
    },
    {
      action: "threat-model",
      title: "Open Existing Threat Model",
      help: "View a saved YAML model in read-only mode. Start an editable project from it when you’re ready.",
      available: availability.kind === "available",
      unavailable: availability.kind === "unavailable" ? availability.reason : undefined,
    },
    {
      action: "project",
      title: "Open Existing Project",
      help: "Continue a project and its version history.",
      available: availability.kind === "available",
      unavailable: availability.kind === "unavailable" ? availability.reason : undefined,
    },
    {
      action: "examples",
      title: "Explore Example Models",
      help: "Browse built-in threat models to see how tmodel works.",
      available: true,
    },
  ];
}

/** Adds the options to the welcome screen. */
export class HomeEntryPoints {
  readonly element: HTMLElement;
  private readonly status: HTMLElement;
  private readonly cards = new Map<HomeAction, { button: HTMLButtonElement; warning: HTMLElement }>();
  private message = "";
  private busy = false;

  constructor(
    private readonly actions: HomeActions,
    private readonly availability: () => HomeAvailability,
    documentRoot: Pick<Document, "createElement"> = document,
  ) {
    this.element = documentRoot.createElement("nav");
    this.element.className = "welcome-entry";
    this.element.setAttribute("aria-label", "Start working");
    this.status = documentRoot.createElement("p");
    this.status.className = "welcome-entry-status";
    this.status.setAttribute("role", "status");
    this.status.setAttribute("aria-live", "polite");
    const list = documentRoot.createElement("ul");
    list.className = "welcome-options";
    for (const option of homeOptions(this.actions, this.availability())) {
      const item = documentRoot.createElement("li");
      const button = documentRoot.createElement("button");
      button.type = "button";
      button.className = "welcome-option";
      button.setAttribute("data-home-action", option.action);
      const title = documentRoot.createElement("span");
      title.id = `home-${option.action}-title`;
      title.className = "welcome-option-title";
      title.textContent = option.title;
      const help = documentRoot.createElement("span");
      help.id = `home-${option.action}-help`;
      help.className = "welcome-option-help";
      help.textContent = option.help;
      const warning = documentRoot.createElement("span");
      warning.className = "welcome-option-unavailable";
      help.append(warning);
      button.setAttribute("aria-labelledby", title.id);
      button.setAttribute("aria-describedby", help.id);
      button.append(title, help);
      item.append(button);
      list.append(item);
      this.cards.set(option.action, { button, warning });
    }
    this.element.append(list, this.status);
    this.element.addEventListener("click", (event) => void this.handleClick(event.target as Element | null));
    this.render();
  }

  render(): void {
    // Keep the cards connected while the probe settles so focus and the tour's target survive.
    for (const option of homeOptions(this.actions, this.availability())) {
      const card = this.cards.get(option.action)!;
      if (option.available) card.button.removeAttribute("aria-disabled");
      else card.button.setAttribute("aria-disabled", "true");
      card.warning.textContent = option.available ? "" : option.unavailable ?? "";
      card.warning.hidden = !card.warning.textContent;
    }
    this.setMessage(this.message);
  }

  async handleClick(target: Element | null): Promise<void> {
    const button = target?.closest?.("[data-home-action]");
    const action = button?.getAttribute("data-home-action") as HomeAction | null | undefined;
    if (!button || !action || this.busy) return;
    const option = homeOptions(this.actions, this.availability()).find((candidate) => candidate.action === action);
    if (!option) return;
    if (!option.available) {
      if (option.unavailable) this.setMessage(`${option.title}: ${option.unavailable}`);
      return;
    }
    if (action === "import") {
      this.setMessage("");
      this.actions.importProduct?.(button as HTMLElement);
      return;
    }
    if (action === "examples") {
      this.actions.exploreExamples();
      return;
    }
    this.busy = true;
    this.setMessage(action === "project" ? "Choose a project folder…" : "Choose a saved threat model file…");
    try {
      const opened = action === "project" ? await this.actions.openProject() : await this.actions.openThreatModel();
      this.setMessage(opened ? "" : "Nothing was opened.");
    } catch (error) {
      this.setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      this.busy = false;
    }
  }

  private setMessage(message: string): void {
    this.message = message;
    this.status.textContent = this.availability().kind === "connecting" ? CONNECTING : message;
  }

  get statusText(): string {
    return this.status.textContent ?? "";
  }
}
