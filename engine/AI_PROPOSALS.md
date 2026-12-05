# AI-proposed attack paths (#302)

A local LLM can draft attack paths for an imported model. Every path it drafts is a
proposal: a person accepts or rejects it in Review & Edit (#289, #290), and rates it,
before it counts. Nothing leaves the user's Mac: the engine talks only to an Ollama
server on the same machine. The choices made in building it, and how it was checked, are
in [DL-0082](../design-log/0082-ai-attack-paths/README.md).

## Setup

1. Install Ollama from https://ollama.com/download and open it.
2. Run `ollama pull qwen3.5:9b` in Terminal. Allow about 8 GB of disk space for
   the model download. A Mac with 16 GB or more of memory is recommended.
3. Open the packaged desktop app and use **Suggest Attack Paths** from a current
   project version. The owned sidecar starts with `--projects --enable-import --enable-ai`.
   To use the standalone engine instead, start it with `tmodel serve --enable-ai`.

Only a model on this Mac is used. Ollama can also run "cloud" models on ollama.com
through the same local server, so the engine refuses a model whose name has a `cloud`
tag (`gemma4:cloud`, `gpt-oss:120b-cloud`), whose entry in Ollama's list names a
`remote_host` or `remote_model`, or which is under 1 MiB (no weights: a cloud model
copied under a local name). It checks again just before each prompt is sent, and it
never sends through a proxy, even one set in `http_proxy` or the Mac's settings, and it
follows no redirect: a server at that URL that answers with one counts as no Ollama. The
model must also have a SHA-256 digest in Ollama's list, the same just before each prompt
and just after each answer, so the digest a draft records is the model's that wrote it. What
it cannot see: an Ollama reached through a tunnel to another machine (`ssh -L`) looks
local, so do not point `TMODEL_OLLAMA_URL` at one; and `localhost` is whatever the Mac's
hosts file says it is (`127.0.0.1` is the default for that reason).

`tmodel ai-status` says whether Ollama is running and the model installed and local.
`TMODEL_OLLAMA_URL` (a loopback URL only), `TMODEL_AI_MODEL` and `TMODEL_AI_KEEP_ALIVE`
change the defaults. The engine also needs the pinned CWE and CAPEC releases
(`TMODEL_CWE_CATALOG`, `TMODEL_CAPEC_CATALOG`), as the weakness and attack pattern
tables do. If the URL or model settings are refused, the engine starts with project,
import and review support. AI proposals stay disabled until the settings are corrected
and the engine is restarted. The desktop panel shows which setting to correct.

## The routes

Both answer only a loopback Host and the app's origins (or no Origin, for a local
process). `examples/ai-proposals/contract.json` holds every answer below, made by
`tests/test_ai_paths.py` from the real routes for `examples/ai-proposals/imported-example.yaml`.

### `GET /ai/status`

Always `200`. Ask before showing "Suggest attack paths", and again after the user
follows the setup steps.

```json
{
  "enabled": true,
  "ready": false,
  "reason": "model_missing",
  "ollama": {"url": "http://127.0.0.1:11434", "running": true, "version": "0.33.2"},
  "model": {"name": "qwen3.5:9b", "installed": false},
  "setup": ["Install Ollama from https://ollama.com/download and open it.",
            "In Terminal, run: ollama pull qwen3.5:9b"]
}
```

`reason` is `null` when `ready` is true, and otherwise `not_enabled`,
`ollama_not_running`, `model_missing`, `model_unverified` (Ollama's list gives the model
no SHA-256 digest) or `model_not_local` (the model runs on Ollama's
servers; `setup` then says how to use a local one). An installed model's entry also
says `"local": true` or `false`. `setup` is `null` when ready. With invalid
startup settings, `not_enabled` includes configuration guidance, with null URL and
model name and no copy of the rejected values.

### `POST /ai/attack-paths`

Request: `{"model_text": "<the model as YAML>", "max_paths": 3}`. `max_paths` is 1 to 10
and defaults to 3. Only these two fields are accepted.

`200`:

