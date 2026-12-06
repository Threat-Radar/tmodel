---
schema: "archdoc/v1"
id: DL-0082
title: "AI-proposed attack paths: a local LLM drafts attack paths for an imported model, as proposals (#302)"
type: process
status: draft
version: "0.4.1"
date: "2026-11-27"
updated: "2026-12-01"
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
  model whose name has a `cloud` tag, whose entry names a remote host or model, or
  whose entry is under 1 MiB (a local entry with no weights). With an invalid AI
  configuration such as a cloud model name, `serve --enable-ai` starts the core
  engine with AI disabled and `/ai/status` explains what to correct (DL-0088).
  An Ollama entry that fails the locality check gets `model_not_local` with setup
  steps for a local model. `chat_json` checks again just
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

## kriishnaa-18's re-review of `14de86c` (2026-11-28)

kriishnaa-18 confirmed the four fixes above and found two more blockers and four smaller
points, each needing a regression test. Each was reproduced on `14de86c` first, with a
script against the tests' stand-in Ollama, before it was fixed:

1. **The command's fixed temporary name (P1).** `tmodel ai-paths` wrote `.OUT.tmp` beside
   the output and removed it on failure. An input with that name was written over, then
   moved away; and an `OUT` another program made while the draft ran was replaced without
   `--force`. Now `_write_model` writes a temporary file it creates exclusively under a
   random name, then gives it its second name by a hard link, which fails if anything is
   at `OUT` (on a volume without hard links, `OUT` is created exclusively); `--force`
   replaces `OUT` in one step and keeps a regular file's permission bits. This is how the
   SBOM importer writes its outputs (`import_sbom._place_new`).
2. **Redirects (P1).** urllib followed a redirect: a server at the loopback URL could send
   the status checks, and so the answer the engine trusts about where the model runs, to
   another machine; the reproduction's far server got both calls and the status said
   ready. The client now speaks `http.client`, which follows no redirect and uses no
   proxy, and a redirect is refused as no Ollama.
3. **The digest (P2).** Ollama's list could give any text as the digest, and the draft
   recorded it; and the model could be pulled or replaced between the status check and
   the prompt, with the old digest recorded. Now a model is ready only with a SHA-256
   digest (`model_unverified` otherwise), each prompt goes only if the digest is still
   the one the draft records, and the answer counts only if it is the same just after,
   names the model asked, and is finished (`done`); a model that changed ends the draft as
   `ai_unavailable` with `model_changed`.
4. **Evidence a person rejected (P2).** Only an Assertion recorded `rejected` was left out,
   and only in that spelling. Now #269's rules decide (`engine/review.py`): a link recorded
   rejected in any spelling, rejected in a person's review, or whose statement a person
   rejected on another Assertion gives no choice, and the warnings say how many were left
   out. A software agent's verdict does not count, as in those rules.
5. **The CAPEC id of a reused record (P2).** When the model already had a record for a
   pattern under its own id (`attack-pattern:flood`), the answer's step gave `FLOOD`, made
   from the id. Now it gives the record's CAPEC id, and a `catalog_ref` written in another
   case or with leading zeros is reused, not duplicated.
6. **The timeout, odd metadata and cut-off answers (P2).** Each answer had five minutes,
   so three attempts could take fifteen, past the documented five; and urllib's timeout
   bounds each read, not the exchange. Now the draft has one deadline for everything,
   status checks and retries included, and each request has it too, reading one chunk at
   a time with the deadline set before each read. A cut-off answer (fewer bytes than its
   Content-Length) was an uncaught `IncompleteRead`, a 500; now it is a bad answer, as is
   one over 16 MiB. `models: 5` in Ollama's list crashed the status; now a list, a name,
   a version and the counts of the wrong kind are not trusted.

Tests: one or more for each, 35 in all with their cases. On `14de86c`, 28 of them fail, and
so does the contract check; the 7 that pass are the hard-link fallback, the recorded
digest, a software agent's verdict, and four kinds of odd metadata that `14de86c` already
handled, kept as checks. The stand-in Ollama
now answers with `model` and `done`, as Ollama does. The app's contract gains the
`model_unverified` status; its other answers are unchanged.

