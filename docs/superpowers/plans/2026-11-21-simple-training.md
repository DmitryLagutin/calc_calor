# Simple training list implementation plan

**Goal:** Show the supplied Full Body routine by weekday in the existing app style, then deploy to production.
**Architecture:** Keep the existing authenticated training API and stored history. Replace the training screen with a read-only weekday picker and exercise cards; no timer, editor, measurements, calendar or long rules.
**Tech stack:** FastAPI, SQLite, vanilla JavaScript, Bootstrap.
**Spec:** User requests in this conversation, including “просто список упражнений по дням”.

## Constraints
- Preserve existing data and other screens. Exercise names, weights, sets and repetitions follow the supplied program.
- Work in this checkout to finish the previously reviewed uncommitted changes.
- Use existing green palette, rounded cards and Telegram light/dark themes.

## Tasks
- [x] Add a Node regression test for out-of-order day responses and errors, recovery days, and displaying the plan rather than a historical session. Run before changing JS.
- [x] Simplify `webapp/training.js` and the training section of `webapp/index.html`; replace training-only CSS. Add authenticated week API coverage and update README.
- [x] Run Python suite, Node tests and syntax checks; inspect mobile light/dark views and review the resulting diff.
- [x] Back up production source/database/image, deploy the verified files, rebuild/restart only calories, verify health and public assets.

## Verification
- Python: 165 passed, 12 external-service integration tests deselected.
- Node: 5 regression tests passed (failed before implementation).
- Chromium: all seven days, light/dark styles, 390px and 320px widths; no page errors or horizontal overflow. Screenshots visually inspected.
- Production: authenticated API checked all 25 exercise prescriptions and both recovery days; database quick_check passed.
- Public HTTPS page and versioned CSS/JavaScript match the tested release; health endpoint returns ok.
- Rollback source/database backup: `/root/backups/calories/release-20261121-211508`; image: `calories-rollback:20261121-211508`.

## Review focus
- A slow earlier response must not replace the last selected day.
- Errors must offer a usable retry without showing an old exercise list.
- Weekend days show recovery, without workout controls.
- Historical sessions must not replace the current plan on the read-only screen.
- Mobile layout and dark colors remain consistent with the rest of the app.
