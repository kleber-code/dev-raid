# Approving PC work (task df0be9)

- Plain `allow|approve|ok|deny|untrust @x` (a whole line, from Kleber, any channel) answers what waits; it never starts a
  super session. `@x` with only an @root/@home request pending is NOT approved by it: the reply says what to type.
- PC requests are on `super_pending()` as `kind: "pc"`; web, phone and Luna decide them with `crew.decide`.
- Trust ladder (`CREWDIR/trust.json`): 1, 2, 4, 8 h per tap; deny (PC or super), `untrust @x` or 24 h start over.
  Only `request_privilege`; @root/@home never. An auto-allowed request not picked up inside its window expires.
- Judgement calls to check: unanswered PC requests now expire after 24 h; several pending requests of one project,
  approved one after another, each climb a step.
- The node passes its `--hub` value to the worker prompt (on Kleber's PC: `vps-suna-dev`).
- Phone launcher: show "Allow (trusts it for N h)" from `trust_hours` (docs/phone-api.md). Luna cannot end a trust window.