Before this went up, a review agent was asked what the fixes still missed, and found seven
things, each with a repro, all fixed here with a test:

- **A rejected pairing was offered again.** The choices come from the CWE release, so a
  person's rejection of a weakness `exploited_by` a pattern did not remove that pairing,
  and the warning said otherwise. Now such a pairing is not offered, and the warning
  counts only the rejected links a draft would build on (a component's CVE, a CVE's
  weakness, a weakness's pattern), without saying "by a person" of a link only recorded
  rejected.
- **The deadline did not hold for every wait.** http.client reads the status line, the
  headers, `100 Continue` lines and chunk sizes with many waits each, so a server sending a
  byte at a time was never cut off: a 2-second draft ran 8 s and ended as
  `ai_unavailable`. Now a timer shuts the socket down at the deadline, and anything that
  fails after it is `generation_timeout`.
- **A bad port** (`:99999`, `:abc`) escaped the status as a ValueError, a 500, where urllib
  had handled it; `:0` reached port 80. The URL check now refuses them, so the setting is
  named as the problem, as for a host that is not this machine.
- **An answer nested past Python's limit** escaped as a RecursionError; it is a bad answer.
- **With `--force`, the staging file** was readable by others while it held the text, and
  then given the private model's mode. The mode is now set before the text goes in.
- **A socket stayed open after a timeout** until garbage collection, when the answer had
  handed it over; the response is now closed every time.
- **The command's staging name** grew with the output's, so a name of 234 bytes or more
  failed, and `-o .` with `--force` ended in a traceback (that one older than this change).
  The staging file is now `.tmodel-ai-<random>.tmp` beside the output.

It also confirmed chunked answers, which Ollama sends when an answer is long, are read
whole and refused when cut off; tests now hold that. Against the code it reviewed, 14 of
this round's 18 tests fail; the other 4 add coverage it asked for.

kriishnaa-18 now treats the authenticated save, a person's acceptance and the impact
rating as integration with #291, not blockers for this pull request (Follow-ups).

## The prompt fitted to the context (2026-11-28)

Clovier asked for a draft on OWASP Juice Shop v20.4.0 (pv-03's release). Its import, from
Syft's SBOM of the arm64 image (`sha256:a462e147…`) and Grype's offline scan, holds 559
components, 115 vulnerabilities and 59 weaknesses. Before any run, its prompt measured
44,788 characters, about 11,000 tokens, past the 8,192-token context; nothing was sent.
Of those characters, 721 are the fixed instructions; 82% are the CVE and pattern
descriptions. The engine never checked the prompt's size.

- **Fitted, by importance.** `build_context` now orders the component and weakness pairs
  by the CWE's likelihood of exploit, then the likelihood and severity of the weakness's
  top pattern, then how many CVEs show the weakness in the component, and keeps as many
  as fit `prompt_budget(max_paths)`: the context less the answer's room
  (`answer_tokens`, 600 tokens a path, at most 4,096), as characters at 3.0 a token, less
  the room a retry's problems take, now at most 8 lines of 150 characters. Ollama's
  `num_predict` is the same `answer_tokens`. For 3 paths, Juice Shop's prompt is now
  16,613 characters, with the 27 likeliest of 105 pairs, and alpine's holds what it held;
  for 7 to 10 paths the answer's room grows, so Juice Shop keeps 17 and alpine 14 of 16.
- **The real run on Juice Shop** (`qwen3.5:9b`, Ollama 0.40.19, this Mac), at the first
  margin of 3.5 characters a token: a 19,602-character prompt Ollama counted at 5,521
  tokens, 3.55 a token, so that margin only just held; alpine's measured 4.06. The draft
  took 45 s, on the first attempt, with 507 answer tokens of the 2,000 allowed: 3 paths
  and 46 Assertions, all `proposed` by the AI's Party, and the model unloaded after. The
  paths follow the scan's CVEs: stored and reflected XSS through sanitize-html, path
  traversal through moment, and a forged JWT through jsonwebtoken, which pv-03's own
  JWT path also models. A reviewer would still catch a last step on another component
  whose pattern does not fit (a Node.js use-after-free to forge requests, DOM-based XSS
  to reach an admin dashboard), and every path named only "Path 1" to "Path 3".
- **The margin is now 3.0,** below both measurements, and Ollama's own count is checked
  (`context_full`): when the prompt and what was written reach the context, or the answer
  stopped at its limit with less room than it was given, the draft ends at once, since
  the same prompt would not fit again (as `generation_failed`, and since kriishnaa-18's
  re-review of `2c64bbb` with `reason` `context_full`).
- **A review agent's look before this went up** found the length check ran first, so a
  prompt that filled the context was retried three times as a bad answer; and that the
  first check added the answer's whole allowance, not what it wrote, so a whole answer
  that left room could be refused. Both are fixed. It found the sort's CVE count and top
  pattern, the retry's reserve, the filter for weaknesses without patterns, and the
  fitted prompt's fullness untested: each now has a test that fails when it is broken.
  The CWE entries are read once, not on every fitting step (Juice Shop's summary took
  17 s; now 12 s, as before this change).
- **No CVE severity.** The model has none: the object model's Vulnerability has no
  severity or CVSS slot, by design: ADR-0006 rates risk as a composite vector, not by
  CVSS. The order is only which facts
  fit a prompt, not a risk rating.
- **The releases named.** The headings said `CWE 4.20` and `CAPEC 3.9` whatever the
  engine served; since #262 main serves 4.21. They now come from the catalogs' answers.
- **Smaller fixes on the way:** a weakness shown by several CVEs says how many (`and 5
  more`); a name that ends with its version says it once; a weakness whose choices did
  not fit is no longer listed; one warning says how many pairs were left out and why.
- **The prompt is `attack-paths/v2`:** the facts are in another order and the headings
  changed, so a draft's provenance says which prompt it came from.

Tests: a synthetic model far larger than the context is fitted for 1, 3 and 10 paths,
with every named component and weakness offered and every choice named; the likeliest
weaknesses come first; alpine is not trimmed; the headings name the stand-in releases;
the answer's room reaches Ollama; a retry's problems are bounded. The app's contract
changes only in `generated_by.prompt`.

## kriishnaa-18's third re-review, of `ad1699a` (2026-11-29)

kriishnaa-18 confirmed the earlier findings fixed, called the evidence ordering
appropriate for the MVP (incremental generation stays backlog work) and the frontend
largely compatible, and found three smaller points. Each was reproduced on `ad1699a`
first, with a script against the stand-in Ollama:

1. **A second draft added the same paths again.** On the first draft's result, the same
   prompt (the facts do not change) gave the same answer, written under new ids
   (`attack-path:ai-flood-the-tls-client-2`): 4 paths, 2 chains. Now a path whose chain
   the model already has (each step's targeted component, exploited weakness and
   pattern, in order, read from the model's Assertions whatever their review state) is
   not added again, and the warnings name it; a path a person rejected is not proposed
   again either. When every path is one the model has, the answer fails the checks, so
   the retry asks for different paths, naming the ones the model has.
2. **Ollama could cut the prompt without a word, and its refusal was retried.** Ollama's
   `truncate` and `shift` default to true (its `api/types.go`: they truncate the chat
   history if the prompt exceeds the context, and shift it "when hitting the context
   length limit instead of erroring"), so a prompt past the context would lose part of
   its evidence silently. The request now sends both false, so Ollama refuses instead,
   with "the prompt is longer than the context length currently available to the model"
   (the text in Ollama 0.40.19's binary). That refusal was a bad answer, tried 3 times;
   it is now `context_full`, ended at once, whatever the status. Go's own "context
   canceled" and "context deadline exceeded" are not read as one.
3. **The result could succeed after the deadline.** The checks and the writing after the
   last answer were outside it: with checking slowed to 2.2 s, a 2-second draft returned
   success after 2.5 s. Now the deadline is checked after each, so a late draft is
   `generation_timeout`, and the answer must come early enough to leave time for them:
   twice what `check_model` took (its dry run of writing included), plus a second, but at
   most a tenth of the time (on Juice Shop the checks and the writing take about 1.2 s).

Tests: one or more for each, 9 in all; on `ad1699a` 8 fail, and the ninth is a control
(Go's "context canceled" stays a bad answer, as it should on both).

Before this went up, a review agent was asked what these fixes still missed. It found no
serious defect, and four small ones, all fixed here with a test:

- **A dropped path's warnings stayed** ("every step uses one pattern" for a path not in the
  result): the warnings are now those of the paths kept.
- **Only the first link of a kind counted,** so the answer depended on the order of the
  file's Assertions, and a corrected step (one link rejected, the right one added) was known
  only in one form. Each step now gives a chain for every link of each kind, so the path is
  known in every form it has had, in any order. A test also holds that a path whose step
  links a person rejected is still not proposed again; reading only the links no one
  rejected failed no test before.
- **The reserve's test** read its bound after the draft, so a slow machine could hide a
  missing reserve; it now reads it from the draft's start.
- **The last deadline check** came before the result's summary and the temporary file's
  removal; it now comes after both, and the docs no longer promise more than that (the
  route's sending of the answer comes after it).

It also found the retry's problems naming a path id the model never saw; they now name the
repeated steps' choices. And two more refusals Ollama can pass on, llama-server's "request
(N tokens) exceeds the available context size" and "requested context size too large for
model", now end the draft at once like the others. Against the code it reviewed, 7 of these
9 tests fail; the other 2 (the reserve, and rejected step links) each fail when their own
part is removed. Two
earlier tests drafted twice with the same stand-in answer and relied on the copies; they
now give the second draft other paths, as a real second draft must.

## kriishnaa-18's re-review of `2c64bbb` (2026-11-29)

kriishnaa-18 found the earlier fixes working (ordinary repeats dropped, a full context not
retried, no success past the deadline; 180 AI tests and 1,629 engine tests passing) and
three more, each fixed here:

1. **Whether a path was a repeat depended on how the file lists it.** The chains came
   from the order `steps` lists a path's steps in, so listing them in another order,
   without changing `precedes`, let the same path in again or dropped a different one; and
   a path's chains were cut at 64, so a repeat depended on the order of the Assertions. Each path the model has is now a `_Known`: its steps' reference sets
   (every targeted component, exploited weakness and pattern's CAPEC id) and, for each
   step, the steps of the path that `precedes` puts before it. A drafted path repeats it
   when its steps pair one to one with the path's, in an order the path's `precedes`
   allows, each within its partner's sets. For a path whose steps form one chain, that is
   each drafted step compared in turn with the path's, in `precedes` order. Most of the
   repo's own paths branch (mvp-01's and the tv- models' all do), though none yet has the
   step links a draft writes, so none can be repeated; for a branching path that has them,
   a draft listing its parallel steps in either order repeats it. A path whose `precedes`
   allows no order (a cycle, or a step that precedes itself, which `check_model` does not
   refuse) is matched in any order rather than none. An OR join is compared as one route
   made of all its steps, not once per alternative as `paths.py` routes it (a limit,
   named in `AI_PROPOSALS.md`). There is no cutoff: a drafted path has at most four steps
   (`MAX_STEPS`), so the pairing looks at most at 16 sets of steps.
2. **A full context gave the same error as a failed draft.** It is still
   `generation_failed` (422), now with a `reason`, `context_full`, in the same error, so
   the app can say the model's facts did not fit instead of suggesting another try. A new
   code was the first draft; the app (#305, at `c31c9e3`) reads only the codes it knows
   under 422 and would have shown any other as an unreadable answer, while the field
   leaves it working as it is until it uses the reason. The contract adds
   `error_context_full`; the app's copy of the contract can take it at any time. The
   reason also covers a model that cannot take the 8,192-token context the engine asks
   for (llama-server's "requested context size too large for model"), whose answer is
   the same: a model with a longer context.
3. **A last answer that failed the checks past the deadline was a 422.** The deadline is
   now checked once every attempt has ended, whether the last answer passed the checks or
   not, so that is a timeout (504).

Also, the four places that said no CVSS is used because DEC-003 is open (a code comment,
`AI_PROPOSALS.md` and two lines here) now give the reason ADR-0006 gives: a risk vector,
not a CVSS score. The pull request's description says the same. Against the code
reviewed, the tests for the reordered list, the opposite order and the late rejection
each fail; the many-links, branching, pairing-by-every-order and cycle tests are written
against the new matching, which the old code did not have. The late-rejection test runs on
the draft's own clock, on both sides of the deadline, so it also fails if the check were
against the answer's earlier reserve.

A reviewer pass found these, all fixed before this went up: the claim that the repo's
paths could be repeated in any order (none has a draft's step links yet); a cycle in
`precedes` that let a repeat through; the new error code, which the app would have shown
as unreadable (now the `reason` field); the OR-join limit, now named; tests that a
first-match pairing, or a check against the reserve, would have passed; and four stale
numbers and lines.

## kriishnaa-18's re-review of `173459a` (2026-11-30)

kriishnaa-18 found the three earlier fixes resolved and the contract compatible with #305
(11 hosted jobs, 189 AI tests, 1,641 engine tests and 37 AI frontend tests passing), and
one more, fixed here:

1. **Each path held its own copy of its steps' sets.** `_existing_paths` froze a step's
   targeted components, exploited weaknesses and CAPEC ids again for every path that has
   the step, so routes that share steps each held a copy: kriishnaa-18 measured 384 MiB
   kept for a valid 2.92 MB model with 3,000 routes, against 34 MiB at `2c64bbb`. Each
   step's sets are now frozen once and shared by every path that has it. On a model built
   to match (2.84 MB: 3,000 four-step routes over 40 steps, each step targeting 600
   components), the paths `_existing_paths` returns held 387.0 MiB at `173459a` and hold
   5.1 MiB now (6.4 MiB at the peak), measured with `tracemalloc`.

A reviewer pass over the whole module, at the same scale, found more of the kind, all fixed
here:

- **Each Assertion was checked against every Review.** `_split_rejected` handed every
  Review to `assertion_review_state` for each Assertion, `to_patch` worked the split out
  again on every attempt, and main's `relationship_review_states`, which each proposal
  check runs twice, scanned every Review for every statement. On a 2.42 MB model with
  10,085 Assertions and 10,000 person Reviews, a one-attempt draft with a stand-in model
  took 70.7 s, and an answer that came in time (at 269.0 s of 300) still ended in
  `generation_timeout`, at 302.6 s: the checks and the writing after it took more than the
  30 s the draft keeps for them. Each Review is now looked up under the Assertion it
  reviews, in both places (`engine/engine/review.py` too, with the same answers on 300
  random models), and the context carries the split to `to_patch`. The same draft takes
  17.3 s, the proposal checks 0.59 s of it (39.7 s before), and an answer that comes 1 s
  before the time for it ends (at 285.2 s) is drafted from, by 293.8 s.
- **Paths with the same steps each had a `_Known`.** 40,000 routes over 40 steps held
  51.0 MiB, and comparing a draft with them took up to 6.9 s an attempt. Paths with the
  same steps match the same drafts, so one stands for them all, named after the first, as
  a repeat was before: 0.1 MiB, and no time that registers.
- **YAML aliases could grow a model a millionfold.** A 13 KB model whose lists name the
  one before them six deep holds 10^6 values once written out, and the dry run before any
  prompt took 20.8 s and 888 MiB to write it back. A model whose aliases add more than
  100,000 values (a long text counting once per 64 characters), or that holds a value
  inside itself, is now refused before any prompt.
- **The memory test** counts from its own start, so a caller's tracing
  (`PYTHONTRACEMALLOC`) does not count against it, and leaves that tracing on. Its bound
  is 4 MiB, which the comments said as "4 MB".
- **Three tests assumed the text edit refuses PyYAML's list layout**, which #293 teaches
  it (`accept.apply_text`). Merged with #293 they failed, as such a model is then edited in
  place. They now use an inline list, which neither version can add to, as the model that
  must be written whole, and the byte order mark layout allows the mark to stay; they pass
  with and without #293.

Eleven test cases cover this round, and nine fail on `173459a`: paths that share a step
share its frozen sets (and still match a draft); 300 routes over 25 steps of 1,000 links
each hold less than 4 MiB; paths with the same steps are known once, by the first; each
Assertion is handed only its own Reviews, in `ai_paths` and in `review.py`; a draft works
the split out once; and a model whose aliases nest, repeat a long text, or hold a value in
itself is refused. The other two hold on both: a model with a few aliases is still drafted
for, and `relationship_review_states` gives the same answers as scanning every Review.
Still slow at that scale, and outside this module: a draft parses the model eight times
with pure-Python PyYAML (13.6 s of the 17.3).

## How it was checked

- **Tests:** `tests/test_ai_paths.py`, 198 passed, and `tests/test_review.py`, 6. The
  engine suite with Python 3.13 and no pyoxigraph: 1610 passed, 17 skipped; the 8
  failures and 1 error are `tests/test_store_library.py` and `tests/test_store.py`, which
  need pyoxigraph (CI installs it). `ruff check` and `ruff format --check` (0.17.6, CI's
  version) pass on the whole engine.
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

- Clovier, 2026-11-28: "start on 303 fix", after kriishnaa-18's re-review of `14de86c`.
- Clovier, 2026-11-29: "303 was just reviewed", then "continue". These fixes are Claude
  Code's draft until the pull request review accepts them.
- Clovier, 2026-11-28: the real run on alpine with Ollama 0.40.19 ("yes go ahead"), the
  Juice Shop SBOM, scan and import ("yes run the syft on the image…"), and "start on the
  ranking fix in 303, and the 4.21 heading", after the Juice Shop prompt did not fit.
- Clovier, 2026-11-29: "do 303 first, them 307, then 293", after kriishnaa-18's re-review
  of `2c64bbb`; and, for the DEC-003 wording, the pull request's description changed
  first ("yes go ahead") and the four lines with this round.
- Clovier, 2026-12-01: "check where i stand, review what needs to be reviewed, then apply
  the fixes, commit, push and open pr", after kriishnaa-18's re-review of `173459a`.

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
- **urllib with a handler that refuses redirects:** urllib's timeout bounds each read,
  not the exchange, so it would have needed a second fix; `http.client` does both.
- **Drafting on when the model changes:** the draft's attempts would mix two models'
  answers under one digest, so it ends instead, and the user drafts again.
- **Recording "unknown" for a digest Ollama does not give:** the record would not say
  which model wrote the proposals, which is what the digest is for.
- **A larger context (16,384 tokens) for Juice Shop:** more memory than the model run
  should take on an 18 GB Mac, which a 16,384-token run of `gpt-oss` froze.
- **Ordering by a CVE's CVSS score:** the model holds none, and ADR-0006 rates risk
  without a CVSS score; the catalogs' likelihoods only decide what fits a prompt.
- **Two passes now** (Clovier's idea: the most important facts first, then the rest with
  the first pass's paths): a follow-up, built on this ordering.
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
- **Names that are only "Path 1":** refuse them as a problem, so a retry names the path.
- **Telling the model which paths it already has,** so a second draft does not spend a
  run repeating them before the retry asks for others.
- **A leaner prompt:** a CVE that several components share repeats its description for
  each (Juice Shop's Debian libraries), and one weakness can take many choices (CWE-787
  has 56 of Juice Shop's 199); naming a CVE once and spreading the choices over more
  weaknesses would fit more in the same room. A model with a context under 8,192, and an
  answer without `prompt_eval_count`, are not checked yet.
- **Two passes for a large model** (Clovier, 2026-11-28): the most important facts in the
  first prompt, then the rest with a short summary of the first pass's paths, and a check
  that drops a repeated path. Worth it only if a score shows the second pass adds paths
  worth reviewing.

## Gate

`bin/validate-archdoc` clean. The engine tests, `ruff check` and `ruff format --check` pass
on the files this change touches.
