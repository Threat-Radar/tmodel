---
schema: "archdoc/v1"
id: DL-0077
title: "Review screens: projects, versions, review and rating of attack paths (#290)"
type: process
status: draft
version: "0.2.0"
date: "2026-11-27"
updated: "2026-12-02"
record: DL-0077
defers_to: ARCH-0001
bears_on: [R-011, R-018, R-019, DEC-003, DEC-006, DL-0068, DL-0073, DL-0074]
---

# DL-0077: the review screens

DL-0074 is #291's (#289), DL-0075 is #288's and DL-0076 is #236's, so this entry is DL-0077.

## Question asked

Issue #290: the frontend for human review and annotation of attack paths. Open an editable
model, select an attack path, review, annotate, accept or reject it as the backend permits,
update the permitted impact and feasibility ratings, save everything through one atomic
operation without losing input on any failure, and show every view refreshed from the saved
version with its recalculated risk. It is built on #291 (the #289 review backend), which is
built on #269 (#63's calculated risk), and follows #288's project workspace.

During the build the team's design for saving and reopening threat models was supplied, and
this entry follows it:

- **Home page:** under the welcome text, three large options with a line of explanation each:
  Import New Product (a threat model from an SBOM and a vulnerability scan), Open Existing
  Threat Model (a previously saved YAML file) and Open Existing Project (a project and its
  version history), built into #278's welcome screen.