```json
{
  "model_text": "<the same model with the proposals added>",
  "summary": {"threat_instances": 2, "attack_steps": 4, "attack_paths": 2},
  "paths": [
    {
      "id": "attack-path:ai-exhaust-the-tls-library-s-memory",
      "name": "Exhaust the TLS library's memory",
      "threat": "threat-instance:ai-exhaust-the-tls-library-s-memory",
      "threat_name": "Denial of service through the TLS library",
      "damage": "The service stops answering its clients",
      "steps": [
        {"id": "attack-step:ai-exhaust-the-tls-library-s-memory-1",
         "name": "Open many connections at once",
         "component": "component:example-tls-library",
         "weakness": "weakness:cwe-770", "capec": "CAPEC-125"}
      ]
    }
  ],
  "warnings": ["Overflow the decompressor to run code: every step uses one pattern"],
  "generated_by": {"model": "qwen3.5:9b", "digest": "56671c2ab938",
                   "prompt": "attack-paths/v2", "seconds": 56.2, "attempts": 1}
}
```

A draft takes about a minute on an Apple M3 Pro, so show progress and wait up to five
minutes: that is the whole draft's limit, its retries included. A step's `capec` is its
pattern's CAPEC id, also when the draft reuses the model's own record for the pattern,
however its `catalog_ref` is written (`capec-125`). Then save `model_text` as the project's next version (for example "AI proposals
(qwen3.5:9b)") and open Review & Edit. The route writes nothing itself. The desktop app
saves through the host's operations below instead, which store only a draft the engine
made.

### Errors

`{"error": {"code", "message", "problems"?, "setup"?, "reason"?}}`, as the other app routes:

| Status | Code | When |
|---|---|---|
| 422 | `validation_error` | no `model_text`, not YAML, not a model, too large, an unknown field, or a bad `max_paths` |
| 422 | `nothing_to_draft` | no component has a weakness the CWE release relates to a CAPEC pattern |
| 422 | `generation_failed` | the model's answers failed the checks three times; or the prompt did not fit the model's context (by Ollama's count or its refusal, or because the model cannot take the 8,192-token context the engine asks for), which is not tried again, and then `reason` is `context_full`; `problems` says why |
| 403 | `permission_denied` | a foreign Host or Origin |
| 404 | `not_found` | another `/ai/` path |
| 503 | `not_enabled` | the engine started without `--enable-ai` |
| 503 | `ai_unavailable` | Ollama is not running, the model is missing, not on this Mac (`model_not_local`) or without a digest (`model_unverified`), so no prompt was sent; or the model changed while the draft ran (`model_changed`), so its answer is not used. `problems` and `setup` say which |
| 503 | `busy` | another draft is running; one runs at a time |
| 504 | `generation_timeout` | the draft did not finish within five minutes, all its attempts together and the checks, writing and summary of the result included, whether its last answer passed the checks or not; only the route's sending of its answer comes after the last check |
| 500 | `internal_error` | anything else; the answer never holds a path or a traceback |

## The desktop host's operations on a project (DL-0086)

With `--projects` and `--enable-ai` both on, the engine also answers three routes for
the desktop host. Through them the app's AI panel (#305, DL-0084) drafts for the exact
project version it shows, then saves the draft as the project's next version.
`engine/ai_projects.py` does the work. `examples/ai-proposals/project-contract.json`
holds their answers, made by `tests/test_ai_projects.py` from the real routes for a
project made from `imported-example.yaml`.

Only the host can call them. A request needs a loopback Host, no `Origin` header (a
webview sends one with every POST, so no page can call them; their preflight is refused
too, and they send no CORS headers, so no page can read even a refusal) and the host's
secret, `Authorization: Bearer <TMODEL_HOST_TOKEN>`. The project
must be one the host opened in this engine. The body is one JSON object, sent as
`application/json`; an unknown field, a field given twice, `NaN` or `Infinity` is
refused. As for an import, the host's proof keeps its socket open for the request:
`GET /host/health?challenge=...` with `X-Tmodel-Ai: 1` answers `Connection: keep-alive`
only while these operations are on, and the host then sends one request on that socket
(`HTTP/1.0`, `Connection: close`): one of the three, or `GET /ai/status`.

### `POST /ai/project/generate`

Request: `{"model_id", "revision", "max_paths"?}`, at most 16 KiB. `revision` must be the
project's current version. The engine reads that version's text itself, so the app sends
no model. `200` is the answer of `POST /ai/attack-paths` plus `source`,
`{"model_id", "revision"}`: the version it was drafted for. The errors are that route's
(above), which the app's `readAiError` reads, with these cases added:

| Status | Code | When |
|---|---|---|
| 403 | `permission_denied` | no secret or a wrong one, an `Origin`, or a project this engine has not opened |
| 422 | `validation_error` | a read-only file, a version that is not the current one (the message names the current one), a version the project does not have, one whose file or project is gone or was changed outside the app, or a version over 4 MiB, too large to draft for (as for `POST /ai/attack-paths`) |
| 422 | `generation_failed` | also when the draft would be larger than a project version may be (16 MiB), its answer larger than the host reads, or its text not valid Unicode |
| 503 | `not_enabled` | the engine started without `--enable-ai` or without `--projects` |

A draft is its version, at most 4 MiB, with the proposals added. The engine still holds
each answer to the host's limits (#305's `project_host.rs`): its readers take at most
32 MiB, some with the headers counted in it, so the answer's body is at most 32 MiB less
4 KiB, sent as UTF-8, and its `model_text` at most 16 MiB, the most a version may be. A
larger draft is refused, never cut off. The engine remembers each draft it gives out by its project, its
version and the SHA-256 of its `model_text`, with the SHA-256 of the version it was made
from, the newest 256, in memory: a save stores only one of those.

