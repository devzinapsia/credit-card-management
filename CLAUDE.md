# Zinapsia — credit-card-management (Odoo 19)

Project memory for the `credit-card-management` repository, which holds the
module `credit_card_management` (corporate credit card statements read with
AI, voucher matching, payments, employee authorization and closing) and any
bridge modules that grow around it.

This repo is a **module development repo**: every module folder has its own
`__manifest__.py`. The functional source of truth is
`docs/FRD_Gestion_Tarjetas_Credito_Odoo19_v1.md` (read it fully before any
work, and re-read the relevant section before each phase).

## Company info (used in every manifest / LICENSE / README)

- Legal name: Zinapsia SRL (only in the LICENSE copyright line).
- Manifest `author` / README "Credits > Authors": just "Zinapsia" (no "SRL");
  it must match exactly across all modules or the Apps list splits authors.
- Website: https://www.zinapsia.com
- Dev contact: dev@zinapsia.com
- GitHub org: https://github.com/devzinapsia
- This repo: https://github.com/devzinapsia/credit-card-management

## Local paths (per machine, never hardcoded here)

Read `~/.claude/local-paths.env` at the start of every session. Keys:
`ODOO_19_SRC`, `ODOO_18_SRC`, `ODOO_19_ENTERPRISE_SRC`,
`ZINAPSIA_MODULES_ROOT`, `ZINAPSIA_CLIENTS_ROOT`, `ZINAPSIA_DB_BACKUPS_ROOT`.
If a key you need is missing, ask the user before continuing; never guess a
path. Works the same on macOS and on Windows (Git Bash); on plain PowerShell
flag it, since the commands in this file are bash/POSIX.

- Odoo 19 source: used for tests and to confirm real view/menu/xml ids and
  real model/field names before writing any xpath or override.
- Enterprise source: only needed to inspect Enterprise-only apps (for example
  Expenses/Documents behaviour if the client has them). Confirm the client's
  edition before depending on anything Enterprise.
- Confirm the current git branch is `19.0` (`git branch`) before starting.
- Before creating a fresh test database for the install/uninstall cycle,
  check `ZINAPSIA_DB_BACKUPS_ROOT` for a dump of the right Odoo version.

## Things to always ask — don't assume, don't skip

1. **Brand-new module**: `auto_install = True` or opt-in (`False`, default)?
2. **New standalone model with its own ABM**: does it need chatter
   (`mail.thread` / `mail.activity.mixin`)? Which fields are search filters
   and which default group-by options?
3. **New field on an existing model** (`account.move`, `account.payment`,
   `hr.employee`, `res.partner`...): searchable? group-by? optional list
   column (`optional="hide"`)?

Project defaults already agreed (do not re-ask; the user may change them):
`credit_card_management` is `auto_install = False`; chatter ON for
`credit.card.statement` and `credit.card.transaction` (audit trail is a
functional requirement); filters and group-bys for the grid are the ones
listed in FRD section 4.4.

## Project rules (credit card management)

### Never decide an open business question
FRD section 10 lists 18 pending definitions (card identification, whether to
create vouchers, automatic payments, unauthorized-consumption document,
installments, USD handling, bank invoice, claims, direct debits...). Rules:
- If the work in front of you depends on one of them, **stop and ask**; do
  not pick an accounting treatment from memory.
- When a decision is needed to move on, implement it as a **configurable
  setting or a clearly isolated hook method** with a documented default, and
  list it in `docs/DECISIONS.md` with its status (open / decided + date).
- Anything marked `[Supuesto funcional a validar]` in the FRD is NOT approved.
- Never create accounting entries, invoices or payments automatically unless
  the phase explicitly covers it, the setting that enables it exists, and the
  action is traceable to the statement/transaction that originated it.

### Safety and data protection
- Never store the full card number: only alias and/or last digits. If the AI
  returns more digits than the last 4, truncate before saving, and never log
  them.
- The AI provider credential is a protected setting (system administrators
  only), never shown in full, never written to logs, chatter, errors, test
  output or the AI log model. Mask it in every message.
- The PDF leaves the database to a third-party API. Say so in the README and
  make the provider selectable; never hardcode one provider into business
  logic (provider abstraction layer: one base class, one adapter each for
  Claude, Gemini, OpenAI; adapters return a validated structured payload).