- **A project is a local folder the user picks:** `original.yaml` (never changed),
  `project.json` and `versions/v001.yaml`, `v002.yaml`, and so on. The engine (#288) manages it
  and the app sees only ids.
- **The project view:** a header with the project's name and a version selector ("Version 4
  (Current)"); a side navigation of Model Report, Attack Paths, Graph, Risk Score and Review &
  Edit; and a Version History table of Version, Description, Risk summary and Date, where any
  older version can be viewed, read-only.
- **The flow:** Review & Edit, then "Save New Version", then everything reruns through the
  engine. A save never overwrites a version; a save from an out-of-date version is refused as a
  revision conflict.

The design's Import New Product entry point is its own screen, in its own files, in a pull
request stacked on this one (DL-0080). Until that lands, the home page shows the option as
coming soon.

## What was produced

All of it is frontend code in `apps/desktop/src/`, plus one engine test that generates a
fixture.

**Projects, versions and review (#290):**

- `review-contract.ts`: #289's request and response shapes, and parsers that refuse an answer
  naming another model, revision, threat or route. A revision loads the report, graph,
  effective attack paths, calculated risk and review-target inventory together. `review-client.ts`: getReviewContext, saveModelChanges and refreshModel, each a JSON
  POST with the host's bearer session. submitReview and saveRatings are not used: HUMAN_REVIEW.md
  says one Save uses saveModelChanges.
- `project-workspace.ts`: #288's two webview reads (`GET /workspace/models`,
  `GET /workspace/versions`) and the provider that joins them to the host's step.
  `project-host.ts`: the host step, behind one function, `hostProjectStep`, and the session probe.
- `project-controller.ts`: opens a project or a read-only file, loads a version with
  refreshModel and shows it in every view through `ModelSession`, and replaces every view from
  a save's answer. `revision-api.ts`: one version's views behind the engine's GET routes, in
  memory, so the existing report, Explore graph, risk panel and coverage providers read them
  without any project id reaching the approved-vector routes.
- `project-view.ts`: the project header, version selector, Version History table, side
  navigation and Risk Score page. `review-workbench.ts`, `review-render.ts` and
  `review-drafts.ts`: Review & Edit. `home-entry.ts`: the home page options.
- `desktop-projects.ts`: the wiring, two small subclasses (the attack-path view reports its
  path; the report says what a project version is) and the backend choice. `project-mock.ts`: a
  stand-in for the host, #288 and #289 built from the shared examples, for tests and for a Vite
  development server opened with `?projectSource=mock`. `project-screens.css`: the styles.
- `main.ts`: the wiring, every line of it on the desktop side of the existing browser-preview
  guard.
- Fixtures include the shared review contract, an accepted → rejected → accepted relationship,
  an imported model with an empty inventory and #288's workspace contract. The Python fixture
  test regenerates the review responses with the service and checks them for drift.

### How the acceptance criteria are met

- **Open, select, review, annotate, accept or reject, as permitted.** Open Existing Project and
  Open Existing Threat Model, and "Start a project" from an example or a read-only file, go
  through the host's step; the project's current version opens in every view. Review & Edit
  selects independently from `review_targets.routes` using the exact model, revision, threat
  and route IDs. The selection survives a save, version refresh or reopen when the route still
  exists. Review this path preselects the matching effective route. The workbench reads its
  context and shows each Assertion
  (subject, predicate, object, proposer, status), its reviews with rationale and annotation, and
  its history by version. Accept or reject with a rationale and an optional annotation;
  correcting one's own review sends its `review_id`. Each control appears only when
  `permitted_actions` allows it, only on a project's current version, and never on an older
  version or a read-only file.
- **Ratings in one atomic save.** Route feasibility (per authored path that owns exactly the
  route) and scenario impact (per risk assessment, safety, financial, operational and privacy)
  are separate sections that say which one applies to the route only and which to every route
  of the threat. Missing ratings, conflicting route ratings and routes without a route-specific
  path are flagged in words. The effective route's `rating_paths` must match the context
  `attack_paths`. Each edit is gated by the relevant `permitted_actions` field. An invalidated
  feasibility draft stays visible and is omitted explicitly from the save. "Save New Version"
  sends valid edits in one `saveModelChanges` request against the context revision.
- **Failures keep the input.** A draft is cleared only after the engine confirms the save.
  Validation errors are listed (and checked before sending); a revision conflict saves nothing,
  overwrites nothing and offers "Load Version N", which keeps the draft and marks it as made on
  the older version; permission and workspace failures stop saving until the review reloads; a
  save failure, an unreachable engine or an unreadable answer keep the draft and allow a retry.
- **Every view from the saved version.** A successful save replaces the report, attack paths,
  Explore graph, requirements, Risk Score and review-target inventory from one revision,
  reloads review context and updates version history. Superseded context requests are canceled.
  After a lost response, recovery checks the first successor of the submitted revision.
  It clears independently confirmed edits and keeps the rest for inspection. Authored path
  properties can confirm a saved feasibility rating even if the saved review made the route
  inactive.

### Choices open to review

- **Review & Edit is the attack-path view with the review form open.** The issue puts the
  controls in the existing attack-path view and the team's design gives Review & Edit its own
  place in the side navigation. An effective path diagram stays visible when it matches the
  selected model, revision, threat and path. A shared path's diagram is only shown beside
  the threat it depicts. The diagram fits once its panel has measurable dimensions.
  An inactive target opens in the same page with a compact explanation
  of its exclusion from effective attack paths and risk, its recorded decisions and correction
  controls. An imported model with an empty inventory has a short empty state.
- **The Version History table is a disclosure under the project header,** so it is one click
  away from every page.
- **A version's risk summary** is, per impact category, the highest value the engine derived
  across the version's assessments, with the engine's own category names and the number of
  assessments, or the summary a version recorded when it groups derived risk by category.
  The workspace records a version description and calculated-risk summary in the atomic save.
  When version history is unavailable, the app can still show the confirmed revision and its
  response views.
- **One draft per route,** because #289's save request names one threat and route. Drafts on
  other routes are kept and counted, live in memory only, and survive a version change or closing
  the project; the page asks before it unloads with any unsaved, where the webview shows that
  prompt. Discarding asks for a second press.
- **Save New Version uses `aria-disabled`,** so it keeps focus and explains itself when pressed
  with nothing to save. While a save runs the form, the version selector and Close are disabled
  and a double press sends one request.
- **The browser preview is unchanged.** Every desktop module is reached only through the
  existing `preview` guard, and the styles are added at run time (`?inline`), so the Pages bundle
  is byte for byte the committed one (`render_app.py --check`). The development mock and its
  notices are also left out of production builds.
- **The report header of a project version** says "Threat model · Project version" and that a
  review saved in a project is not the sponsor's acceptance of a proposal; the shared renderer
  calls every model example data, which stays true for the bundled models and the preview.
- **Read-only files** show as "Opened file", with "Start a project from this file".
- **"Get started" stays** beside the three new options, so the example models and the Library
  remain one click from the home page.

## Native transport

The frontend uses #291's `project_host_session` and `project_host_step` commands.
The Rust host chooses files and folders and sends project operations on the same socket it
proved. Imported YAML is staged outside the destination. The packaged engine starts with
`--projects --enable-import` when host credentials are available. Workspace reads and review
POST requests still use the verified webview HTTP session.

Paria's follow-up is to expose operation-specific native transport for
`GET /workspace/models`, `GET /workspace/versions`, `POST /reviews/context`,
`POST /reviews/refresh` and `POST /reviews/changes`. The native interface needs to keep the
bearer in Rust, reuse the verified connection and cancellation infrastructure, and return the
HTTP status and structured response body including `current_revision` and validation fields.
An interrupted save must preserve uncertain-outcome recovery without retrying automatically.
#296 already provides native import. #305's adapters still require production AI commands,
launcher activation and authenticated, revision-checked proposal persistence.

## Final integration checks

#295 was verified on #291 at `898f9c85314dd9e2d238519f7e14147967e0ff30`, which includes
main at `aff8d9acc1b3db98159352999c19d13324a55b4e` and merged #303. Its frontend changes
remain unstaged on `feat/290-review-screens`. The backend and downstream branches were combined
in temporary checkouts.

- TypeScript and the production build passed. All 881 #295 frontend tests passed,
  including the Chrome layout, popover-focus and light/dark contrast checks outside the
  command sandbox.
- The regenerated review fixture and the review, workspace, import, AI and packaged-engine
  checks passed together in a clean run of 402 engine tests. Preview freshness and all 40
  publishing tests passed. Internal links, identities, Ruff, Rust formatting and whitespace
  checks passed. Architecture validation reported 30 documents and 0 errors.
- The optimized Apple Silicon app launched from the extracted ZIP and started its bundled
  engine without a manual Python process. The native rehearsal covered welcome entry, a
  read-only file, project creation and reopening, Model Report, Graph, Library, Attack Paths,
  Risk Score, version history and historical read-only controls. Review, rationale, annotation,
  feasibility and impact saved as new versions. Safety risk increased from 3 to 5 after the
  feasibility edit, disappeared from the effective route after rejection, and returned to 5
  after reopening and correcting the rejected Assertion. The review form remained usable in
  light and dark appearance at 1280 and 910 points. Quitting released the engine port.
- The combined #296 app used native import with an Alpine SBOM and matching Grype scan, then
  created and reopened a project with an empty review inventory. The 84 targeted frontend and
  32 engine tests passed. The unified server retains project and import connection proof and
  per-server import configuration.
- In the temporary #305 composition, the regenerated fixture passed its drift check and the
  production build passed. The handoff uses the saved revision's inventory, matches its exact
  threat and route, and fits a diagram only for a matching effective target. The full frontend
  run passed 967 of 968 checks and the isolated replay/contract run passed all 83. The remaining
  Chrome popover-focus check reproduced at 700 px on retry. Its HTML, stylesheets and probe are
  byte-identical to the #295 integration, where the full suite passed. The light/dark contrast
  checks passed. Nineteen native tests passed in the combined tree.

The rehearsal used an ad-hoc signed local ZIP. Ty's release gate remains a Developer ID-signed
and notarized DMG with a clean download and Gatekeeper launch check.

## What a human accepted

- @Clovier, 2026-11-27: took over #290 and asked for it to be built ("start on 288, 290, and
  236"; "can we start the review screens as well?"); the wording and code are Claude Code's
  draft until the pull request review accepts them.

The team's design was supplied during the build as the agreed design; the screens built from it
are the agent's draft until the pull request review accepts them.

## What was rejected, and why

No human has rejected anything in this entry yet. The agent set these approaches aside:

- **Regenerating the browser preview.** It would add a new bundle to `docs/app/` that every
  other preview-changing pull request would conflict with, and the preview has no projects.
- **Reading a version's views from `GET /workspace/model`.** It returns the YAML document, not
  the engine's views; refreshModel returns the views and review inventory from one revision.
- **Retrying a conflicting save on the newer version automatically.** That would apply changes
  made against an older version on top of a newer one the reviewer has not seen.

## Follow-ups

Requirements coverage for a project version uses the frontend fallback, whose notice still
calls the model an example. Native transport and release work are listed above.
