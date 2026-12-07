import { describe, expect, it, vi } from "vitest";
import { FakeDocument, target, type FakeElement } from "./fake-dom.test-support";
import { HomeEntryPoints, type HomeAvailability } from "./home-entry";

const available = { kind: "available" } as const;
const unavailable = { kind: "unavailable", reason: "Local projects are not connected in this build yet." } as const;

function cards(home: HomeEntryPoints): FakeElement[] {
  return (home.element as unknown as FakeElement).all().filter((element) => element.className === "welcome-option");
}

describe("home page entry points", () => {
  it("offers four cards and explains read-only YAML and editable projects", () => {
    const home = new HomeEntryPoints({
      importProduct: vi.fn(), openThreatModel: vi.fn(), openProject: vi.fn(), exploreExamples: vi.fn(),
    }, () => available, new FakeDocument().as());
    const options = cards(home);
    expect(options.map((card) => card.children[0].textContent)).toEqual([
      "Import New Product", "Open Existing Threat Model", "Open Existing Project", "Explore Example Models",
    ]);
    expect(options.map((card) => card.children[1].textContent)).toEqual([
      "Create an editable project from an SBOM and an optional vulnerability scan.",
      "View a saved YAML model in read-only mode. Start an editable project from it when you’re ready.",
      "Continue a project and its version history.",
      "Browse built-in threat models to see how tmodel works.",
    ]);
    expect(options.every((card) => !card.hasAttribute("aria-disabled") && !card.text.includes("Coming soon"))).toBe(true);
    expect(options[2].getAttribute("aria-labelledby")).toBe("home-project-title");
    expect(options[2].getAttribute("aria-describedby")).toBe("home-project-help");
  });

  it("keeps examples available without a native project session", async () => {
    const exploreExamples = vi.fn();
    const home = new HomeEntryPoints({
      openThreatModel: vi.fn(), openProject: vi.fn(), exploreExamples,
    }, () => unavailable, new FakeDocument().as());
    const options = cards(home);
    expect(options.filter((card) => card.hasAttribute("aria-disabled"))).toHaveLength(3);
    expect(options[0].text).toContain("Coming soon to the app.");
    expect(options[2].text).toContain(unavailable.reason);
    await home.handleClick(options[3].as());
    expect(exploreExamples).toHaveBeenCalledOnce();
  });

  it("keeps the card content stable and blocks native actions while connecting", async () => {
    const doc = new FakeDocument();
    const openProject = vi.fn(async () => true);
    const openThreatModel = vi.fn(async () => true);
    let availability: HomeAvailability = { kind: "connecting" };
    const exploreExamples = vi.fn();
    const home = new HomeEntryPoints({ importProduct: vi.fn(), openThreatModel, openProject, exploreExamples }, () => availability, doc.as());
    const pendingCards = cards(home);
    expect(pendingCards.filter((card) => card.hasAttribute("aria-disabled"))).toHaveLength(2);
    expect(home.statusText).toBe("Connecting to local engine…");
    const project = target({ "data-home-action": "project" });
    const threatModel = target({ "data-home-action": "threat-model" });
    await home.handleClick(project);
    await home.handleClick(threatModel);
    expect(openProject).not.toHaveBeenCalled();
    expect(openThreatModel).not.toHaveBeenCalled();
    expect(home.statusText).toBe("Connecting to local engine…");

    await home.handleClick(pendingCards[3].as());
    expect(exploreExamples).toHaveBeenCalledOnce();

    availability = available;
    home.render();
    expect(cards(home).every((card, index) => card === pendingCards[index])).toBe(true);
    expect(cards(home).every((card) => !card.hasAttribute("aria-disabled"))).toBe(true);
    expect(home.statusText).toBe("");
    await home.handleClick(project);
    await home.handleClick(threatModel);
    expect(openProject).toHaveBeenCalledOnce();
    expect(openThreatModel).toHaveBeenCalledOnce();
  });

  it("runs an available option and reports what happened", async () => {
    const doc = new FakeDocument();
    const openProject = vi.fn(async () => true);
    const openThreatModel = vi.fn(async () => { throw new Error("Could not open the project: no such folder"); });
    const importProduct = vi.fn();
    const home = new HomeEntryPoints({ importProduct, openThreatModel, openProject, exploreExamples: vi.fn() }, () => available, doc.as());
    await home.handleClick(target({ "data-home-action": "project" }));
    expect(openProject).toHaveBeenCalledOnce();
    expect(home.statusText).toBe("");
    await home.handleClick(target({ "data-home-action": "threat-model" }));
    expect(home.statusText).toBe("Could not open the project: no such folder");
    const opener = target({ "data-home-action": "import" });
    await home.handleClick(opener);
    expect(importProduct).toHaveBeenCalledWith(opener);
    const status = (home.element as unknown as FakeElement).children.find((child) => child.getAttribute("role") === "status");
    expect(status?.getAttribute("aria-live")).toBe("polite");
  });

  it("does nothing but explain when an option is unavailable, and runs one action at a time", async () => {
    const doc = new FakeDocument();
    let finish!: (value: boolean) => void;
    const openProject = vi.fn(() => new Promise<boolean>((resolve) => { finish = resolve; }));
    const home = new HomeEntryPoints({ openThreatModel: vi.fn(), openProject, exploreExamples: vi.fn() }, () => available, doc.as());
    const first = home.handleClick(target({ "data-home-action": "project" }));
    await home.handleClick(target({ "data-home-action": "project" }));
    expect(openProject).toHaveBeenCalledOnce();
    finish(false);
    await first;
    expect(home.statusText).toBe("Nothing was opened.");
    const closed = new HomeEntryPoints({ openThreatModel: vi.fn(), openProject, exploreExamples: vi.fn() }, () => unavailable, doc.as());
    await closed.handleClick(target({ "data-home-action": "project" }));
    expect(openProject).toHaveBeenCalledOnce();
    expect(closed.statusText).toBe("Open Existing Project: Local projects are not connected in this build yet.");
  });
});
