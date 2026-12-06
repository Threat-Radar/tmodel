import type { AiDraft } from "./ai-contract";
import { html } from "./safe-html";

function countLabel(count: number, label: string) {
  return html`<span><strong>${count}</strong> ${label}${count === 1 ? "" : "s"}</span>`;
}

export function renderAiOverview({ summary }: AiDraft) {
  return html`<span class="ai-proposed">AI-proposed</span>
    <div class="ai-counts">
      ${countLabel(summary.attack_paths, "path")}
      ${countLabel(summary.threat_instances, "threat")}
      ${countLabel(summary.attack_steps, "step")}
    </div>`;
}

export function renderAiPreview({ paths, warnings, generated_by: provenance }: AiDraft) {
  return html`
    <p class="ai-muted">Human review and ratings happen in Review &amp; Edit.</p>
    ${warnings.length ? html`<div class="ai-warnings"><strong>Generation warnings</strong>
      <ul>${warnings.map((warning) => html`<li>${warning}</li>`)}</ul></div>` : ""}
    <div class="ai-paths">
      ${paths.map((path, index) => html`<details class="ai-path" data-path-id="${path.id}"${index === 0 ? html` open` : ""}>
        <summary>
          <span class="ai-path-number">${index + 1}.</span>
          <span>${path.name}</span>
          <span class="ai-path-status">Proposed</span>
        </summary>
        <div class="ai-path-body">
          <dl class="ai-fields">
            <dt>Threat</dt><dd title="${path.threat}">${path.threat_name ?? path.threat}</dd>
            ${path.damage ? html`<dt>Damage scenario</dt><dd>${path.damage}</dd>` : ""}
          </dl>
          ${path.steps.length ? html`<h3>Attack steps</h3><ol class="ai-steps">
            ${path.steps.map((step) => {
              const cwe = step.weakness?.match(/(?:^|:)cwe-([0-9]+)$/i);
              return html`<li data-step-id="${step.id}">
                <span>${step.name}</span>
                ${step.component || step.weakness || step.capec ? html`<div class="ai-step-meta">
                  ${step.component ? html`<span class="ai-component" title="${step.component}">${step.component.replace(/^component:/, "")}</span>` : ""}
                  ${step.weakness ? html`<span class="ai-ref" title="${step.weakness}">${cwe ? `CWE-${cwe[1]}` : step.weakness}</span>` : ""}
                  ${step.capec ? html`<span class="ai-ref">${step.capec}</span>` : ""}
                </div>` : ""}
              </li>`;
            })}
          </ol>` : ""}
        </div>
      </details>`)}
      ${paths.length ? "" : html`<p>No attack paths were proposed for this version.</p>`}
    </div>
    <div class="ai-provenance">
      <span>Model <strong>${provenance.model}</strong></span>
      <details>
        <summary>Model Details</summary>
        <dl class="ai-fields">
          <dt>Digest</dt><dd><code>${provenance.digest}</code></dd>
          <dt>Prompt</dt><dd><code>${provenance.prompt}</code></dd>
          <dt>Generation time</dt><dd>${provenance.seconds} s</dd>
          <dt>Attempts</dt><dd>${provenance.attempts}</dd>
        </dl>
      </details>
    </div>`;
}
