# AI-proposed attack paths (#302)

A local LLM can draft attack paths for an imported model. Every path it drafts is a
proposal: a person accepts or rejects it in Review & Edit (#289, #290), and rates it,
before it counts. Nothing leaves the user's Mac: the engine talks only to an Ollama
server on the same machine. The choices made in building it, and how it was checked, are
in [DL-0082](../design-log/0082-ai-attack-paths/README.md).

## Setup

1. Install Ollama from https://ollama.com/download and open it.
2. In Terminal: `ollama pull qwen3.5:9b` (6.55 GB; for a Mac with 16 GB or more).
3. Start the engine with `tmodel serve --enable-ai`. The app's launcher does not pass
   this switch yet (DL-0078's one switch).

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
tables do.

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
says `"local": true` or `false`. `setup` is `null` when ready.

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
(qwen3.5:9b)") and open Review & Edit. The route writes nothing itself.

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
