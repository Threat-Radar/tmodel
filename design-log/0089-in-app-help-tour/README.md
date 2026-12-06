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
| `apps/desktop/src/guided-tour.ts` | The tour itself: one bubble at a time, with an arrow pointing at its element, Back, Next (Done on the last step) and an end button. The rest of the window is dimmed, clicks outside the bubble do nothing, focus stays in the bubble, and Escape or the browser's Back or Forward ends the tour. A tour can come in parts on different screens, each with its own count and Back. When it ends, focus goes back to the control that started it, else to the first fallback that takes it, never to the page itself. `placeBubble` picks the side; `TourOffer` is the first-run card that asks whether the user wants the tour, remembers the answer (local storage key `tmodel.tour.offer`) and steps aside while a screen the tour doesn't cover shows. |
| `apps/desktop/src/help.ts` | The steps. They fit where the tour starts: on the home screen (the three ways in, then **Get started**, which opens the examples; the tour carries on there as a second part), in the example workspace (model picker, engine status, open buttons, each tab) or in an open project (project name, versions, each page and **Suggest Attack Paths**). Every route ends on Help. The tour opens pages without adding history entries, and doesn't start while another screen, such as Import New Product, is on view. `installHelp` wires the Help page's button and shows the offer once. |
| `apps/desktop/src/help.css` | The Help page, the bubbles, the arrow, the dimmed spotlight and the offer card, all from `theme.css` tokens, so light and dark mode both work. Motion only when the system allows it. |
| `apps/desktop/index.html` | A **Help** tab in the main menu and its page: what tmodel does, a seven-step walkthrough from import to risk score, what each page shows, AI setup, a glossary and troubleshooting. The page names the browser preview's limits when it runs there. |
| `apps/desktop/src/main.ts`, `app-navigation.ts` | `help` as an app view, so `#help` links work, and the tour and offer installed at start-up, told which screen is the import's. `AppNavigation.withoutHistory` lets the tour change pages without adding history entries. |
| `apps/desktop/src/project-view.ts`, `project-controller.ts` | **Help** in a project's side menu, and the project menu following the app to Help (so the Risk Score panel hides). Each project menu button carries `data-project-page`, which the tour uses to find it. |
| `apps/desktop/src/help.test.ts` and updated tests | 27 new tests (placement, the tour's parts and steps, skipping, focus, Escape, Back and Forward, including Back to an entry with the same hash at any step, the offer, the steps for each place, the Help page's wiring beside an import screen) plus checks for the new tab, the project menu, the Help page's markup and page changes without history. |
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
  packaged app's WebKit view. The WebKit focus fix below is covered by tests that
  copy WebKit's behavior (a click leaves focus on a container around the button,
  or on the page), not by a run in the packaged app.
- Two small things outside @kriishnaa-18's five findings are left as they are,
  since she asked to keep the second round to them: answering the first-run offer
  with **No thanks** can leave keyboard focus on the page, and starting the tour
  from Help doesn't count as answering the offer, so the offer can still ask
  afterwards.

## Second round: @kriishnaa-18's review

@kriishnaa-18 reviewed 58e2233 and requested changes, with five findings, and asked
that the fixes stay scoped to them. Each finding, its cause and what changed:

1. **The first-run offer sat on top of Import New Product (P2).** The offer card
   stayed up when the import screen opened, and **Take the tour** from there
   started the example workspace's tour although the workspace was hidden: a step
   opened a tab through the address bar, the home screen took the new address as a
   link and opened the workspace behind the import. Now the tour starts only while
   the home screen or the workspace is the screen on view, the offer steps aside
   while another screen (the import) shows and comes back when the user returns,
   and each part of the tour checks that its screen is on view before any step
   opens a page.