A generate stops 290 seconds after its request arrives, before its body is read: reading
the version, every attempt and building the answer all count. Past it the answer is
`generation_timeout`, and the draft is not given out, so it cannot be saved. The app
waits five minutes, counted from before the host opens its socket, so it gets the
engine's own answer, a draft or `generation_timeout`. Closing the socket does not stop a
draft: the engine finishes it or stops at that limit, and the answer is dropped; until
then another draft answers `busy`.

### `POST /ai/project/save`

Request: `{"model_id", "expected_revision", "operation_id", "model_text"}`, at most
32 MiB and 64 KiB. `model_text` is the generate answer's, exactly, and
`expected_revision` its `source.revision`. `operation_id` is a lower-case UUID
(`crypto.randomUUID()`), a new one for each save a person asks for.

The engine saves the text as the project's next version only if the version is still
the current one, it drafted that exact text for that version, that version still has
the content the draft was made from, and the text passes the checks every save makes:
the schema, and the graph checks of the risk calculation. The version and its content
are checked again under the project's lock: the SHA-256 `project.json` lists for the
version, and its file's bytes. The new version's description says it is an AI
draft, not yet reviewed; its summary is the risk summary a review save writes; and its
record in `project.json` keeps `ai_draft`: the operation id, the text's SHA-256 and the
draft's `generated_by` (MODEL_WORKSPACE.md). The original and every earlier version stay
as they were.

`200`, saved:

```json
{
  "status": "committed",
  "confirmation": {
    "source": {"projectId": "project:06acc749550acd623b921e8eff448d20", "revision": "v001"},
    "operationId": "00000000-0000-4000-8000-000000000001",
    "revision": "v002"
  }
}
```

The same request again answers the same and saves nothing more, also when another
engine on the Mac saved it, even while this request was being checked: before it
refuses a save, the engine reads `project.json` again, and a version that holds the
operation, from the same draft and version, is the answer (from another draft or
version, the operation id is refused: `422`). `200` with
`{"status": "unknown", "source", "operationId"}` means the engine cannot say yet: another
request for the same operation, a save or a lookup, is still running; another save held
the project's lock for more than 10 seconds (it may be this operation's, sent to another
engine too); a newer version was saved and `project.json` could not be read again to
tell whose; or the save failed in a way the engine could not settle. Ask lookup.

An error means the request wrote nothing. For a new operation id, as the app sends, it
means the draft was not saved, unless the same save was also sent to another engine,
which saved it while this one refused it for a reason of its own (DL-0086, Limits). To
try again, save with a new operation id, as the app does for every save a person asks
for. So the host can pass `409` on as the app's conflict and any other error as its
refusal, and only `unknown` or a missing or unreadable answer needs a lookup.

