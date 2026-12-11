# TODO 69: Find a colleague's ticket without `-U`

Status: done (branch `feat/cross-user`). Follows TODO 65.

## Problem

`grit status -t RC-9` on a colleague's ticket says "not found in registry", and
a step fails on `require_workdir`: without `-U alice` the workdir is derived from
*my* username, `working/dz11_curation/<tol_id>`, which does not exist. The
curator has to know whose ticket it is and type it, though the filesystem
already says so: the draft path (from Jira/YAML) gives `working/`, and her
workdir is `working/alice_curation/<tol_id>[.v]/`.

## Design

When a ticket is **not in my registry**, not `--dry-run`, and my derived workdir
does not exist, look for `working/*_curation/<workdir name>/` (same name, so a
re-release `.v` only matches the same release):

- **none** → as today (my workdir, `require_workdir` / "not found").
- **one** → that curator is the owner, as if `-U <owner>` had been given.
- **several** → `UsageError` listing them; pick with `-U`.

TODO 65 chose "no mode inferred from who owns what" so nothing writes to a
colleague's history by accident (a typo'd ticket, a forgotten `setup`). That
holds for writes, not reads, so:

- `status -t` — read-only, detects silently (one info line).
- steps, `untrack`, `retrack` — write; on a tty ask
  `RC-9 is alice's ticket. Write to their history? [y/N]`, N aborts; non-tty
  refuses with "add -U alice". `--print-only` writes nothing: warn and go on.
  Accepted → same as `-U`: umask 002, the warning line, `ctx.foreign`.
- `setup` never detects: setting up a ticket a colleague also has is a takeover
  or a re-curation, and gets my own workdir as today.
- `-U` stays: explicit, non-interactive, and the way out of the ambiguous case.

Detection lives in `CurationContext.from_ticket(detect_owner=callback)`, after
the YAML is known, rebuilding from the same YAML (no second Jira fetch); the
callback is the CLI's prompt, so the context stays free of I/O policy.

### Not covered

- `-t <ToL ID>` for a colleague's ticket: a ToL ID resolves only through my own
  registry, so it still reaches Jira as a ticket ID and fails. Fixing it needs
  a Jira search by ToL ID. Use the RC ticket ID.
- A ticket set up with `setup --workdir PATH` (training) has an underivable
  workdir, as in TODO 65.

## Tests

- one colleague workdir → status shows it without `-U`, writes nothing.
- two → `UsageError` naming both.
- step: `y` tracks into her workdir; `N` / non-tty refuses and writes nothing.
- my own registered ticket and `setup` never detect.
