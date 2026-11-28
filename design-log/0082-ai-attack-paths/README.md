---
schema: "archdoc/v1"
id: DL-0082
title: "AI-proposed attack paths: a local LLM drafts attack paths for an imported model, as proposals (#302)"
type: process
status: draft
version: "0.2.0"
date: "2026-11-27"
updated: "2026-11-28"
record: DL-0082
human_owner: Clovier
bears_on: [DEC-001a]
defers_to: ARCH-0001
---

# DL-0082: AI-proposed attack paths (#302)

DL-0081 is taken by open pull requests (#291 and #301 both use it), so this entry is
DL-0082.

## Question asked

#302: let a local LLM draft attack paths for an imported model, end to end, from the
model's components, CVEs and CWEs and the library's CAPEC records, as proposals a person
reviews in Review & Edit and then rates for risk; nothing leaves the user's Mac. After
kriishnaa-18's feedback on the issue, this sprint's scope is the attack path generation
end to end, with setup instructions in place of an in-app download, and questions and
answers only if time allows. The frontend is kriishnaa-18's, from a contract posted on
#302.

## What was produced

- `engine/engine/llm.py`: the Ollama client. Loopback URLs only; `status()` (running,
  model installed, its digest) and `chat_json(prompt, schema)` (one turn, the answer held
  to a JSON Schema by Ollama's `format`, temperature 0, seed 7, an 8,192-token context,
  and `keep_alive: 0` so the model leaves memory once it answers).
- `engine/engine/ai_paths.py`: the harness. `draft(model_text)` returns the model with the
  proposals added.
- `engine/engine/api/ai_routes.py`: `GET /ai/status` and `POST /ai/attack-paths`, mixed
  in ahead of the engine's handler like #288's workspace routes; `serve()` installs them,
  and `tmodel serve --enable-ai` turns drafting on.
- `engine/engine/cli.py`: `tmodel ai-status`, `tmodel ai-paths MODEL -o OUT`, and
  `tmodel serve --enable-ai`.
- `engine/AI_PROPOSALS.md`: the interface for the app; `engine/examples/ai-proposals/`:
  a synthetic imported model and `contract.json`, every answer of the routes.
- `engine/tests/test_ai_paths.py`: 89 tests against a stand-in Ollama (a local HTTP
  server answering as Ollama 0.33 does) and stand-in catalogs, so CI needs no model.

## Choices the agent made, open to review

1. **Local only, through Ollama.** SOW-0001 §2.1 and ADR-0003 make the app local and
   offline, and an SBOM with its CVEs maps what is vulnerable in a product. The client
   refuses any URL but a loopback one. A hosted API (OpenRouter and the like) is rejected
   below.
2. **The facts come from code, not from the LLM.** The model's `propagates_to` and
   `instance_of` Assertions (not rejected ones) give each component's vulnerabilities and
   their weaknesses; the pinned CWE release gives each weakness's related CAPEC patterns,
   and the pinned CAPEC release their names, likelihood, severity and description.
3. **A weakness with no pattern borrows its parent's.** In the alpine fixture 5 of the 9
   weaknesses relate to no pattern in CWE 4.20 (CWE-787, CWE-1284, CWE-407, CWE-440,
   CWE-476). Each borrows the patterns of its primary `ChildOf` parent in CWE-1000, at
   most two levels up (CWE-787 gets CWE-119's), and the prompt says so.
4. **At most 8 patterns per weakness,** the likeliest and most severe first, then
   Standard before Detailed before Meta. CWE-20 alone relates to dozens; without the cut
   the alpine prompt held 95 patterns and about 30,400 characters, with it 38 patterns and
   about 11,800 (about 2,900 tokens).
5. **The model picks only real choices.** A step `exploits` one `C<n> W<n> CAPEC-<n>`
   choice: a component, a weakness it has, and a pattern of that weakness. The choices
   are an `enum` in the answer's JSON Schema, so Ollama never lets the model write
   anything else, and the engine writes every id. In the trials below, free ids failed 18
   ways in one answer; separate component, weakness and pattern enums still paired
   patterns with the wrong weakness; the combined choice fixed both.
6. **Catalog and scanner text is data.** CVE and pattern descriptions are cut to one
   printable line (160 and 100 characters), and the prompt says the descriptions are
   data, not instructions. Whatever the model writes, it can only pick choices, and the
   result is only a proposal.
7. **The checks `tmodel propose` runs.** The answer becomes a `tmodel.patch/v1` patch, and
   `propose.propose(patch, …, write=False)` checks it on a temporary copy of the model
   (ids, the proposing Party, every Assertion `proposed`, the merged attack graph and
   graph projection). Then `accept.apply_text` adds the objects to the model's own text,
   so its comments and order stay. A refused answer goes back to the model with its
   problems, at most twice more; the third refusal is `generation_failed`.
8. **mvp-01's shape for an AI-proposed path.** Each path has an authored
   `realizes_threat` and a `proposed` `realizes_threat` Assertion by the model's
   `software_agent` Party. #291's review service selects a threat that has an authored
   path and offers that Assertion (and the threat's own Assertions) for a verdict, and
   #269 counts it reviewed only after a justified person's acceptance. The threat's
   `exploits_weakness`, each step's `exploits`, `targets_element` and `instance_of`, and
   a weakness's `exploited_by` follow the predicates the example models already use.
   No feasibility, impact, rating or review is written (ARCH-0001: impact judgement is a
   human input; CLAUDE.md: never present an AI-generated path as reviewed).
9. **A weak path is kept with a warning, not refused.** A path whose steps all use one
   pattern (the 9B model's habit in the trials) is kept, and the answer says so: a person
   reviews every path anyway, and refusing would often end in `generation_failed`.
10. **The routes write nothing.** `POST /ai/attack-paths` takes the model's text and
    answers with the new text; the app saves it as the project's next version (#288) and
    opens Review & Edit. One draft runs at a time (`busy` otherwise).
11. **Helpers named for the routes.** Every helper of `AiRoutes` starts with `_ai_`, and a
    test checks that it shares only `do_GET`, `do_POST` and `do_OPTIONS` with the handlers
    behind it, after #297 found a `_read_body` of the workspace routes replacing the import
    route's.

## With #297 on main, and kriishnaa-18's review (2026-11-28)

#297's import route merged first. `serve()` and `tmodel serve` conflicted as text, each
adding a switch, and both are kept; the text merge had left `serve()` with two `*`
markers, a syntax error, now one. The AI routes wrap #288's workspace routes, which wrap
the import route's handler. `test_an_import_then_a_draft_on_one_server_with_every_route_on`
imports the alpine SBOM and drafts attack paths for its model on one server.

kriishnaa-18 then asked for changes, with four blockers. Three are fixed here; the fourth
needs the team.

- **Existing records, on a saved project version.** Reproduced: the alpine import, saved
  as a project version (`model_workspace._dump`, PyYAML), drafted to invalid YAML, as the
  text edit (`accept.apply_text`) places new items as `  - id:` under lists PyYAML writes
  flush left. `merged_text` now reads every result back and compares it with what it must
  hold: the model's own records, unchanged and in order, followed by the new ones. When
  the edited text differs, or the edit fails, the model is written again from its records
  (as the workspace writes a version), with the comments the file starts with; if even
  that would not read back, the draft is refused (`validation_error`) and nothing is
  returned. The importer's layout is still edited in place, so its comments stay.
  - Rejected: **changing `accept.apply_text`** to read each layout. It is also the human
    `tmodel accept` path, and a check on the result covers every layout, known or not.
  - Rejected: **always writing the model again.** It would drop the comments of every
    imported model, the importer's header among them.
- **Local only.** A loopback URL did not keep a prompt here: Ollama also runs "cloud"
  models on ollama.com through the same local server (its documentation names them with a
  `:cloud` tag and marks a remote model with `remote_model` and `remote_host` in
  `/api/tags`; both fields are in the installed Ollama 0.33.2). The engine now refuses a
  model whose name has a `cloud` tag (at start, so `serve --enable-ai` fails fast), whose
  entry names a remote host or model, or which is under 1 MiB (a local entry with no
  weights; this also catches a cloud model copied under a local name). `status()` answers
  `model_not_local`, with setup steps for a local model, and `chat_json` checks again just
  before it sends a prompt. A test swaps the model for a cloud one between the status and
  the chat, and no prompt reaches the stand-in.
- **Provenance.** Reproduced: a person with the id `party:ai-qwen3-5-9b` was credited with
  every Assertion of a draft. The agent's Party is now reused only when it is the same
  software agent (its kind and name); otherwise the agent takes the next free id
  (`party:ai-qwen3-5-9b-2`). **Malformed answers:** a step whose `exploits` was a list or
  an object raised `TypeError` (a 500); every check is now type-safe, a malformed answer
  goes back to the model like any refused one, and a step name of only unprintable
  characters is refused. A test runs 400 random answers built from the real choices and
  odd values through the checks, and every accepted one through `to_patch`, with no error.
- **Saving to a project, and review.** Not built here: an authenticated, revision-checked
  operation that saves the proposals as the project's next version overlaps #291's review
  operations (paria03), as the review says, and is the team's to settle. What this change
  does test, with the workspace on main: a draft saved with `save_version`, drafted again
  on the version the workspace wrote and saved again keeps every record of both, uses no
  id twice and keeps one agent Party; the AI's path is not reviewed until a person accepts
  its `realizes_threat` Assertion with a justification, a blank justification does not
  count, a person's rejection keeps it out (#269's rules, `review.py`), and the risk
  calculation answers `feasibility_missing` for its routes until a person rates them.

Each new test fails on the merge before these fixes (`c1cb897`), except eight guards that
pass on both: seven malformed answers the old checks already refused, and the importer's
own layout.

A second review of these fixes, by another Claude Code agent, found one more way for
data to leave the Mac and five smaller problems. Each was reproduced here first.

- **Proxies.** `urllib` sends even a request to `127.0.0.1` to a proxy set in `http_proxy`
  or the Mac's settings: with a stand-in proxy set, it received the status calls and the
  chat with the prompt. The client now opens URLs with no proxy handler, as
  `engine/client.py` already did for the engine. The test fails when the old opener is put
  back. (This Mac has no proxy set, so nothing was sent anywhere.)
- **A model that fails the checks** cost three runs of the model: each answer was refused
  for the model's own fault, which the model cannot fix. **Odd shapes** (`parties: 5`, a
  component or pattern without an id, an assertion whose object is a list, a lone
  surrogate) answered 500, some after the model had run. `check_model` now refuses all of
  them before any prompt: collections must be lists of objects with ids, the model must
  pass `propose.validate`, and a dry run of `merged_text` must succeed. With the check
  turned off, seven of its nine tests fail.
- **A reply that is not Ollama's shape** (`message` not an object) raised
  `AttributeError`; it is now `bad_answer`.
- **`GET /ai/status` with AI off** answered 500 when `TMODEL_AI_MODEL` named a cloud model;
  it now says which setting is refused.
- **The header comments** were lost after a byte order mark or a `---` line; both are kept.
- **An earlier draft's agent at `-2`** was not reused once the base id was free; the agent
  is now found at any `-<n>` id.

Kept as they are, and written down above: the full rewrite drops comments further down
and normalizes YAML 1.1 spellings, as `save_version` does; nesting up to 450 levels
drafts and deeper is refused before any prompt; an Ollama reached through a tunnel looks
local. `engine/examples/ai-proposals/contract.json` gains `status_model_not_local`
and the model's `local`, and the missing-model message now names the model.

## How it was checked

- **Tests:** `tests/test_ai_paths.py`, 89 passed. The engine suite with Python 3.13 and no
  pyoxigraph, on main with #297 and #304: 1496 passed, 17 skipped, with
  `tests/test_store.py` and `tests/test_store_library.py` left out, as both need
  pyoxigraph (CI installs it). `ruff format --check` and `ruff check` pass on every file this
  change touches; the 7 `ruff check` findings left are main's (`model_graph.py`,
  `store/facade.py`, `tara.py`).
- **The pipeline with a stand-in model** on the alpine fixture, the real CWE 4.20 and
  CAPEC 3.9 releases (both checked against the library's pinned SHA-256): 2 paths, 4
  steps, 3 patterns and 20 Assertions added, all `proposed` by `party:ai-qwen3-5-9b`; the
  threats appear in `AttackGraph.threats()`; the model's header comment stays.
- **Trials with `qwen3.5:9b`** (Ollama 0.33.2, Q4_K_M, Apple M3 Pro, 18 GB), on the alpine
  import, with a scratch script that built the same kind of prompt before this code
  existed:
  - free ids and `precedes` written by the model: 66 s, 18 problems (ids without their
    prefix, `precedes` naming paths);
  - component, weakness and pattern as separate enums, steps ordered per path: 56 s, no
    id problems, but step names that did not fit their patterns, since the prompt had only
    CAPEC ids;
  - with CAPEC names and descriptions: names that fit, but patterns paired with the wrong
    weakness; the first try was cut off at Ollama's default context;
  - the combined choice: 76 s, no problems, every pairing real; the model reused one
    pattern for every step of a path.
- **The first run of this code with the real model** (`tmodel ai-paths` on the alpine
  import, the same Mac, about 68% of its memory free beforehand): 43 s, on the first
  attempt, 3 paths, and the model unloaded afterwards. The paths follow the scan's own CVEs
  (BusyBox wget's request smuggling, CVE-2025-60876; zlib's heap overflow in
  `gz_vacate()`; OpenSSL's memory growth from many CRL distribution points), and the saved
  model passes the attack graph and graph projection checks with 3 AI threats, every
  Assertion `proposed`. What a reviewer would catch: names numbered "Path 1: ..." (now
  dropped by the engine, with a test); CAPEC-19 (Embedding Scripts within Scripts), the
  top pattern of CWE-284, used where it does not fit, such as the last step of the denial
  of service path; one path reusing a pattern throughout (the warning); and a path that
  chains zlib, then BusyBox, then a rootkit.
- **A trial that went wrong:** `gpt-oss` (13.8 GB) with a 16,384-token context, for a
  comparison, froze the Mac and it restarted. Rejected below.

## What a human accepted

- Clovier, 2026-11-27: posted #302 and asked for the work to start ("post the llm issue
  and start working on it"), with kriishnaa-18's priorities: the generation end to end
  first, setup instructions for now, questions and answers later, and a contract for the
  frontend; the contract was posted on #302 without a mention ("no need to tag her").
- Clovier, 2026-11-27: allowed the CAPEC 3.9 download ("yes to the capec download") and the
  `qwen3.5:9b` download, and had `gpt-oss` removed after the freeze ("yes remove gpt-oss").

The code and the wording are Claude Code's draft until the pull request review accepts
them.

## What was rejected, and why

- **A hosted LLM (OpenRouter and the like).** Data would leave the Mac, against the SOW's
  local, offline app; every user would need a key the desktop app cannot keep; and a free
  model can be busy or gone during a demo. The client speaks only to a loopback URL.
- **An in-app download with a progress bar, for now** (kriishnaa-18): setup instructions
  cost far less this sprint; Ollama's `POST /api/pull` can serve it later.
- **Bundling a model in the app:** it would add gigabytes to every download.
- **`gpt-oss` on this Mac:** 13.8 GB on an 18 GB machine froze it.
- **Letting the model write ids or `precedes`:** the first trial shows why.
- **Only an Assertion-based path-to-threat link:** #291's review service lists only a
  threat with an authored path, so the authored `realizes_threat` stays, as in mvp-01.
- **Refusing a path that reuses one pattern:** it would often end the draft with
  `generation_failed`; the warning leaves it to the reviewer.

## Follow-ups

- **The desktop launcher** must start the engine with `--enable-ai` (with `--enable-import`
  and `--projects`, DL-0078's one switch).
- **An authenticated, revision-checked save** of a draft as the project's next version,
  with #291's review operations (kriishnaa-18's review; for the team and paria03).
- The packaged app's CAPEC release: done, #304 bundles it (2026-11-28).
- **Better paths:** a worked example from mvp-01 in the prompt, and a check that each step
  enables the next.
- **A score for comparing models and prompts:** the alpine import and two or three
  example models with human-reviewed paths, measured on the checks passed, real ids, and
  closeness to the human paths.
- **Questions and answers** from the same model, only from records the engine looks up.
- **A smaller model** for 8 GB Macs.

## Gate

`bin/validate-archdoc` clean. The engine tests, `ruff check` and `ruff format --check` pass
on the files this change touches.