| Status | Code | When |
|---|---|---|
| 409 | `revision_conflict` | another version was saved since, and not by this operation (also for a draft the engine no longer remembers), or the version's content changed under the same label (a folder put back from a copy); `current_revision` names the current version |
| 403 | `permission_denied` | no secret or a wrong one, an `Origin`, a project this engine has not opened, or text this engine did not draft for that version (after a restart it remembers none: generate again) |
| 422 | `validation_error` | a malformed field (`fields` names it); an operation id that saved a different draft; or one already reported as not saved |
| 404 | `not_found` | the project folder or its `project.json` is gone since the host opened it, or the draft's source version file is gone or was changed outside the app |
| 503 | `save_failure`, `workspace_failure` | the write failed and was undone, or the project folder could not be read, or `project.json` is damaged; or (`workspace_failure`) a file the save may not move aside is at the next version's name: move it out, then save |
| 503 | `not_enabled` | as for generate |

No answer at all (the socket closed, or the app's 30 seconds ran out) is unknown: ask
lookup, never save again.

### `POST /ai/project/lookup`

Request: `{"model_id", "revision", "operation_id"}`, at most 16 KiB, where `revision` is
the draft's source version. `200` is one of:

- `committed`, as above, with the version that save made, also after later versions are
  saved and after the engine restarts: lookup reads `project.json`;
- `{"status": "not_committed", "source": {"projectId", "revision"}, "operationId"}`: not
  saved, and final. `project.json` lists the operation id as not saved (`ai_not_saved`,
  MODEL_WORKSPACE.md), written under the project's lock, so a save with it is refused
  from then on by any engine on the Mac, after a restart too, even one still on its way
  (engines share the lock through `flock`; on Windows, which has none, only within one
  engine);
- `unknown`, as above, while a save or another lookup of that operation is running in
  this engine.

Its errors are save's, without `revision_conflict`, and a lookup that answers one
records nothing: `save_failure` when another save held the project's lock too long (up
to about 20 seconds: 10 for this engine's own lock, 10 for the folder's) or the answer
could not be written, as in a project folder the engine cannot write, where every such
lookup answers it; and `workspace_failure` also when the project already lists 1,024
operation ids as not saved. The app reads any of them as unknown.
The save and lookup answers use the names #305's `ai-persistence.ts` reads (`projectId`,
`operationId`), so the host passes them on unchanged.

### Desktop recovery

The desktop journal records the exact operation and original project folder identity
before sending a save. A lookup against the original folder resolves ordinary
interrupted saves. Temporary engine or project read failures keep the record pending
and offer another check. If the recorded folder is missing or has been replaced,
the desktop app can forget the tracking record after confirmation. Forgetting leaves
the outcome unknown and preserves any saved version. Opening the original folder
still permits a lookup while the record exists. A replacement opened in the app is
reloaded before dismissal, and the next draft must be generated from its current
version.

Unsaved human review changes on the same source revision can coexist with generation.
Resolve them before saving a proposal. A review save that advances the project
requires generation from the new revision.

## What a draft adds to the model

The shape of mvp-01's AI-proposed path, so Review & Edit lists each one:

- a `software_agent` Party for the model (`party:ai-qwen3-5-9b`), once. A Party that
  already has that id but is not this agent, such as a person, is never credited: the
  agent then takes the next free id (`party:ai-qwen3-5-9b-2`);
- for each path: a `damage_scenario`, a `threat_instance` that realizes it, the
  `attack_steps` chained by `precedes`, and an `attack_path` with `realizes_threat`;
- the CAPEC `attack_patterns` the steps use, when the model has none for them (a record
  whose `catalog_ref` names the pattern, in any case or with leading zeros, is reused);
- `proposed` Assertions, all by that Party, with the model and its digest in
  `generated_by`: the path `realizes_threat` its threat (the one Review & Edit asks a
  verdict on), the threat `exploits_weakness` each weakness, each step `exploits` its
  weakness, `targets_element` its component and is an `instance_of` its pattern, and each
  weakness is `exploited_by` its pattern when the model did not say so already.

