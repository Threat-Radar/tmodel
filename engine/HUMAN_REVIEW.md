# Local human review API — #289

This implements C7's review backend using the existing schema and risk engine. Physical storage
belongs to #288 and the interface belongs to #290. Merge #288, then #289, then
#290, with #269's exact relationship and risk-scope fixes available first.

## Integration status

The review service now uses #288's real `ProjectWorkspace` on the same server as
its workspace routes. `make_desktop_server(host_token=..., reviewer_identity=...)`
constructs the project registry and `HostReviewAPI` together; `serve` uses this
factory. The CLI reads `TMODEL_REVIEWER_ID` only with `--projects`, alongside the
host token. The native launcher passes `--projects --enable-import` only when it has private
host credentials. Without them, ordinary browsing remains read-only.

The workspace implementation merged in #298, and #301's corrected schema checker
merged at `510e270`. This branch incorporates both. The standalone engine validates
every open and saved model using the bundled checker and schema files without
LinkML. Invalid date/time provenance is refused; valid offset timestamps, including
lowercase RFC 3339 `t`/`z`, survive review and rating saves unchanged. No alternate
storage implementation or risk formula is introduced here.

Real-project HTTP tests cover first review and rating saves, metadata, corrections,
reopening after a server restart, immutable earlier YAML, stale/concurrent saves,
permission failures and failed disk writes. A separate packaged-engine test runs
the same authenticated save/reopen flow with no source checkout, system Python or
LinkML. Synthetic judgments in tests are not project human sign-offs.

#269 and #301 are merged. Review this backend, then integrate #290/#295 and the
import screens. The combined native picker/review/recalculation rehearsal is tracked
separately; backend or packaged-engine tests alone do not declare all of C7 complete.

### Native session and reviewer identity

`project_host_session` and `project_host_step` implement #290's native command
names. Only the application's own main window can invoke them. Native dialogs
choose file/folder paths; webview requests cannot supply paths or reviewer IDs.
The host sends those path grants directly to #288's host-only routes, with no
Origin header. Cancelling a dialog returns null. Imported YAML is staged in a
private temporary directory outside the chosen project folder. The workspace
copies those exact source bytes into its project; the native host then removes
only its temporary source. There is no second Save dialog that can accidentally
make the selected project folder nonempty. Existing sources are preserved.

The host creates a fresh cryptographically random session token per engine launch
and a persistent random installation identifier in a private `reviewer-id` file
under the app's local-data directory. The reviewer ID combines that installation
identifier with the process's real OS user ID. It identifies the local OS account;
it does not certify a person's legal identity or grant a sponsor role. A trusted
host session grants read/review/rate on opened models only. Missing private
identity storage disables writes while preserving ordinary read-only browsing.

Before disclosing a bearer token or a selected path to the fixed engine port,
Rust obtains a fresh 32-byte challenge's HMAC-SHA256 proof from
`GET /host/health?challenge=<64 lowercase hex>`. The domain is
`tmodel-host-session-v1:` followed by the ASCII challenge. The engine signs with
the session token; Rust verifies the MAC. The proof route rejects every Origin
header, requires no bearer, and returns no token. An unrelated health string or a
replayed proof does not establish the session. An external engine is read-only
from this desktop session. Tokens stay out of URLs, YAML, logs and command-line
arguments; responses use `Cache-Control: no-store`.

Native project operations opt into a persistent proof connection with
`X-Tmodel-Project: 1`. Rust validates the bounded, unambiguous response framing,
fresh proof and keep-alive before sending a bearer or selected path on that exact
socket. Connection loss fails the operation; it never reconnects or retries with
the privileged payload. This works with import disabled. For #296's native import
uploader, an import-enabled engine also accepts `X-Tmodel-Import: 1` for its
same-socket upload. Both opt-ins use a 30-second idle limit. Ordinary probes
retain their close-after-reply behavior. These headers do not enable import,
disclose a token or grant review permissions. The webview's separate session and
review transport contract is unchanged by the native project-call correction.

A read-only imported model can refresh without an existing reviewer Party. On the
first permitted save, the host's verified local reviewer Party is added atomically
to the editable copy with its review/rating changes. Existing Parties are never
reclassified, original AI provenance remains intact, and canonical proposal
acceptance remains restricted. This is the implemented local identity policy for
team review, not an accepted architecture decision.

## Operations

