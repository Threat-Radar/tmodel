# DL-0090 — Welcome screen startup and entry cards

## Request

Show “Connecting to local engine…” while the installed macOS app initializes
its project session. Keep the welcome layout steady and give users an accurate
message if the session is unavailable. Use four equally sized cards in a
two-by-two grid. Explain how opening a YAML file and creating an editable
project differ, and keep the first-launch tour offer and the Help tour button.

## Implementation

The native host probe starts in a connecting state. While it runs, both Open
Existing buttons keep their usual descriptions and stay disabled. A shared,
polite status line carries the startup message. The line keeps its space after
the message clears, so the logo and cards hold their positions when the buttons
become available. If the probe returns unavailable or rejects, the cards
explain that the desktop app could not establish a local engine session for
projects.

Explore Example Models replaces Get started and opens the built-in examples.
The YAML card explains that the file opens read-only and can become the source
for an editable project. The import card identifies the SBOM and optional scan
used to create an editable project. The tour highlights each card and uses the
Examples card to hand off to the example workspace.

The implementation uses the existing native probe and project availability
checks. Putting the progress message inside each card would add height during
startup and move the centered content when it clears. Updating the existing
cards in place keeps keyboard focus and preserves the tour's highlighted button
if the probe settles during a step.

## Human decisions

The user specified the startup copy, stable layout, four cards, preserved
branding and browser preview behavior, frontend-only scope, and the two
existing tour entry points. The user will create the pull request.

## Validation

- 108 targeted frontend tests passed, covering native probe outcomes, card
  availability and copy, tour handoff and relaunch, project actions, and
  browser preview navigation.
- Frontend typecheck and production build passed.
- macOS WebKit loaded the production frontend with a delayed native session
  stub. All four cards had equal dimensions at 640 and 1100 CSS pixels. The
  cards and logo retained their positions when the session became available.
  The first-launch offer, tour handoff across native readiness, and relaunch
  from Help were also exercised.
- Regenerated the published browser preview for the updated Help copy and app
  bundle. `render_app.py --check` confirmed the generated output with 10
  models and 686 library records.
- Architecture document validation reported zero errors.
