// Display engine results without deriving scores or changing recorded ratings (#63).
import type { ModelReport } from "./model-report";
import { html, type SafeHtml } from "./safe-html.ts";

export const RISK_MATRIX = "annex-h-table-h8";
const CATEGORIES = ["safety", "financial", "operational", "privacy"] as const;
type Category = typeof CATEGORIES[number];
type Vector<T> = Record<Category, T>;
interface Route {
  id: string;
  steps: string[];
  authored_path?: string | null;
  feasibility: string | null;
  derived_risk: Vector<number | null>;
  problems: string[];
  rating_paths: string[];
}
interface RatingSource {
  id: string;
  feasibility: string | null;
  rating_source: string;
  used_for_ratings: boolean;
  route_ids: string[];
}
interface Assessment {
  id: string | null;
  threat: string;
  path_reviewed: boolean;
  damage_scenario: string | null;
  threat_damage_scenario?: string | null;
  threat_damage_scenarios?: string[];
  for_stakeholder: string | null;
  feasibility: string | null;
  impact: Vector<string | null>;
  derived_risk: Vector<number | null>;
  mitigation_status: string | null;
  routes: Route[];
  complete: boolean;
  problems: string[];
  paths: RatingSource[];
  recorded: { feasibility: string | null; risk: string | null };
}
export interface RiskCalculation {
  file: string;
  matrix: string;
  count: number;
  assessments: Assessment[];
}

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
function strings(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === "string");
}
function nullableString(value: unknown): boolean {
  return value === null || typeof value === "string";
}
function feasibility(value: unknown): boolean {
  return value === null || (typeof value === "string"
    && ["very_low", "low", "medium", "high"].includes(value));
}
function vector(value: unknown, check: (item: unknown) => boolean): boolean {
  return record(value) && CATEGORIES.every((key) => check(value[key]));
}
function risk(value: unknown): boolean {
  return value === null || (Number.isInteger(value) && Number(value) >= 1 && Number(value) <= 5);
}

/** A failed or mismatched answer stays an error, never an apparently complete assessment. */
export function parseRiskCalculation(value: unknown, file: string, matrix: string): RiskCalculation {
  const bad = () => { throw new Error("The engine returned an invalid or mismatched risk calculation."); };
  if (!record(value) || value.file !== file.split(/[\\/]/).pop() || value.matrix !== matrix
    || matrix !== RISK_MATRIX || !Array.isArray(value.assessments)
    || value.count !== value.assessments.length) return bad();
  for (const item of value.assessments) {
    if (!record(item) || !nullableString(item.id) || typeof item.threat !== "string"
      || typeof item.path_reviewed !== "boolean"
      || !nullableString(item.damage_scenario) || !nullableString(item.for_stakeholder)
      || (item.threat_damage_scenario !== undefined && !nullableString(item.threat_damage_scenario))
      || (item.threat_damage_scenarios !== undefined && !strings(item.threat_damage_scenarios))
      || !feasibility(item.feasibility) || typeof item.complete !== "boolean"
      || !strings(item.problems) || !Array.isArray(item.routes) || !Array.isArray(item.paths)
      || !record(item.recorded) || !feasibility(item.recorded.feasibility) || !nullableString(item.recorded.risk)
      || !vector(item.derived_risk, risk)
      || !vector(item.impact, (rating) => rating === null
        || (typeof rating === "string" && ["negligible", "moderate", "major", "severe"].includes(rating)))
      || !(item.mitigation_status === null
        || (typeof item.mitigation_status === "string"
          && ["planned", "in_progress", "complete", "accepted_risk", "not_applicable"].includes(item.mitigation_status)))) return bad();
    if (item.complete && (item.problems.length > 0 || item.feasibility === null
      || !vector(item.derived_risk, (value) => value !== null && risk(value)))) return bad();
    const sourceIds = new Set<string>();
    for (const source of item.paths) {
      if (!record(source) || typeof source.id !== "string" || sourceIds.has(source.id)
        || !feasibility(source.feasibility) || typeof source.rating_source !== "string"
        || typeof source.used_for_ratings !== "boolean" || !strings(source.route_ids)) return bad();
      sourceIds.add(source.id);
    }
    for (const route of item.routes) {
      if (!record(route) || typeof route.id !== "string" || !strings(route.steps)
        || !feasibility(route.feasibility) || !vector(route.derived_risk, risk)
        || !strings(route.problems) || !strings(route.rating_paths)
        || !route.rating_paths.every((id) => sourceIds.has(id))) return bad();
    }
  }
  return value as unknown as RiskCalculation;
}