- Validate AI output against a schema before persisting; totals are checked
  against the statement; low confidence or ambiguity is flagged for human
  review. Never trust the AI to have identified a card or voucher correctly.
- All AI HTTP calls in tests are mocked. Never call a real API in tests.
- Keep the original PDF and the raw structured response for audit.

### Idempotency and immutability
- Reprocessing a statement never duplicates transactions, vouchers, invoices
  or payments, and never overwrites manual decisions (authorization, manual
  matches, exceptions) unless the user explicitly asks to re-review them.
  Use a stable key per transaction (statement + card + date + amount +
  merchant + sequence) and upsert.
- Never modify or delete a posted payment to fix a wrong journal: report it.
- A statement in state DONE is read-only; corrections follow a controlled
  flow (reversal/adjustment), once defined.

### States
Business states of `credit.card.statement`: `draft`, `in_process`, `done`
(English labels "Draft", "In process", "Done"; Spanish BORRADOR / EN PROCESO /
TERMINADO). The AI reading status is a separate technical field, not a
fourth business state.

### Dependencies and bridges
Hard dependencies: `base`, `mail`, `account`, `hr`. `hr_expense`,
`documents` or any Enterprise-only app is **not** a hard dependency: when it
is needed, build a bridge module `credit_card_management_<other>`
(`auto_install = True`, `depends = [credit_card_management, <other>]`).

### Delivery by phases, with stop points
Work one phase at a time. Keep `docs/ROADMAP.md` (phases, scope, status) and
`docs/PROGRESS.md` (what is done, decisions, open points, how to resume) up to
date, so a new session can continue from the files alone. Stop at the end of
each phase for the user's OK; no commit or push without confirmation.

Proposed phases (the user confirms before starting):
1. Configuration (AI providers, banks, card accounts/journals/employee) +
   "New card statement" wizard + AI reading + transactions grid grouped by
   card (no accounting entries).
2. Voucher matching, reprocessing (idempotent), voucher-request emails,
   payment/journal control.
3. Authorization per transaction, employee receivable, unauthorized flow.
4. Installments, foreign currency, bank charges/taxes, statement closing.
5. Special cases: claims, unknown consumption, direct debits, credit notes.

## Module development rules

### Module folder naming
English, snake_case, descriptive. Technical name only (folder, package,
xmlids); the manifest `name` is Spanish.

### Standard module contents (every module)

    <module_name>/
    ├── __init__.py
    ├── __manifest__.py
    ├── LICENSE                    (full AGPL-3 text, same as repo root)
    ├── README.rst                 (what it does, how to configure, how to use)
    ├── models/
    ├── views/
    ├── security/
    ├── data/                      (config/seed data, noupdate="1")
    ├── i18n/                      (.pot, es.po, es_AR.po, no empty msgstr)
    ├── static/description/index.html
    ├── readme/                    (DESCRIPTION.rst, CONFIGURE.rst, USAGE.rst)
    └── tests/

`README.rst` is built from the `readme/*.rst` fragments (OCA convention), plus
a "Bug Tracker" section linking to this repo's GitHub URL and "Credits >
Authors" listing "Zinapsia". `static/description/index.html` alone is not
enough.

### Manifest (mandatory)
- `license`: `"AGPL-3"`, `author`: `"Zinapsia"`,
  `website`: `"https://www.zinapsia.com"`.
- `name` and `summary` are written directly in **Spanish** (no po entry),
  e.g. `"name": "Gestión de tarjetas de crédito"`. Mirror the Spanish name in
  the README title and in `index.html` (`<title>`, `<h2 class="oe_slogan">`).
- `version` follows the Odoo 19 convention `19.0.x.y.z`; bump it when a change
  needs a module update.

### Coding language rules (strict)
1. All Python/XML/JS code and ALL comments/docstrings: English.
2. UI-facing strings (`string=`, menu/action `name=`, help): English source,
   fully translated in `es.po` and `es_AR.po`. Exception: manifest
   `name`/`summary`.
3. Business seed values may stay in Spanish when they are proper nouns or
   client-facing terms; confirm case by case.
