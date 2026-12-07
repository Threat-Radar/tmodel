# tmodel

tmodel is a desktop app for **threat modeling**: working out how an attacker
could harm a product, how bad that would be, and what stops it. Give it a
product's software bill of materials (SBOM) and a vulnerability scan, and it
builds a starter threat model of the product's parts and their known
vulnerabilities. A local AI model can then draft attack paths from those
vulnerabilities for you to follow, review and score. Everything runs on your
own computer.

**Download:** [tmodel for macOS (Apple Silicon)](https://github.com/Threat-Radar/tmodel/releases/download/latest-main/tmodel_macos_aarch64.dmg) ·
[latest test build](https://github.com/Threat-Radar/tmodel/releases/tag/latest-main) ·
**Try it in a browser:** [example models](https://threat-radar.github.io/tmodel/app/) ·
**Project site:** [threat-radar.github.io/tmodel](https://threat-radar.github.io/tmodel/) ·
[bibliography](https://threat-radar.github.io/tmodel/bibliography/)

> **A threat model proves nothing on its own.** An AI-generated attack path is a
> hypothesis until a person with domain knowledge accepts it. Human review,
> annotation and impact judgement are built in, not an afterthought.
> See [`spec/ARCH-0001`](spec/ARCH-0001-threat-model-architecture.md).

**On this page:** [Use the app](#use-the-app) ·
[Try it in five minutes](#try-it-in-five-minutes) ·
[Take over the project](#take-over-the-project) ·
[What the model tracks](#what-the-model-tracks) ·
[Where to read more](#where-to-read-more)

tmodel started as a one-semester senior team project. It extends the 2025
*Threat Radar* master's work (container and dependency analysis,
[`Threat-Radar/tradar`](https://github.com/Threat-Radar/tradar)) and reuses the
[`library`](https://github.com/Threat-Radar/library) knowledge graph.

## Use the app

### New here? Take the tour

The first time you open tmodel, it asks whether you'd like a quick tour. Say
yes, and small bubbles point out each part of the screen, one at a time. It
takes about a minute.

You can take the tour again any time from **Help**. Help is in the menu at the
top of the window, and in a project's side menu. It also has the steps below,
the words tmodel uses and fixes for common problems.

### Model your own product, step by step

1. **Import it.** On the home screen, choose **Import New Product**. Pick your
   product's SBOM: [Syft](https://github.com/anchore/syft)'s CycloneDX JSON, the
   list of software parts in a container image. If you have one, add a
   [Grype](https://github.com/anchore/grype) vulnerability scan of the same image.
   The AI in step 4 drafts attack paths from the vulnerabilities the scan finds,
   so it needs one.
2. **Create the project.** Check the import report, name the project, choose
   **Create project** and pick an empty folder for it. A folder that already
   has files in it is refused. The project opens at Version 1.
3. **Read the report.** **Model Report** shows what the import found: the
   product, its software parts and, if you added a scan, their known
   vulnerabilities. An imported model has no threats or attack paths yet, so
   **Attack Paths** and **Risk Score** start out empty.
4. **Draft attack paths with AI.** Choose **Suggest Attack Paths**, then
   **Generate Proposals**. The AI drafts from the scan's vulnerabilities, so an
   import without a scan gives it nothing to draft from. Preview the drafts and
   choose **Save New Version** to keep them. They count only after a person
   accepts them in **Review & Edit**. See [AI suggestions](#ai-suggestions) for
   the one-time setup.
5. **Follow the attack paths.** **Attack Paths** draws each one step by step,
   from the attacker's first move to the damage.
6. **Review and rate.** In **Review & Edit**, accept or reject each path, giving
   a rationale, and rate how feasible each route is. Then rate the impact: choose
   a damage scenario and a stakeholder (or **No stakeholder**) and rate how bad
   the damage would be for safety, financial, operational and privacy.
   **Save New Version** keeps your decisions.
7. **Check the risk.** **Risk Score** gives a risk from 1 (lowest) to 5
   (highest) for each of those four kinds of damage. It looks up the feasibility
   and impact ratings in the example risk table of ISO/SAE 21434 (Annex H); the
   standard offers that table as an example and doesn't require it. When a threat
   has more than one route, the most feasible one counts. Vulnerability scores
   (CVSS) and mitigation status don't change the number, and anything left
   unrated stays unresolved: tmodel never fills in a rating for you. The details
   are in [`engine/RISK.md`](engine/RISK.md).

Just looking around? Choose **Explore Example Models** on the home screen to open the
built-in example models, or try them in the
[browser preview](https://threat-radar.github.io/tmodel/app/), no install needed.
Coming back to your work? Choose **Open Existing Project** and pick the project's
folder.

### The pages at a glance

| page | what it shows |
|---|---|
| **Model report** | A plain summary: what the product contains, its threats and their risk |
| **Attack paths** | One drawing per attack, from the first step to the damage, with its mitigations |
| **Explore graph** | Every object and link in the model, mostly for people who build models |
| **Library** | Reference catalogs: CWE weaknesses, CAPEC attack patterns, security requirements and SDL practices |
| **Risk Score** | In a project: the risk of the version on screen, from 1 to 5 for each kind of damage |
| **Review & Edit** | In a project: your decisions and ratings, saved as a new version |
| **Version history** | In a project: every saved version, with its description, risk summary and date |
| **Help** | How-tos, a glossary, troubleshooting and the tour |

A few things that are good to know:

- **Nothing is overwritten.** Every save makes a new version of the project.
  Older versions are read-only, so you can always look back.
- **AI drafts are proposals.** They count only after a person accepts them in
  Review & Edit.
- **It stays on your computer.** The app's engine listens only on
  `127.0.0.1:47811`, and the AI runs on your Mac through Ollama.

### AI suggestions

The macOS app can ask a local AI model to draft attack paths for a project.
It's how an imported product gets its first ones, drafted from the
vulnerabilities its scan found.

1. Install and open [Ollama for macOS](https://ollama.com/download). Ollama
   needs [macOS 14 or newer](https://docs.ollama.com/macos).
2. In Terminal, run `ollama pull qwen3.5:9b`. Allow about 8 GB of disk space for
   the [model download](https://ollama.com/library/qwen3.5:9b), plus room for
   Ollama and your projects. A Mac with 16 GB of memory or more is recommended.
3. If you started `tmodel serve` in a terminal, stop it first. Otherwise the app
   uses that engine instead of starting its own, and a plain `tmodel serve` has
   import, projects and AI turned off. Then open the tmodel app, open a project,
   go to **Attack Paths** and choose **Suggest Attack Paths → Generate Proposals**.
4. Preview the drafts and choose **Save New Version**. If the save's outcome is
   uncertain, choose **Check Save Outcome**; tmodel also checks again when it
   reopens the project after a restart.
5. In **Review & Edit**, make the human judgements. For the first **Scenario
   impact** assessment, choose a damage scenario and a stakeholder (or **No
   stakeholder**), then rate at least one category. Route feasibility and review
   decisions are separate inputs. Anything left unrated stays unresolved in the
   calculated risk.

The engine refuses cloud models, so prompts never leave your Mac. The details
are in [`engine/AI_PROPOSALS.md`](engine/AI_PROPOSALS.md).

## Try it in five minutes

### Download the desktop app (macOS, Apple Silicon)

1. Download the [latest `.dmg`](https://github.com/Threat-Radar/tmodel/releases/download/latest-main/tmodel_macos_aarch64.dmg).
   Its name on the [release page](https://github.com/Threat-Radar/tmodel/releases/tag/latest-main)
   includes the source commit.
2. Open it and drag `tmodel.app` to Applications. No Python, Node.js or Rust is
   needed to run it: the engine, the example models and the reference library
   all come inside the app.
3. The first time, macOS may refuse to open it because it isn't signed with a
   Developer ID yet. Open **System Settings → Privacy & Security**, click
   **Open Anyway** next to tmodel and confirm. You only do this once per download.
4. Wait for **connected to local engine**, then take the tour.

These are development builds for Apple Silicon Macs only; there are no Windows or
Linux installers. [CONTRIBUTING §10](CONTRIBUTING.md) explains how to check a
download's checksum and build provenance.

### Run from source in a browser (macOS or Linux)

You need Git, Python **3.11, 3.12 or 3.13** (the versions CI tests) and Node.js
**22 LTS** with npm. The commands below use Python 3.13; use `python3.11` or
`python3.12` if that's what you have. This way needs no Rust and no native build,
but projects, import and AI need the desktop app.

In a first terminal:

```sh
git clone --recurse-submodules https://github.com/Threat-Radar/tmodel
cd tmodel
python3.13 -m venv engine/.venv
engine/.venv/bin/python -m pip install -e ./engine
(cd apps/desktop && npm ci)
engine/.venv/bin/tmodel serve
```

Leave the engine running. In a second terminal, from the same folder:

```sh
(cd apps/desktop && npm run dev)
```

Then open one of these:

| view | URL |
|---|---|
| Home screen | <http://localhost:1420/> |
| Software example (mvp-01) | <http://localhost:1420/?file=mvp-01-software-doc-service.yaml#graph> |
| Automotive example (mvp-02) | <http://localhost:1420/?file=mvp-02-automotive-ecu.yaml#graph> |

`file` picks the example and `#graph` opens the graph tab. Select a node for its
details and use **Highlight attack path**. In mvp-02, the infotainment pivot is
marked **Rejected** and the diagnostic path is recorded as accepted. In
**Library**, search for `21434` to find reference records.

For an existing clone, run `git submodule update --init library` and reinstall
the engine and app dependencies after pulling. Stop each server with **Ctrl+C**.
The engine listens only on `127.0.0.1:47811`; the development app uses port `1420`.

### Check the engine from the command line

With the engine running, in another terminal at the repository root:

```sh
engine/.venv/bin/tmodel health
engine/.venv/bin/tmodel paths spec/vectors/mvp-02-automotive-ecu.yaml
engine/.venv/bin/tmodel paths spec/vectors/mvp-02-automotive-ecu.yaml --goal threat-instance:infotainment-pivot --json
```

`tmodel --help` lists every command, including `import-sbom`, `risk` and `ai-paths`.

## Take over the project

This part is for the next team. It's the short version; the details live in
[`CONTRIBUTING.md`](CONTRIBUTING.md), and the reasoning behind each piece lives in
[`spec/`](spec/) and [`design-log/`](design-log/).

### How the pieces fit together

```
tmodel desktop app (apps/desktop)
 |- window: TypeScript UI in a Tauri shell (Rust)
 '- starts the engine (engine/, Python) and talks to it
     |- local API on 127.0.0.1:47811, which the `tmodel` CLI uses too
     |- reads the example models (spec/vectors/) and the reference library (library/)
     |- saves projects as folders on disk, one version per save
     '- asks Ollama on this Mac for the optional AI drafts

browser preview (docs/app/): the same UI, reading published example data instead of an engine
```

So the engine does the real work: loading models, finding attack paths,
calculating risk, importing SBOMs and running the AI drafts. The window is a
client of the engine's local API, and so is the CLI. The browser preview is the
same frontend reading published example data instead of a live engine.

### Where things live

```
apps/desktop/  the desktop app: TypeScript frontend (src/) and Rust/Tauri shell (src-tauri/)
engine/        the Python engine, local API, CLI and tests; its *.md files explain each feature
spec/          ARCH, ADR, MAP: the object model and architecture (the source of truth)
spec/schema/   the threat-model schema
spec/vectors/  the example threat models, also the regression contract
project/       PLAN, BACKLOG, PROC, DECISIONS, GLOSSARY: how the project is run
research/      versioned research reports; their references live in library/
library/       submodule -> Threat-Radar/library, the reference knowledge graph
design-log/    the AI-assisted design record: what was produced, accepted and rejected
docs/          the GitHub Pages site, generated by bin/publish-site and render_app.py (only the landing page is hand-written)
prototype/     throwaway spikes; never ships
bin/           helper scripts: wt (worktrees), build-engine, build-dmg-local, validate-archdoc
```

### Set it up

1. Clone with the library: `git clone --recurse-submodules https://github.com/Threat-Radar/tmodel`
   ([CONTRIBUTING §8](CONTRIBUTING.md)).
2. Follow [Run from source in a browser](#run-from-source-in-a-browser-macos-or-linux)
   above to get the engine and the app running.
3. For the native app and the `.dmg`, install Xcode command-line tools and Rust,
   then follow [CONTRIBUTING §10](CONTRIBUTING.md): `bin/build-engine`, then
   `(cd apps/desktop && npm run tauri dev)`. `bin/build-dmg-local` builds a
   `.dmg` to look at, in about 3 minutes.

### Checks to run before a pull request

These are the checks CI runs. Run the ones for the parts you changed:

```sh
bin/validate-archdoc                                     # document front matter
(cd engine && .venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/pytest -q)
(cd apps/desktop && npm run typecheck && npm test && npm run build)
(cd apps/desktop/src-tauri && cargo fmt --check && cargo clippy --all-targets -- -D warnings && cargo test)
engine/.venv/bin/python docs/publishing/render_app.py    # after changing the app: rebuilds the browser preview in docs/app/
```

CI fails a pull request whose `docs/app/` no longer matches the app, so commit the
rebuilt preview with the change. The engine's lint needs the `dev` extras:
`pip install -e "engine[dev]"`.

### How the team works

- **One branch per change, in its own worktree.** `bin/wt new feat/<short-name>`
  makes a separate working copy, so parallel work never collides
  ([CONTRIBUTING §2 to §3](CONTRIBUTING.md)).
- **Pull requests need one approving review** and a passing `archdoc` check.
  Say what changed, why, how you tested it and which deliverable it serves.
- **Write a design-log entry** (`design-log/NNNN-slug/`) for AI-assisted work, in
  the same change: the question, what was produced, and what a person accepted
  or rejected and why. The rejections are the evidence.
- **Decisions stay open until an ADR accepts them.** Every `DEC-*` in
  [ARCH-0001](spec/ARCH-0001-threat-model-architecture.md) is open unless an
  `ADR-NNNN` file accepts it. Don't build on one that is still open.
- **No real names in the repo.** It's public, so refer to people by GitHub id or
  role ([`CLAUDE.md`](CLAUDE.md) has the full list of rules).
- **Agents follow the same rules.** [`CLAUDE.md`](CLAUDE.md) is written for
  them and for people.

### Known limits

- Builds are for **Apple Silicon Macs only**, and they're not signed with a
  Developer ID or notarized yet, so macOS asks once before opening them.
- So far the full import-to-review flow has been rehearsed mainly with one real
  product's SBOM, an Alpine Linux container image. Testing with more real
  products is next.
- AI drafts need Ollama and about 8 GB of disk space, and work best with 16 GB of
  memory or more.
- The browser preview shows the example models only: no import, projects,
  Review & Edit or AI.

### Open work

The [issues](https://github.com/Threat-Radar/tmodel/issues) list everything open.
The main threads are:

- next steps for SBOM import ([#287](https://github.com/Threat-Radar/tmodel/issues/287));
- a vulnerabilities (CVE) table in the app ([#235](https://github.com/Threat-Radar/tmodel/issues/235));
- the governed TARA pilot ([#178](https://github.com/Threat-Radar/tmodel/issues/178));
- the AI threat model research lanes ([#71](https://github.com/Threat-Radar/tmodel/issues/71)).

## What the model tracks

The logical model covers these concepts. The accepted core type system is
recorded in ADR-0010, amended by ADR-0011 and ADR-0012; the decision table in
[`spec/ARCH-0001`](spec/ARCH-0001-threat-model-architecture.md) shows which
decisions are accepted and which are still open.

| node | what it is | maps to |
|---|---|---|
| **Asset** | what damage happens to | |
| **Component** | a part of the system (container, dependency, source module) | SBOM, composition |
| **Weakness** | a *class* of flaw | **MITRE CWE** |
| **Vulnerability** | a concrete instance of a weakness | **CVE / NVD** |
| **Threat** | an adverse action against an asset | |
| **Attack step** | one atomic action an attacker takes | |
| **Attack path / chain** | an ordered set of attack steps leading to damage | drawn as a graph |
| **Mitigation** | a control that reduces a threat | tracked per product |
| **Risk score** | feasibility, impact, mitigation status and derived risk | ISO/SAE 21434 composite vector; Common Criteria display-only (ADR-0006) |
| **Review** | a person's verdict and assigned impact on any node | |
| **Product / family** | what a generic threat is mapped onto | |

Edges are **typed** (`exploits`, `mitigated_by`, `instance_of`, `step_of`,
`reviewed_by`, `applies_to_product` and more). That is what makes the graph
queryable, for example *"every unmitigated attack path bearing on asset X in
product Y."*

### Why track weaknesses and vulnerabilities, not just threats

A threat is a judgement; a weakness (CWE) and a vulnerability (CVE) are
catalogued facts. Keeping them as separate, linked nodes makes room to:

- **integrate MITRE CWE and automate NVD/CVE lookups**, instead of hand-listing risks;
- carry a **per-product mitigation status**, since the same weakness can be
  mitigated in one product and open in another member of the same family;
- answer the lifecycle question **"is this weakness still mitigated in product X?"**
  as the design changes, instead of rebuilding the model each release.

This part of the graph grows fastest, so the schema ([`spec/schema/`](spec/schema/))
and the `library` (which ingests CWE, CAPEC and NVD as reference data) treat
weaknesses and vulnerabilities as **durable, versioned, cross-linked** records, not
throwaway scan output. ARCH-0001 tracks this as R-010 (CWE/CVE mapping and NVD
automation) and R-021 (mitigation lifecycle). The embedded-store direction is
accepted in ADR-0008; automated CWE/NVD integration is still tracked under DEC-008.

## Where to read more

| document | what it is |
|---|---|
| [`spec/ARCH-0001`](spec/ARCH-0001-threat-model-architecture.md) | **The architecture, and the source of truth.** Read it first; its decision table links the accepted ADRs |
| [`CONTRIBUTING.md`](CONTRIBUTING.md) | Branches, worktrees, pull requests, review, toolchain and releases |
| [`CLAUDE.md`](CLAUDE.md) | The rules for agents and people |
| [`engine/AI_PROPOSALS.md`](engine/AI_PROPOSALS.md) | How AI drafts are made, limited and saved |
| [`engine/HUMAN_REVIEW.md`](engine/HUMAN_REVIEW.md) | How human review is recorded |
| [`engine/RISK.md`](engine/RISK.md) | How risk is calculated |
| [`engine/MODEL_WORKSPACE.md`](engine/MODEL_WORKSPACE.md) | How projects and their versions are stored |
| [`project/PLAN-0001`](project/PLAN-0001-project-plan.md) | The semester plan, increments and demo |
| [`project/BACKLOG-0001`](project/BACKLOG-0001.md) | Tasks (`T-NNN`) |
| [`project/DECISIONS-0001`](project/DECISIONS-0001.md) | The decision register; ARCH-0001 and the ADRs say which decisions are accepted |
| [`project/PROC-0001`](project/PROC-0001-team-coordination.md) | Team lanes, and which repo to open for which work |
| [`research/0001-threat-modeling-landscape`](research/0001-threat-modeling-landscape/report.md) | The first research report: the competitive landscape |

### The library is a submodule

`library/` is a fork of [`m-of-n/library`](https://github.com/m-of-n/library) in
the Threat-Radar org, pinned to a commit so a report's bibliography, and its CWE,
CAPEC and NVD reference records, can be reproduced as `library@<commit>`. Growing
it is a named deliverable. **Never work inside `library/`** from this checkout
(it's on a detached HEAD); open the `library` repo directly and use its own
branches. See [CONTRIBUTING §3](CONTRIBUTING.md).