No `attack_feasibility`, rating, risk score or review is written: those are a person's.
Until a person rates a route, the risk calculation answers `feasibility_missing` for it,
and until a person accepts the path's `realizes_threat` Assertion with a justification,
the path is not reviewed (#269's rules); a person's rejection keeps it out.

Every record the model already holds is kept as it was: the answer's `model_text` reads
back to exactly the model's own records, followed by the new ones. The text is edited in
place when it can be, so its comments and layout stay; a layout that cannot be (a saved
project version, which PyYAML writes with lists flush left, JSON, or flow lists) is
written again from its records, with the comments the file starts with. That rewrite
drops comments further down and writes values in PyYAML's spelling (`yes` as `true`,
`0123` as `83`), which read as the same values, as a saved project version already does.
Drafting again on a saved version keeps both drafts' records, and no id is used twice. A
path the model already has is not added again: one whose steps target the same
components, exploit the same weaknesses and use the same patterns, in an order the
path's `precedes` allows (not the order its `steps` list happens to have), whatever its
review state, so a path a person rejected is not proposed again either.
`warnings` names each one left out; when every path drafted is one the model has, the
engine asks the model again, naming the steps it repeated, as for any answer that fails
the checks. A step's links of each kind are compared as a set, so a step with more than
one (a person rejected one and linked the right one) matches either, however many it has.
A path whose `precedes` allows no order (a cycle) is matched in any order. An OR join is
compared as one route made of all its steps, not once per alternative as `paths.py`
routes it; no committed model yet has a path whose steps carry the links a draft writes.

Before any prompt, the model is checked: its collections must be lists of objects with
ids, it must pass the checks a proposal must pass (otherwise every answer would be
refused, three runs of the model for nothing), and a dry run must show the proposals can
be written into it. A model that fails is answered `validation_error`, and nothing is
sent to Ollama.

## Limits

- The model only picks from the choices the engine offers, so it cannot name a component,
  weakness or pattern that is not in the model and the pinned catalogs; it can still pick
  a pattern that fits the step badly. A person decides.
- A weakness offers at most 8 related patterns: the likeliest and most severe first.
- A large model is fitted to the model's context (8,192 tokens, with room for the
  answer): the prompt holds the most important component and weakness pairs, by the CWE's
  likelihood of exploit, then the likelihood and severity of the weakness's top pattern,
  then how many CVEs show the weakness in the component, and `warnings` says how many
  pairs were left out. Juice Shop's import (559 components, 115 CVEs) keeps 27 of 105 for
  3 paths, and 17 for 10, whose answer needs more room; alpine's is trimmed only for 7 or
  more paths (14 of 16). The request turns off Ollama's `truncate` and `shift`, which are
  on by default and would cut a prompt that does not fit, or drop its start once the
  context fills, without a word: Ollama refuses instead. That refusal, or Ollama's own
  count showing the context filled, ends the draft at once as `generation_failed` with
  `reason` `context_full`, rather than trying the same prompt again.
  No CVE severity is used: a Vulnerability has none in the object model, and ADR-0006
  rates risk as a composite vector, not by CVSS. The prompt names the CWE and CAPEC
  releases the engine serves.
- A component with no vulnerability linked to a weakness, or a weakness that the CWE
  release relates to no pattern (itself or its parents, two levels up), gives no choices.
- Evidence a person rejected is never drafted from (#269's rules, `engine/review.py`): a
  link recorded `rejected`, rejected in a person's review, or whose statement (subject,
  predicate, object) a person rejected on another Assertion, gives no choice. That holds
  for a component's CVE, a CVE's weakness, and a weakness's `exploited_by` pattern: a
  pairing a person turned down is not offered again, though the CWE release relates them.
  `warnings` says how many of those links were left out. A software agent's verdict does
  not count.
- `tmodel ai-paths MODEL -o OUT` writes `OUT` through a temporary file of its own, under a
  random name it creates, so it never writes over or removes another file, the input
  included. Without `--force` it refuses an `OUT` that appeared while the draft ran.
- The packaged app bundles the pinned CAPEC release (#304), so drafting works there once
  the launcher passes `--enable-ai`.
- Saving a draft as the project's next version, and recording a person's accept or
  reject, are the app's and #291's review operations; the route writes nothing.