All operations use JSON POST requests and `Authorization: Bearer <session>`.
The existing GET API and approved-vector restrictions are unchanged. Requests
with a foreign Host or Origin are rejected, including when a token is supplied.
Tauri production/dev origins support preflight; a local native client can omit
Origin but still needs a token. Requests are bounded to 256 KiB and 100 changes
of each type, with unique JSON keys and no nonfinite numbers. A modest oversized
body is drained within the existing timeout before returning a validation error,
so closing unread input does not reset the connection before the UI gets it.

| Shared name | HTTP route | Revision field | Result |
| --- | --- | --- | --- |
| getReviewContext | `/reviews/context` | `revision` | Targets, provenance, current reviews/history, ratings, actions |
| submitReview | `/reviews/submit` | `expected_revision` | Saved revision and all refreshed views |
| saveRatings | `/reviews/ratings` | `expected_revision` | Saved revision and all refreshed views |
| saveModelChanges | `/reviews/changes` | `expected_revision` | One atomic review/rating save and all refreshed views |
| refreshModel | `/reviews/refresh` | `revision` | All views from that exact saved revision |

Use `saveModelChanges` for a Save button that includes reviews and ratings.
Calling submitReview and saveRatings in succession is not an atomic combined save.
Successful responses always include `model_id` and `revision`.

Saves may include a nonblank `description` of at most 500 characters, matching
the workspace version metadata limit. The project
adapter stores it (or a default description) and a calculated-risk summary in the
same `save_version` operation as the YAML. The summary records the matrix, number
of assessments, incomplete count and highest **known calculated** score per
S/F/O/P category (null when none is known). A known maximum alongside incomplete
assessments must not be presented as a complete overall assessment.