2. **The browser's Back changed the page under the tour (P2).** Each step that
   opened a tab added a history entry, so Back went to the previous tab while the
   bubble stayed put. Now the tour's page changes replace the current history entry
   instead of adding one (`AppNavigation.withoutHistory` uses
   `history.replaceState`, which fires no `hashchange`), and Back or Forward during
   the tour ends it. It ends on `hashchange`, the event the app itself changes pages
   on, so by then the page the user went to is on screen and takes the focus;
   `popstate` comes before the app has switched. Ending was chosen over keeping the
   tour in step with the page: not every page Back can reach has a step (the
   Library's catalogs share one), and the user can take the tour again from Help.
3. **Back stopped working after the home screen opened the examples (P3).**
   **Get started** removes the home screen for good, so there was nothing to go
   back to. Of the two remedies offered, the tour now comes in two parts: the home
   screen (four steps), then the examples (eight steps), each with its own count
   ("Home screen · 1 of 4", then "Examples · 1 of 8") and with Back inside the
   part. Making the move reversible would mean bringing back a screen the app
   removes for good. The last home-screen step now says that the home screen closes
   and the tour carries on with the examples.
4. **Escape didn't give focus back in WebKit (P3).** WebKit, which the packaged app
   uses, doesn't focus a button when it is clicked, so the tour remembered whatever
   held focus instead (the workspace around the button, or the page itself) and
   gave focus back to that. Now the Help page's button passes itself as
   the place focus returns to, the page itself never counts, and when that place is
   gone or hidden the tour tries the selected tab, the project page, the home screen
   and the workspace in turn, checking that focus really moved.
5. **Help and the README were wrong or silent on three points (P3).** Both now say
   that a new project needs an empty folder (a folder with files is refused, and an
   existing project is opened with **Open Existing Project** on the home screen or
   **Open Project** in the workspace); that an imported model lists the product's
   parts and known vulnerabilities but has no threats or attack paths yet, so
   **Attack Paths** and **Risk Score** start empty until **Suggest Attack Paths**
   drafts some, which it does from the vulnerabilities the import's scan found
   (without a scan there is nothing to draft from); and that risk is a number from 1
   to 5 for each of safety, financial, operational and privacy, looked up from the
   recorded feasibility and impact ratings in the example table of ISO/SAE 21434
   Annex H, which the standard offers as an example and doesn't require. The most
   feasible route counts, vulnerability scores (CVSS) and mitigation status don't
   change the number, and a missing rating stays unresolved. The walkthrough now
   drafts paths with AI before following and reviewing them, since an imported model
   has none until then, and the tour's step text says the same. Sources:
   `engine/RISK.md`, `engine/engine/model_workspace.py` (the folder rule),
   `engine/engine/import_sbom.py` (what an import produces) and
   `engine/engine/ai_paths.py` (what the AI drafts from).

Nothing outside these five findings changed. Each fix has a test that fails when
that fix alone is undone; this was checked by undoing the twelve pieces one at a
time in a scratch copy.

A second agent then checked this round, given the code but not these
conclusions. That is an AI check, not a human review. It confirmed the five
fixes in the app's real code paths and found three gaps inside them, fixed
before this round went up: the new text promised AI drafts for any imported
model, but drafting needs the vulnerabilities a scan brings (`ai_paths.py`
refuses with `nothing_to_draft` otherwise); one new sentence said drafts stop
being proposals once a person accepts them, while the app keeps a proposal
proposed until the sponsor accepts it, so the page's existing wording ("They
count only after a person accepts them in Review & Edit") is used instead; and
after Back, focus went to the page being left, because the tour ended on
`popstate`.

## Third round: @kriishnaa-18's re-review

@kriishnaa-18 re-reviewed ed7bdb1 and found four of the five findings resolved.
One P3 on browser history remained: Back or Forward between two history entries
with the same hash left the tour open. She asked that `popstate` be handled
alongside `hashchange`, with a targeted regression test.

**Cause.** The second round ended the tour on `hashchange` alone. Back or Forward
to an entry with the same hash fires `popstate` and no `hashchange`, and the
tour's own page changes make such entries. Started from Help, the tour replaces
Help's entry as it opens each tab, so once it opens Attack paths, Help's entry
reads `#paths`, the same as the entry before it when the user came to Help from
Attack paths. Back then fired no `hashchange`, and the tour stayed open.

**Change.** The tour now listens for `popstate` too. It remembers the address's
hash each time it shows a step, after any page it opened for that step. On
`popstate`, if the hash is still that one, no `hashchange` will follow, so the
tour ends there. If the hash changed, it leaves the ending to the `hashchange`
that follows, so focus still lands on the page Back reached: the reason the
second round stopped ending on `popstate`. Both listeners come off when the tour
ends.

**Tests.** A new test starts a tour on Help, lets its step open Attack paths and
fires `popstate` with the hash unchanged: the tour ends, focus goes to the
selected tab, and no listener is left. A second new test does the same in a
two-step tour whose second step opens Attack paths, so the hash must be taken
at each step, not only the first; a check of this round by a second Claude Code
agent found that case untested. The second round's Back test now changes
the hash before it fires `popstate`, as a browser does, and still checks that
`popstate` alone doesn't end the tour when a `hashchange` will follow. The
"shows nothing" test checks that no `popstate` listener is left either. Undoing
any one of five parts (the listener, taking the hash after the step's page
change, taking it at every step, the hash check, removing the listener) fails a
test.

Nothing else changed in this round.

## Human review status

@Clovier asked for this work. @kriishnaa-18 reviewed the first round and requested
changes; the second round above answers them. Her re-review of the second round
found four of the five resolved, and the third round answers the last one.
Nothing in it has been accepted yet:
the help text, the tour's steps and the README restructure are proposals for review
in the pull request. No `DEC-*` is touched. The Help page and the README keep the
project's rule that AI drafts are proposals until a person accepts them.

## Validation

First round:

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

Second round, after @kriishnaa-18's review:

- `npm run typecheck`: no errors. `npm run build`: passes. `npm test`: 1,036
  tests, 1,034 passed. The two failures are the ones above: the contrast test
  (the machine's appearance is still dark) and the popover focus test, which
  passed in three runs on its own.
- A trial merge with current `main` (7a6d05d) is clean. On it: no type errors,
  the build passes, and `npm test` gives 1,046 tests, 1,045 passed, the one
  failure being the contrast test. Its browser preview bundle is byte for byte
  the one in `docs/app/`, since `main`'s new code is desktop-only.
- Each fix's test fails when that fix alone is undone: twelve pieces, one at a
  time, in a scratch copy.
- `render_app.py --check`, `check_links.py`, `check_identities.py`,
  `bin/validate-archdoc` and the publishing tests (40): pass.
- In headless Chrome at 1280 by 800, through the development server with the
  mock project backend: the offer hides when Import New Product opens and comes
  back on its Back. From the home screen the tour runs "Home screen · 1 of 4" to
  "4 of 4", then "Examples · 1 of 8" to "8 of 8", with Back off at the start of
  each part and working inside it. The tour adds no history entries, and Back
  during the tour ends it with focus on the tab of the page Back reached, at the
  first step too. After a click from a script, which like a click in WebKit
  doesn't focus the button, Escape gives focus back to the Help page's button,
  or to the selected tab once the tour has moved on. The 9-step project tour
  still ends on Help. In the rebuilt browser preview the tour runs its 6 steps,
  and Back during it ends it the same way.
- Not checked: the packaged app's WebKit view, and the engine's tests, since no
  engine file changed.

Third round, after @kriishnaa-18's re-review:

- `npm run typecheck`: no errors. `npm run build`: passes. `npm test`: 1,038
  tests, 1,037 passed; the one failure is the contrast test again (the machine's
  appearance is still dark).
- Undoing any one of the five parts of the change fails a test.
- `render_app.py` rebuilt `docs/app/`: only the app bundle changed, and
  `--check` says it is up to date.
- In headless Chrome at 1280 by 800, through the development server with the
  engine (no mock): after Attack paths, then Help, the tour started on Help
  reached "4 of 7" on Attack paths without adding a history entry, and Back, to
  an entry with the same hash, ended it with focus on the Attack paths tab.
  Started on Help after Model report, Back still ends the tour once the app has
  switched, with focus on the Model report tab. In the rebuilt browser preview
  the same steps reached "3 of 6" on Attack paths, and Back ended the tour the
  same way.
- Not checked: the packaged app's WebKit view, and the engine's tests, since no
  engine file changed.
