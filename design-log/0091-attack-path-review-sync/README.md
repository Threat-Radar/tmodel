# DL-0091 Attack path selection in Review & Edit

## Request

Reproduce the reported path-switching failure in an editable OWASP Juice Shop
project. Keep the selected path, its drawing and the review target in sync
while preserving each route's draft and the existing versioned save flow.

## Reproduction and cause

In the installed macOS app, open the login path, choose **Review this path**
and switch to the basket path from the attack-path dropdown. The drawing and
path dropdown disappear while **Threat and route** stays on the login route.
The same failure reproduced through the frontend with real Juice Shop revision
and review responses before the fix.

The path view notified the workbench when the drawing changed, but the workbench
only recalculated the preview's visibility. The selected review route remained
the login route. The CSS for a review selection without a matching path then
hid the newly selected drawing and its controls.

## Changes

- An explicit path choice in Review & Edit selects its effective review route
  in the current project revision. The workbench cancels the previous context
  request and clears the form while the new context loads.
- Choosing a review route displays its matching path when that revision has a
  drawing. When the user chooses a path with no effective review target, the
  app returns to Attack Paths with the selected drawing visible. A report
  refresh follows the remembered review route, including after a save.
- Existing drafts stay keyed by project, threat, route and base revision. The
  selected route's context determines the save payload, and the path selection
  stays on that route during the save.

## Verification

- Native macOS QA used a separately identified app bundle and a disposable
  editable Juice Shop project. Both pickers showed the corresponding drawing
  and review target. A basket feasibility change and a login review draft
  stayed on their original routes when switching.
- Saving the basket rating created Version 2 and left the login review draft
  available. Version 1 remained read-only and byte-identical to the original.
  A comparison of the saved files confirmed that only the basket feasibility
  changed and the recorded reviews were identical across both versions.
- The focused frontend run passed 156 tests. The new cases cover both pickers,
  draft isolation and restoration, the save payload, and a switch attempted
  during a save. Typecheck and the production frontend build passed.
- Rebuilt the browser preview with `docs/publishing/render_app.py` and ran
  `--check`. The checked-in preview already matched the regenerated output.

## Human review

Implementation review is pending.