Context and save requests identify `model_id`, the appropriate revision field,
`matrix`, `threat_id` and `route_id`. The matrix must explicitly be
`annex-h-table-h8` (the existing illustrative table profile). Route IDs come from
the revision-tagged `review_targets.routes` inventory (the same content IDs as
#63's calculated routes); do not construct them from display labels. The frontend
must retain this inventory independently of effective risk routes so a rejected
Assertion-only relationship remains available for correction.
For an impact-only assessment, use a `review_targets.threats` entry and explicit
`route_id: null`; this grants no route review or feasibility access. See #310 below.
`refreshModel` needs only model_id, revision and matrix; it accepts the selection
fields as well. No operation accepts a filename, path, claimed reviewer identity,
role, Assertion status change or arbitrary document patch. Unknown fields fail
validation rather than being silently ignored.

## Save payload

The common selection fields are followed by any of these lists:

```json
{
  "model_id": "local:one",
  "expected_revision": "r1",
  "matrix": "annex-h-table-h8",
  "threat_id": "threat:t",
  "route_id": "route:<id returned by risk calculation>",
  "reviews": [{
    "assertion_id": "assertion:path",
    "verdict": "accepted",
    "rationale": "Explain the human decision here.",
    "annotation": "Optional note."
  }],
  "feasibility": [{"attack_path_id": "path:a", "rating": "high"}],
  "impacts": [{
    "risk_score_id": "risk:r",
    "damage_scenario_id": "damage:d",
    "stakeholder_id": "party:reviewer",
    "values": {"safety": "severe", "privacy": "major"}
  }]
}
```

The full executable fixture and context/save/error mocks are in
[`examples/human-review/contract.json`](examples/human-review/contract.json).
They contain synthetic test judgments, not project sign-offs. No credentials are
included. The initial YAML is in the same directory.

### Exact review targets and permitted corrections

Context resolves a computed route to all unambiguous authored `rating_paths`.
Feasibility owners, their displayed values and write permissions come strictly
from that threat's effective route. The broader review inventory supplies exact
Assertions for correction, including rejected canonical links, but never adds
feasibility owners. A review-only inactive route has no `rating_paths`, no
feasibility value and no feasibility-save permission. It still offers exact
Assertions for the authored paths' `realizes_threat` relationship to the selected
threat, plus Assertions whose subject is that threat. It returns the
whole Assertion so the UI can show subject, predicate and object before a verdict.
The client must select an Assertion ID, never just a displayed route label.

Broad OR paths do not provide a per-alternative rating or review target. Context
reports `route_specific_path_required` when no unambiguous authored path exists;
a model author must supply separate route records before rating an alternative.
This API does not create graph structure to resolve that ambiguity.

Verdicts are `accepted` or `rejected`; rationale is required and nonblank. Rationale
and annotations are limited to 4096 characters each. The server creates the Review
ID and binds `reviewer` to the verified principal. An annotation uses the existing
`Review.description`; rationale uses `Review.justification`.

To correct a review, send its `review_id` together with the exact Assertion ID.
Only the authenticated person's matching review can be corrected. Other reviews
remain unchanged. An existing own review cannot be silently replaced by omitting
its ID. Omitting annotation preserves an existing note; an empty string clears it.
Duplicate updates to the same target in one request fail validation.

A correction changes that Review in the new document revision. The previous
revision retains its original content. Context history shows each transition of
a Review ID and its revision, through the requested revision. An accepted →
rejected → accepted sequence retains all three entries even if the final content
matches the first. Unchanged reviews across rating-only saves are not duplicated.
No new schema fields, timestamps, supersedes links or deletion operations are
invented. Assertion status, evidence, asserted_by/at and generated_by are preserved.
A local accepted verdict never calls `tmodel accept` or promotes a proposed
Assertion to canonical accepted status. Existing review-state rules still apply.

### Rating scope

Feasibility is stored on the selected route's authored AttackPath:
`high`, `medium`, `low`, `very_low`, or null to clear. A broad OR rating cannot be
assigned to one alternative. If multiple authored records own the same route,
conflicting or missing ratings stay unresolved until the author explicitly fixes
them; saving one value does not overwrite the other records.

Impact is a partial S/F/O/P update to one existing RiskScore. The score must belong
to the selected threat, and its damage scenario and stakeholder must match the
request exactly (including null if originally absent). Values are `negligible`,
`moderate`, `major`, `severe`, or null to clear. Omitted categories keep their
existing values; an absent category is never invented. Do not merge stakeholder
scopes. Changing a stakeholder, damage link or graph structure is outside C7.

## Workspace and consistency contract

`engine/review_workspace.py` defines `ModelRevision`, `ReviewWorkspace`,
`ReviewPrincipal` and structured `ReviewError`. The required adapter operations:

| Operation | Guarantee |
| --- | --- |
| read(model_id, revision) | Isolated document for exactly that revision, with editable flag |
| history(model_id, revision) | Ordered snapshots through that revision, no later/foreign content |
| validate(document) | Full selected ExampleModel container/schema validation |
| commit(model_id, expected_revision, document) | Revalidate and compare current revision atomically; retain old revisions; return new revision |

`ProjectReviewWorkspace` adapts these operations to #288's published contract:
`read`, `history` and `validate` delegate to its project instance; `commit_version`
calls `save_version(model_id, expected_revision, document, description=..., summary=...)`.
That method must return the new revision string, save metadata atomically with
the document and enforce the guarantees above. The integration tests exercise these calls against real project folders, as well
as a fresh server reopening the same model ID and saved revisions.

IDs and revisions are opaque strings, at most 256 characters. Physical paths are
never frontend identifiers. The adapter must not alter the candidate on commit.
If a model disappears or a revision is unavailable, raise `not_found`. On a stale
save, raise `revision_conflict` with `current_revision`; no write may occur. On
schema failure raise `validation_error` with the affected field. On I/O failure
raise `save_failure`. Error messages must not expose paths or credentials.

The service detaches a candidate, checks permissions and exact targets, validates
all changes and derives all views **before** the atomic commit. Thus an analysis
failure cannot save a partly applied update. A successful response uses those
same candidate views tagged with the newly saved revision, never a later reread.
Refresh reads an explicit revision, not the latest model behind the client's back.

A success response includes:

- `graph`: existing graph projection plus model_id/revision and an opaque file label.
- `attack_paths`: model_id/revision and per-threat `responses`.
- `risk`: existing calculated-risk response plus model_id/revision.
- `review_targets`: model_id/revision and `routes`, each with `threat_id`, `route`
  (the existing rated-route shape), `effective`, and exact `assertion_ids`.
  Canonical authored Assertion-only path links remain in this review inventory
  after human rejection, with `effective: false`; they are not inserted into
  effective graph, path or risk outputs. Context adds `review_target_not_effective`
  for such a selection. Proposed links to an unrelated threat do not grant access.
- `report_data`: a complete existing frontend `ModelReportInput`, with model_id and
  revision added. Its model summary/counts, graph and attackPaths all derive from
  the candidate. The frontend can call its existing report builder on this object.

The `file` values in these DTOs are opaque local model labels for compatibility
with the report types. Do not send them to the legacy approved-vector GET routes.
Use the supplied data or refreshModel. After a successful save, replace all view
caches together. On a conflict or failure, retain unsaved user edits.

The risk service reuses #63's per-route ratings and worst-risk-per-category
calculation and existing relationship-review rules. A direct authored
`realizes_threat` slot remains modeled after a negative evidence review. An
Assertion-only canonical link requires a positive human review to contribute to
effective paths and risk; rejecting it can therefore remove its effective route.
The separate review inventory keeps that target correctable without restoring it
to the calculation. Missing or conflicting ratings remain unresolved.
Neither mitigation status nor recorded historical aggregate risk substitutes for
the existing calculation.

## Errors

```json
{"error":{"code":"revision_conflict","message":"Reload before retrying.","current_revision":"r2"}}
```

| Code | HTTP status | Frontend behavior |
| --- | --- | --- |
| validation_error | 422 | Show optional fields[].field/message; preserve edits |
| permission_denied | 403 | Disable restricted action; do not retry as another claimed reviewer |
| not_found | 404 | Model/revision unavailable; preserve edits |
| revision_conflict | 409 | Offer reload/reconciliation; never silently discard edits |
| save_failure | 503 | Preserve edits and allow retry |
| workspace_failure | 503 | Workspace/session adapter unavailable; do not enable saves |
| internal_error | 500 | Preserve edits and report an unexpected failure |

The default CLI returns workspace_failure for these operations unless the host
explicitly configures projects and a verified identity. A token without a reviewer
identity enables workspace operations only. The native app supplies both through
its private session; an externally running engine receives no native write grant.


## Integration with the import route

`make_desktop_server` and `serve` accept `import_enabled` independently of the
workspace token and verified reviewer identity. The CLI forwards `--enable-import`
alongside `--projects`; optional Python startup switches remain keyword-only.
Enabling import does not grant review permissions, and
turning import off does not disable review saves. Both use the same loopback
server and workspace registry. Import retains its separate body limit and CORS
contract, while review operations still require the authenticated host session.

An imported model can be opened and refreshed before any reviewer Party exists.
Importing parts and vulnerabilities does not create threats, authored routes or
risk ratings. This integration does not add AI proposal persistence: the AI
backend must coordinate authenticated, revision-checked saving through the same
workspace without dropping existing records or automatically accepting proposals.

## First human RiskScore — #310 contract

The existing impact update requires an exact existing RiskScore ID. A threat
with no score can instead use the additive `create_risk_score` operation below
through `/reviews/ratings` or the atomic `/reviews/changes` save. This is a
proposed frontend handoff for #305; it does not implement its creation form.

### Context and permissions

`getReviewContext` additionally returns:

- `permitted_actions.create_risk_score`: true only for an editable model, a
  verified human with `rate` permission, no existing RiskScore for the selected
  threat, and at least one effective `realizes_damage` link.
- `risk_score_creation.damage_scenarios`: the existing DamageScenario records
  effectively linked to this threat. Direct authored links follow the existing
  engine rules; an Assertion-only link must satisfy the same review rules used
  by the risk engine. An unrelated model damage record is not a valid choice.
- `risk_score_creation.stakeholders`: eligible existing model Parties whose
  `party_kind` is `person` or `organization`, with their `id`, optional `name` and
  `party_kind`. The engine owns and enforces this eligibility on both reads and
  saves; software agents and unclassified Parties are excluded. These are
  reporting-context choices, not a claim that every Party owns the damaged assets.
- `risk_score_creation.stakeholder_optional`: true. The request must explicitly
  name one of those Parties or send null. The reviewer is never selected by
  default; a native Party provisioned by this same save is not yet an option.
- `risk_score_creation.problems`: `risk_score_already_exists` or
  `damage_scenario_required` when those preconditions are unsatisfied. Read-only
  models and principals without rating permission cannot create even when this
  list is empty.

Refresh responses also expose `review_targets.threats`, a revision-tagged list
of `{ "threat_id": "<existing threat>", "route_id": null }` selections, including
threats with no authored/reviewable path. Pass that exact threat and explicit null
to `/reviews/context` for an impact-only assessment. Its `route` is null and its
`attack_paths`, `assertions`, review history and review states are empty;
`save_feasibility`, `submit_review` and `correct_own_review` are false. Rating
permissions and damage eligibility otherwise follow the same rules above.
No fake route is created. Omitted or invalid non-null route IDs are errors and
never silently select threat scope. Ordinary route selections remain unchanged.

Existing `save_impacts` remains false until a score exists. Existing clients
continue parsing their known fields; the frontend must explicitly read the new
permission and context before offering creation. A rejected review-only route
can still receive threat-scoped human impact input; it gains no feasibility
owners or effective attack paths, and absent routes keep calculated risk unknown.
Existing RiskScores keep their saved stakeholder, including a legacy software
agent reference; this new-choice policy does not rewrite or block exact-ID
impact updates to those scores.

A first-assessment draft is scoped to its project, target and originating revision.
Historical views keep it read-only. To continue it on a current version that still
permits creation, choose **Use draft on this version**. If a RiskScore already
exists on the current version, review and discard the incompatible draft before
editing the existing score by its persisted ID.

### Request and result

Use the ordinary selection, explicit matrix and expected revision:

```json
{
  "model_id": "project:<opened model id>",
  "expected_revision": "v001",
  "matrix": "annex-h-table-h8",
  "threat_id": "threat:example",
  "route_id": "route:<from review_targets>",
  "create_risk_score": {
    "damage_scenario_id": "damage:example",
    "stakeholder_id": null,
    "values": {"safety": "severe", "privacy": "major"}
  }
}
```

For impact-only creation, replace `route_id` with explicit null using the threat
inventory above. The same selection supports later exact-ID impact updates.
Reviews and feasibility changes still require an exact route selection; sending
either in threat-only scope fails atomically, even when the model has other paths.

The creation object accepts only those three fields. At least one supported
category must have a non-null human rating. Other categories may be omitted or
explicitly null and remain unresolved. Values use the existing severity enum.
No client-chosen score ID, threat, route list, aggregate feasibility, mitigation
status or derived risk is accepted in this object.

A successful save adds `created_risk_score_id` to the normal saved-revision
response. Every graph/report/path/risk view describes that saved revision.
Fetch its review context to retrieve the persisted score and ordinary update
permissions. Refresh and reopen return revision views as before; the creation
ID is an operation result, not additional revision metadata.

Creation can be combined with reviews and permitted route feasibility changes
in one `/reviews/changes` request. Do not combine it with `impacts` updates;
put the initial values in the creation object. `/reviews/submit` does not accept
creation. For later edits, use the existing `impacts` array with the returned
score ID and exact saved damage/stakeholder scope.
If a route has no feasibility rating, the form should ask the human for both
impact and route feasibility in that same save when a calculated risk is wanted.
Impact alone can be saved; risk stays unresolved while feasibility or a route is
missing. The backend never substitutes an automatic feasibility value.

The chosen damage must be effective both in the initial context and in the final
candidate after all combined reviews/ratings have been applied. A rejection or
conflicting review that removes its only effective `realizes_damage` link returns
`validation_error` (HTTP 422, field `damage_scenario_id`) before any commit. The
whole save, including reviews, provisioned reviewer and feasibility, is discarded.
If another effective link remains, the scope is still valid. The existing
schema checker and all refreshed views then use that same final candidate.

This endpoint creates only the first assessment for a threat. If any RiskScore
already exists for that threat, creation fails with `validation_error`; it does
not add another scenario/stakeholder scope or silently update a matching record.
Those broader authoring operations remain outside this narrowly scoped API.
Concurrent/stale saves use the existing compare-and-save: at most one commits,
and an old-revision retry returns `revision_conflict` without adding a duplicate.

The new RiskScore stores only the chosen threat, damage, optional stakeholder
and human impact inputs. It does not freeze the selected route into
`attack_paths`: the existing calculator still considers every effective route
of the threat. Feasibility remains on authored AttackPaths. No mitigation status,
historical aggregate risk or review/approval is invented. Missing mitigation
status remains an explicit incomplete peer input even when some risk categories
can be calculated. Previous reviews, scores and machine provenance are preserved.

Executable synthetic handoff:
[`examples/human-review/first-risk-score-contract.json`](examples/human-review/first-risk-score-contract.json),
from [`first-risk-score.yaml`](examples/human-review/first-risk-score.yaml).
The examples show initial permission/context, a combined save, the new ID,
partial S/F/O/P results, subsequent update permissions and a stale retry.
[`first-risk-score-impact-only-contract.json`](examples/human-review/first-risk-score-impact-only-contract.json)
adds a synthetic source model, discoverable threat-only selection, impact-only
creation and exact-ID update, eligible stakeholders, read-only/permission/scope
failures and rejection of a combined save that invalidates damage scope. Both
files are generated and checked by executable tests, not manually invented responses.
Coordinate this additive contract with the frontend owner before integrating
production controls; no external agreement is inferred by generating these mocks.
