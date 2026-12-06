# DL-0089: In-app help, a guided tour, and a README for users and the next team

## Request

@Clovier asked an agent (Claude Code) to "start the in app user instruction next,
also update the README so that next team can easily take over and users can also
read and see how to use our tool. Make sure it's easy to understand and
digestible. For the in app user instruction, we can ask a user if they want to
take a tour, if they click yes, then we guide them with little bubble text boxes
with arrow pointing to the items we think are relevant and informative, make sure
there's also a help tab somewhere on the menu in app".

Before this change the app had no help page or tour: the home screen gave a
one-line description per option, and only the import dialog and the AI panel
explained their own steps. The
README still described the views as read-only and gave a broken first-launch step.

## Produced

| file | what it does |
|---|---|
| `apps/desktop/src/guided-tour.ts` | The tour itself: one bubble at a time, with an arrow pointing at its element, Back, Next (Done on the last step) and an end button. The rest of the window is dimmed, clicks outside the bubble do nothing, focus stays in the bubble and Escape ends the tour. `placeBubble` picks the side; `TourOffer` is the first-run card that asks whether the user wants the tour and remembers the answer (local storage key `tmodel.tour.offer`). |
| `apps/desktop/src/help.ts` | The steps. They fit where the tour starts: on the home screen (the three ways in, then **Get started**, which opens the examples and carries on there), in the example workspace (model picker, engine status, open buttons, each tab) or in an open project (project name, versions, each page and **Suggest Attack Paths**). Every route ends on Help. `installHelp` wires the Help page's button and shows the offer once. |
| `apps/desktop/src/help.css` | The Help page, the bubbles, the arrow, the dimmed spotlight and the offer card, all from `theme.css` tokens, so light and dark mode both work. Motion only when the system allows it. |
| `apps/desktop/index.html` | A **Help** tab in the main menu and its page: what tmodel does, a seven-step walkthrough from import to risk score, what each page shows, AI setup, a glossary and troubleshooting. The page names the browser preview's limits when it runs there. |
| `apps/desktop/src/main.ts`, `app-navigation.ts` | `help` as an app view, so `#help` links work, and the tour and offer installed at start-up. |
| `apps/desktop/src/project-view.ts`, `project-controller.ts` | **Help** in a project's side menu, and the project menu following the app to Help (so the Risk Score panel hides). Each project menu button carries `data-project-page`, which the tour uses to find it. |
| `apps/desktop/src/help.test.ts` and updated tests | 17 new tests (placement, the tour's steps, skipping, focus, Escape, the offer, the steps for each place) plus checks for the new tab, the project menu and the Help page's markup. |
| `docs/app/` | The browser preview rebuilt with `render_app.py`; only the app bundle changed. |
| `README.md` | Reorganized for two readers: **Use the app** (the tour, the seven steps, the pages, AI setup) first, then **Try it in five minutes**, then **Take over the project** (how the pieces fit, where things live, setup, checks, how the team works, known limits, open work), with the model reference after. Stale lines fixed: the views are no longer read-only, the packaged app bundles the library, and the first-launch steps are complete. |

## Choices made here, and what was left out

These are the agent's choices. No person has reviewed them yet; the pull request
is where they get accepted or rejected.

- **No tour library.** Shepherd.js, Driver.js and Intro.js were considered and
  left out: each adds a dependency to review and a third-party notice to carry,
  for what is about 400 lines here, and its styles would fight the app's theme
  tokens and focus rules.
- **The offer is a corner card, not a modal dialog.** It never blocks the home
  screen, a keyboard user reaches it with Tab, and it asks once. Answering either
  way stores the answer; when storage is unavailable it asks again next launch.
- **The tour is modal while it runs.** Clicks outside the bubble are ignored so
  the arrow can't end up pointing at a screen that changed underneath it. Steps
  that describe a page open it, so the user sees what the bubble talks about.
- **Steps whose element isn't there are skipped, and not counted.** The browser
  preview has no engine status or project buttons, and a build without projects
  marks those options hidden, so one list works everywhere.
- **The bubble goes on the roomier side.** Choosing between above and below by
  room, not by a fixed order, keeps the bubble on the same side for a row of
  targets whatever each step's text length.
- **No native macOS Help menu.** The request asked for a Help tab in the app's
  menu, and a native menu would need Rust changes and wouldn't exist in the
  browser preview.
- **The narrow layout is unchanged.** Below 720 px the main tabs already wrap two
  to a row, so Help sits on a third row there. Three columns were considered
  and rejected: with the Library picker showing, they leave tabs too narrow.

Limits:

- The tour finds elements by id, class and `data-*` attribute. Renaming one of
  those means updating its step; the tests list every step, so a rename shows up.
- The Help page and the README describe today's flow in words. When a flow or a
  label changes, they need the same change.
- Checked in Chrome only (headless, through the development server with the mock
  project backend, and through the rebuilt browser preview). Not yet checked in the
  packaged app's WebKit view.

## Human review status

@Clovier asked for this work. Nothing in it has been accepted yet: the help text,
the tour's steps and the README restructure are proposals for review in the pull
request. No `DEC-*` is touched. The Help page and the README keep the project's
rule that AI drafts are proposals until a person accepts them.

## Validation

- `npm run typecheck`: no errors. `npm run build`: passes.
- `npm test`: 1,027 tests. In the last full run 1,026 passed. The one failure is
  the risk-button contrast test, which fails the same way on an untouched copy of
  `main` because the machine's appearance is set to dark. The popover focus test in
  `canvas-layout.test.ts` also fails now and then when all the browser tests run at
  once, on the untouched copy too; it passes on its own.
- `render_app.py --check`: `docs/app/` is up to date.
- In headless Chrome at 1280 by 800, light and dark: the offer shows once, and
  **No thanks** is remembered; the tour runs 12 steps from the home screen into
  the examples, 9 in a mock project and 6 in the browser preview, and ends on
  Help; Escape and the end button end it; Done gives focus back; Back is off where
  there is nothing to go back to; Risk Score then Help hides the risk panel. At
  720 by 560 every bubble stays inside the window.
