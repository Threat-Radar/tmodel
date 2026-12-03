import cytoscape, { type Core, type CytoscapeOptions } from "cytoscape";
import { ProjectAttackPathView } from "./desktop-projects";
import fixture from "./fixtures/report-input-mvp-02.json";
import { buildModelReport } from "./model-report";
import type { ModelReportInput } from "./model-types";
import projectStyles from "./project-screens.css?inline";
import styles from "./styles.css?inline";
import theme from "./theme.css?inline";

const style = document.createElement("style");
style.textContent = theme + styles + projectStyles;
document.head.append(style);
const workspace = document.createElement("section");
workspace.className = "path-workspace";
workspace.style.height = "650px";
workspace.innerHTML = `
<div class="path-view-main">
  <select></select><button type="button">Fit</button><p></p>
  <div class="graph-canvas path-view-canvas"></div>
</div>
<div class="path-side"><aside class="path-view-summary"></aside><section class="review-panel is-reviewing"></section></div>`;
document.body.append(workspace);

const canvas = workspace.querySelector<HTMLDivElement>(".path-view-canvas")!;
const review = workspace.querySelector(".review-panel")!;
const fit = workspace.querySelector("button")!;
let core!: Core;
const fitWidths: number[] = [];
const view = new ProjectAttackPathView({
  select: workspace.querySelector("select")!, banner: workspace.querySelector("p")!,
  canvas, summary: workspace.querySelector("aside")!, fit,
}, document, ((options: CytoscapeOptions) => {
  core = cytoscape(options);
  const fitGraph = core.fit.bind(core);
  core.fit = (...args: Parameters<Core["fit"]>) => {
    fitWidths.push(canvas.clientWidth);
    return fitGraph(...args);
  };
  return core;
}) as typeof cytoscape);
const report = buildModelReport(fixture as unknown as ModelReportInput);
const bounds = () => {
  const { x1, x2, y1, y2 } = core.elements().renderedBoundingBox();
  return { x1, x2, y1, y2, width: canvas.clientWidth, height: canvas.clientHeight };
};

view.setVisible(true);
view.onPathShown = (pathId) => review.classList.toggle("review-without-path", pathId === undefined);
view.setReport(undefined);
const hidden = canvas.clientWidth === 0;
view.setReport(report);
const firstReveal = bounds();

view.setReport(undefined);
view.setReport(report);
const revealed = bounds();

// A route switch can reveal an already-rendered path later. Resize should fit
// pending layouts and preserve manual zoom once that fit has been applied.
view.setReport(undefined);
view.onPathShown = undefined;
view.setReport(report);
review.classList.remove("review-without-path");
view.resize();
const later = bounds();
core.zoom(core.zoom() * 1.1);
const zoom = core.zoom();
view.resize();
const preservedZoom = core.zoom() === zoom;
fit.click();
const manualFit = bounds();
view.dispose();

const result = document.createElement("pre");
result.id = "path-fit-result";
result.textContent = JSON.stringify({ hidden, firstReveal, revealed, later, preservedZoom, manualFit, fitWidths });
document.body.append(result);