4. Label capitalization: sentence case only ("Agreed payment method").
   Applies to English source and Spanish translations.

### Odoo 19 conventions
- Modern view syntax: `<list>` (not `<tree>`), `invisible="..."` and
  `readonly="..."` as direct attributes, never `attrs={}`.
- SQL constraints with `models.Constraint(...)` (Odoo 19 style), not
  `_sql_constraints`; confirm the exact signature in the Odoo 19 source.
- Never assume a view id, menu id or xpath from memory: confirm against the
  Odoo 19 source or an existing sibling module; otherwise leave a `TODO` and
  flag it.
- `account.move` has one shared form for all `move_type`: scope fields with
  `invisible="move_type not in (...)"`, don't duplicate views.
- Optional list columns: `optional="hide"`. Group By in search views is
  available, not auto-activated, unless asked.
- Use `Command.set` (replace), not `Command.link`, when syncing relational
  fields from another source.
- Prefer reusing core fields with obvious names (e.g. `invoice_ids` on
  payments) over new custom technical fields, so the domain/filter builder
  works as users expect.

### Security patterns
- `ir.model.access.csv`: read for `account.group_account_invoice`, full CRUD
  for `account.group_account_manager`; adapt to the module's domain. Define
  this module's own groups (FRD section 3: administrator, treasury,
  accounting, approver, cardholder, auditor) with sensible implied groups and
  a security category.
- Multi-company models: `ir.rule` with
  `['|', ('company_id', '=', False), ('company_id', 'in', company_ids)]`.
- A cardholder only sees their own transactions (record rule on the employee's
  user); approvers only the ones they are allowed to authorize.
- Record every status change and authorization decision with user and
  timestamp (chatter tracking plus explicit fields where tracking is not
  enough).

### Emails (voucher requests)
Outgoing mail is static HTML in third-party clients. Do not use Font Awesome
glyphs or inline `data:image/svg+xml` images. For "open this record" links,
make the record's own text the hyperlink:

    from markupsafe import Markup
    link = Markup('<a href="%s" title="%s">%s</a>') % (url, "view document", label)

Use `↗` as plain text only when there is nothing natural to hyperlink.

### Testing & validation before showing a diff
1. `python3 -m py_compile` on all `.py` files (on Windows Git Bash, check
   whether `python` or `python3` is the right interpreter first).
2. Well-formed XML check on all `.xml` files.
3. `TransactionCase` tests for the core scenarios. Use the FRD UAT table
   (section 8) as the checklist and name tests after the UAT ids where they
   map (e.g. `test_uat_15_reprocess_twice_no_duplicates`). AI calls mocked.
4. **Always run the install/uninstall cycle** against the local Odoo 19 and a
   local test database: install, verify active (`-i <module> --stop-after-init`
   exits cleanly and/or `ir.module.module` state is `installed`), uninstall,
   install again. Report all four steps explicitly. If there is no test
   database, ask what is needed to create one; do not skip silently.
5. Check that new fields/views/filters follow the "always ask" answers above.
6. **Security review on every change**: follow the checklist in
   `docs/SECURITY.md` (public methods callable through RPC, `sudo()`, new
   models' access and company rules, untrusted text from the PDF/AI/user,
   AI isolation, secrets). Add every new public method to
   `tests/test_security_attacks.py`; `TestSecurityAttacks` and
   `TestSecurity` must pass. Report any finding before committing.

## Git guidelines (Odoo conventions, adapted to Zinapsia)

Based on Odoo's git guidelines:
https://www.odoo.com/documentation/19.0/contributing/development/git_guidelines.html

### Setup
`user.name` and `user.email` must be defined in the local git config.

### Commit message structure

    [TAG] module: describe your change in a short sentence (ideally < 50 chars)

    Long description: the WHY of the change, technical choices if any,
    wrapped at about 72 columns.

    References (if any)

A commit has four parts: tag, module, short description and full description.

