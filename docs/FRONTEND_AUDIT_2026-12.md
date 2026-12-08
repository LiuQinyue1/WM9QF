# Password-Change UI & Frontend Standards Audit (2026-12-05)

## Summary

Regular users now open the password-change modal via the **Account security** card on their profile page, whereas first-time logins requiring a mandatory password change use a dedicated single-column page. Password rules, backend endpoints, and business data rules remain unchanged.

All frontend source files have been reviewed and the issues listed below fixed; however, **it cannot be claimed that all pages are fully compliant with W3C standards or WCAG 2.2 AA**. Static code reviews and DOM unit tests cannot replace runtime HTML/CSS validation, real-browser keyboard navigation testing, or assistive technology acceptance testing.

## UI Structure

| Scenario | UI & Behaviour |
| --- | --- |
| Regular account password change | `My account → Account security → Change password`; native `<dialog>` ~540px wide with three vertically stacked password inputs |
| Mandatory password change on first login | Dedicated `Change password` page (~560px reading width) displaying the user's account ID and programme; business endpoints remain restricted by the backend until completed |
| Invalid input | Inline explanation beside the field, `aria-invalid` set on the input, and `aria-describedby` linked to the message; focus moves to the invalid field |
| Cancelling the modal | Clears password fields on close and restores focus to the trigger button; temporarily blocks duplicate submissions and closing while a request is in flight |
| Successful change | Clears inputs, signs out the old session, and prompts the user to sign in again |

Regular password changes do not use a separate route so that a three-field task does not interrupt browsing the profile page. Mandatory password changes cannot be bypassed by closing a modal, so a dedicated page is used instead.

## Issues Found & Fixed

| Item | Original Issue | Fix |
| --- | --- | --- |
| University ID `pattern` | Unescaped hyphen inside a character class under HTML's `v` regex flag could cause browsers to ignore client-side validation | Fixed escaping and added tests for valid/invalid inputs and length boundaries; backend validation remained active throughout |
| Password-change layout | Wide horizontal form with awkward field ordering and whitespace | Replaced with an Account security card, compact modal / dedicated page, and single-column fields |
| Modal semantics | Title was provided only via `aria-label`, and initial focus could land on the close button | Linked visible heading via `aria-labelledby` with an optional short description; prioritised focusing the first visible input while skipping hidden username fields |
| Error feedback | Errors were displayed only at the bottom of the form | Linked errors to specific fields, set explicit invalid states, restored button states, and focused the offending field |
| Show password | Sign-in page toggle lacked state and control associations | Added descriptive accessible name, `aria-pressed`, and `aria-controls`; preserved autofill and paste |
| Calendar button names | Visible text read `Reserved` / `In use` / `Your booking`, while accessible names contained only status codes | Included visible text alongside date, time, and status in accessible names; included `Book` for available slots |
| Dynamic focus | Re-rendering on page changes, resource selection, or week navigation caused focus loss | Moved focus to the page heading on navigation, and restored focus to resource and week buttons after re-rendering |
| Search & filters | Some controls relied solely on placeholders or ARIA labels | Added persistent visible labels to resource and admin filters; added live status announcements for resource result counts |
| Warning contrast | `#906c35` on `#fff6e4` yielded ~4.46:1, slightly below the 4.5:1 requirement for normal text | Darkened foreground to `#805c2c`; also darkened hint card text, date headers, and close buttons |
| Narrow-screen navigation | Fixed minimum width on week navigation could clip buttons | Allowed navigation controls to wrap and date headers to shrink while keeping the calendar grid horizontally scrollable in its own container |
| Touch feedback | Vendor-prefixed property suppressed native tap highlights | Removed the override to preserve native browser feedback |

Decorative icons that sit alongside visible text and carry `aria-hidden="true"` are not false-flagged as informative graphics, and disabled controls are not evaluated against active-text contrast requirements. Narrow-screen adjustments were made during code review and have not yet been visually verified in a real browser.

## Executed Checks in This Round

| Check | Result & Scope |
| --- | --- |
| JavaScript syntax check | `app.js`, `bookings.js`, and `admin.js` passed |
| Five frontend unit test files | 44 passed; covers real page functions and simulated DOM environments for events, labels, fields, sessions, modals, and focus logic |
| Django `test_frontend` + `test_account_revision` | 21 passed; covers hosting, endpoints, CSRF, password changes, and session rules |
| Manual source code review | Reviewed `index.html`, `core.js`, `app.js`, `bookings.js`, `admin.js`, and `styles.css` for semantic elements, forms, tables, ARIA attributes, dynamic interactions, and styling |
| Real Edge browser audit | Failed during launch: `Crashpad TransactNamedPipe` pipe ended (`0x6D`); runtime DOM, screenshot, `Tab`/`Escape`, and mobile layout checks were not executed |
| Nu HTML/CSS validation | DNS resolution failed when downloading the official `vnu.jar`; not executed, and no project data was sent to external services |
| Screen readers, cross-browser, zoom / mobile layouts | Not yet tested |

Existing implementations—including the HTML5 doctype, `lang="en"`, UTF-8 encoding, zoomable viewport, skip-to-content link, table `caption`/`scope`, text escaping, and reduced-motion media queries—remain intact, without treating them as proof of full compliance.

## Reproducing Checks Locally

Run the automated tests from the project root:

```powershell
node --test tests/frontend_core.test.mjs tests/frontend_semantics.test.mjs tests/frontend_calendar.test.mjs tests/frontend_accounts.test.mjs tests/frontend_dialog.test.mjs
.\.venv\Scripts\python.exe manage.py test tests.test_frontend tests.test_account_revision
```

An additional script, `tests/frontend_browser_audit.mjs`, is provided for environments with Node, Playwright, and a supported browser; it is not required for running the application. The script uses mock accounts and intercepted test APIs without touching the live database or external network. When run successfully, it audits pages, modals, keyboard interactions, and narrow viewports, and exports HTML snapshots for Nu Checker validation; in this round, only its syntax check was executed.

```powershell
node tests/frontend_browser_audit.mjs
```

If Playwright is installed in a custom location, set `PLAYWRIGHT_MODULE` to its package directory; `CAMPUS_BROWSER_EXECUTABLE` can specify a browser binary, and `CAMPUS_AUDIT_OUTPUT` can specify the audit output directory. Acceptance testing should cover sign-in, all student and admin pages, modals, and error states—using the keyboard to open, `Tab`/`Shift+Tab` through, cancel, and return from controls—supplemented by screen reader testing and checks at 320 CSS px width and browser zoom.

## Official References

- HTML `pattern` attribute: https://html.spec.whatwg.org/multipage/input.html#the-pattern-attribute
- Native `<dialog>` element: https://www.w3.org/WAI/WCAG22/Techniques/html/H102
- ARIA Modal Dialog Pattern: https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/
- Labels or Instructions: https://www.w3.org/WAI/WCAG22/Understanding/labels-or-instructions.html
- Label in Name: https://www.w3.org/WAI/WCAG22/Understanding/label-in-name.html
- Contrast (Minimum): https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html
- Nu Checker scope: https://validator.nu/about.html

These resources informed the implementation and review. Nu Checker itself is not a compliance certification tool, and zero reported errors do not represent full WCAG acceptance.