function label(value: string | null): string {
  if (value === null) return "Not recorded";
  const words = value.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}
function values(value: Vector<string | number | null>, missing = "Not calculated"): SafeHtml {
  return html`<ul>${CATEGORIES.map((category) => html`<li>${label(category)}: ${
    value[category] === null ? missing : label(String(value[category]))
  }</li>`)}</ul>`;
}
function problems(items: string[]): SafeHtml | string {
  return items.length ? html`<details><summary>Unresolved input details</summary><ul>${
    items.map((item) => html`<li>${item}</li>`)
  }</ul></details>` : "";
}

function invalidScope(item: Assessment): boolean {
  return item.damage_scenario === null || item.problems.some((problem) =>
    ["damage_scenario_scope_mismatch", "attack_path_scope_mismatch"].includes(problem));
}

function damageLinks(item: Assessment): string[] {
  return item.threat_damage_scenarios ?? (item.threat_damage_scenario ? [item.threat_damage_scenario] : []);
}

export function renderRiskCalculation(result: RiskCalculation, report: ModelReport): string {
  const names = new Map<string, string>();
  for (const item of [...report.threats, ...report.damageScenarios]) names.set(item.id, item.name);
  for (const risk of report.risks) {
    if (risk.id) names.set(risk.id, risk.name);
    if (risk.stakeholder) names.set(risk.stakeholder.id, risk.stakeholder.label);
  }
  for (const path of report.attackPaths) names.set(path.id, path.name);
  for (const path of report.attackPaths) for (const step of path.story.steps) names.set(step.id, step.name);
  const name = (id: string | null, fallback: string) => id === null ? fallback : names.get(id) ?? fallback;
  return html`<div class="calculated-risk">
<h4>Calculated risk vector</h4>
<p>Matrix: Annex H, Table H.8 example. This informative profile is not a universal ISO/SAE 21434 formula.</p>
<p>Safety, financial, operational and privacy results remain separate. The scenario shows the highest risk across its routes. Mitigation status does not lower the score.</p>
${result.assessments.length === 0 ? html`<p>No threats are recorded in this model.</p>` : html`
<div class="report-table-scroll"><table class="report-table"><caption>Calculated assessments and recorded inputs</caption>
<thead><tr><th scope="col">Threat and damage</th><th scope="col">Feasibility</th><th scope="col">Impact</th><th scope="col">Derived risk</th><th scope="col">Mitigation</th><th scope="col">Input status</th></tr></thead>
<tbody>${result.assessments.map((item) => html`<tr>
<th scope="row">${name(item.threat, "Threat")}
${item.id ? html`<div class="cell-note">Assessment: ${name(item.id, "Recorded assessment")}</div>` : ""}
${item.damage_scenario ? html`<div class="cell-note">Assessment damage: ${name(item.damage_scenario, "Damage scenario")}</div>` : ""}
${damageLinks(item).filter((id) => id !== item.damage_scenario).map((id) => html`<div class="cell-note">Threat-linked damage: ${name(id, "Damage scenario")}</div>`)}
${!item.damage_scenario && !damageLinks(item).length ? html`<div class="cell-note">Damage not recorded</div>` : ""}
<div class="cell-note">For ${name(item.for_stakeholder, "stakeholder not recorded")}</div><div class="cell-note">Path review: ${item.path_reviewed ? "Accepted" : "Not accepted"}</div>
<details><summary>Assessment identifiers</summary><dl><dt>Assessment</dt><dd>${item.id ?? "Not recorded"}</dd><dt>Damage</dt><dd>${item.damage_scenario ?? "Not recorded"}</dd><dt>Threat-linked damage</dt><dd>${damageLinks(item).join(", ") || "Not recorded"}</dd><dt>Stakeholder</dt><dd>${item.for_stakeholder ?? "Not recorded"}</dd></dl></details></th>
<td>${label(item.feasibility)}</td><td>${values(item.impact, "Not rated")}</td><td>${values(item.derived_risk)}</td>
<td>${label(item.mitigation_status)}</td><td>${item.id === null ? "Not assessed: no risk assessment recorded" : item.complete ? "Inputs available" : "Incomplete assessment"}
${item.problems.includes("damage_scenario_scope_mismatch") ? html`<p class="warning-note">Damage scope mismatch: the assessment damage differs from the threat-linked damage.</p>` : ""}
${item.problems.includes("attack_path_scope_mismatch") ? html`<p class="warning-note">Attack-path scope mismatch: the assessment paths differ from the threat-linked paths.</p>` : ""}${problems(item.problems)}</td>
</tr>`)}</tbody></table></div>`}
${result.assessments.map((item) => html`<details><summary>Routes for ${name(item.threat, "threat")}${item.for_stakeholder ? html` · ${name(item.for_stakeholder, "stakeholder")}` : ""}</summary>
<p>${item.id ? html`Assessment: ${name(item.id, "Recorded assessment")}` : "No risk assessment recorded"}. Damage: ${name(item.damage_scenario ?? item.threat_damage_scenario ?? null, "Not recorded")}.</p>
${item.routes.length === 0 ? html`<p>No attack routes are available.</p>` : html`<ol>${item.routes.map((route, index) => html`<li>
<strong>Route ${index + 1}</strong>: ${route.steps.map((id) => name(id, "Attack step")).join(" → ")}
<p>Route feasibility: ${label(route.feasibility)}</p>
${invalidScope(item) ? html`<p class="warning-note">Route risk values are withheld until the assessment damage and attack-path scope are valid.</p>` : values(route.derived_risk)}
${route.problems.includes("conflicting_route_ratings") ? html`<p class="warning-note">Conflicting recorded ratings. This route remains unresolved.</p>` : ""}
<p>Rating sources:</p>${route.rating_paths.length ? html`<ul>${route.rating_paths.map((id) => html`<li>${name(id, "Authored path")}: ${label(item.paths.find((path) => path.id === id)?.feasibility ?? null)}</li>`)}</ul>` : html`<p>No unambiguous route rating is recorded.</p>`}
${problems(route.problems)}
</li>`)}</ol>`}</details>`)}
${result.assessments.map((item) => html`<details><summary>Recorded ratings for ${name(item.threat, "threat")}${item.for_stakeholder ? html` · ${name(item.for_stakeholder, "stakeholder")}` : ""}</summary>
<p>Assessment feasibility as recorded: ${label(item.recorded.feasibility)}. Recorded risk text: ${item.recorded.risk ?? "Not recorded"}.</p>
${item.paths.length ? html`<ul>${item.paths.map((path) => html`<li><strong>${name(path.id, "Authored path")}</strong>: ${label(path.feasibility)}. ${path.used_for_ratings ? "Used for route ratings." : "Not bound to an individual route rating."}<div class="cell-note">Source: ${path.id} · ${path.rating_source}</div></li>`)}</ul>` : html`<p>No authored path ratings are available.</p>`}
</details>`)}
<p class="cell-note">Recorded ratings require human verification. Calculation does not approve a threat or change a review. Missing or conflicting inputs remain unresolved.</p>
</div>`.value;
}