### Tags
- `[ADD]` adding a new module (use it only for the module's first commit).
- `[IMP]` improvements: incremental changes not covered by another tag
  (new features on an existing module go here).
- `[FIX]` bug fixes.
- `[REF]` refactoring: a feature heavily rewritten.
- `[REM]` removing resources: dead code, views, modules.
- `[MOV]` moving files: use `git mv` and do not change the content in the
  same commit, so history is kept; also moving code between files.
- `[REV]` reverting a commit that caused issues or is not wanted.
- `[PERF]` performance patches.
- `[CLN]` code cleanup.
- `[LINT]` linting passes.
- `[I18N]` changes in translation files only. Translations that accompany a
  feature or fix go in that same commit (they are mandatory here), so use
  `[I18N]` just for pure translation updates.
- `[REL]` release commits, `[MERGE]` merge commits, `[CLA]` contributor
  license: not used day to day here.

### Module name
Use the **technical** name (`credit_card_management`), since functional names
change. One module per commit: a change in the base module and one in its
bridge module go in separate commits, so each can be reverted alone. If a
commit really spans modules, list them or write `various`.

### Short description (header)
- Self-explanatory and with the reason for the change; never single words like
  "bugfix" or "improvements".
- Written so it makes a valid sentence when applied ("this commit will ...").
  Good: `[IMP] credit_card_management: flag card matches below tolerance`.
  Imperative mood, lowercase after the colon, no trailing period.
- Ideally under 50 characters; never over 72 for the whole line.

### Full description (body)
- Explain **why** first; what changed can be read in the diff. Explain the
  what only when there were technical choices, and then say why that option.
- Reference FRD sections or UAT ids when relevant (e.g. `FRD 5.5, UAT-15`).
- End with references, one per line, when they exist: `task-123`,
  `Fixes #123`, `Closes #123`, `opw-123`. Use only the ones the user gives
  you; do not invent numbers.

### Granularity and flow
- One logical change per commit; commits are atomic and leave the module
  installable and its tests green. Don't mix cleanup or reformatting with
  functional changes (`[CLN]` / `[LINT]` go separately).
- Don't touch unrelated files or reformat existing code: keep diffs minimal.
- The first commit of the module is
  `[ADD] credit_card_management: <short summary>`; later phases use `[IMP]`
  and `[FIX]`.
- Work on branch `19.0` unless told otherwise. If a feature branch is used,
  prefix it with the base branch: `19.0-<short-topic>`.
- Always show `git status` and the full `git diff` before committing.
- **Never commit or push without explicit user confirmation, every time.**
  Ask before each push to `origin/19.0`.

## Hard-won Odoo 19 debugging lessons

- `.po` `#:` occurrence comments matter: the loader uses them to decide which
  record gets the `msgstr`. A new `ir.actions.server` reusing an existing
  label is not auto-translated; add its own
  `#: model:ir.actions.server,name:<module>.<xml_id>` line under the msgid in
  every `.po`/`.pot`.
- A `related=` field without its own `string=`/`help=` still gets its own
  `ir.model.fields` row: add `#:` references for both fields (e.g. company
  and `res.config.settings`). `domain=` is not inherited by related fields on
  `res.config.settings`; repeat it explicitly.
- `assertRaises` rolls back everything done before the exception. To inspect
  state after an expected exception, use manual `try/except` + `self.fail`.
- When overriding a method that other installed modules also override (e.g.
  `account.payment.action_post()`), verify the real MRO owner with
  `inspect.getsourcefile(type(record).method_name)` in `odoo-bin shell`
  before debugging logic that may never run.
- Third-party modules sometimes add their own unnamed `<notebook>` (e.g.
  `l10n_latam_check` on `account.payment`); check the resolved view with
  `get_view(...)` before assuming a tab landed correctly; use
  `position="move"` plus a high view `priority` if needed.
- Checkbox inside a `<setting>` with its own non-bold label: plain
  `<field name="x"/>` followed by `<label for="x" class="fw-normal me-1"/>`,
  no wrapper div. Copy point_of_sale's "Show product images" verbatim; don't
  use inline `style` (it is dropped) or `o_setting_left_pane`/`right_pane`.
- To verify against a client's real third-party modules, point a temporary
  `--addons-path` at the client's deployment submodules
  (`$ZINAPSIA_CLIENTS_ROOT/<client>/ingadhoc/*`, `.../OCA/*`) and install in a
  scratch database. Reading/installing those for diagnosis is fine; never
  modify `ingadhoc/*` or `OCA/*`.
