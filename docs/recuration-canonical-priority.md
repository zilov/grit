# Canonical file resolution through the curation pipeline

Which file `grit` treats as "the current assembly" for a haplotype at each point
in post-curation, and which command to run next. Read top to bottom as a
curator's decision path; the flowchart at the end is the same logic as a
diagram. For the short version, see
[`examples.md` §6](examples.md#6-which-file-is-canonical).

Everything here is **per haplotype**. hap1 and hap2 (or primary/alternate) each
have their own canonical files and their own answers to every question below;
recurating hap1 has no effect on hap2.

## The model: one flat pool, freshest wins

There are no tiers and no step that outranks another. `grit` looks at a pool of
steps, keeps the ones whose latest *finished* run still has an output on disk
for this haplotype, and returns the one with the **newest file mtime**. A run
whose job is still in flight does not count yet — its file may be half
written — so launching `hic-remapping` straight after submitting
`rename-and-orient` remaps the previous canonical FASTA, not a partial one. A tie goes to whichever step is
listed first — that is a tie-break, not a priority.

The pool differs per file type, because not every step produces every file:

| File | Steps in the pool |
|---|---|
| assembly FASTA | `pretext_to_asm`, `microchromosome_combine`, `blast_contaminants`, `rename_and_orient[_hap2]`, `pretext_to_asm_recurate[_hap2]` |
| chromosome list | the same, minus `blast_contaminants` |
| haplotigs | `pretext_to_asm`, `pretext_to_asm_recurate[_hap2]` |
| Pretext map | `hic_remapping` (hap1) or `hic_remapping_hap2` (hap2) |

`blast_contaminants` is absent from the chromosome-list pool because contaminant
filtering was assumed not to touch the chromosome list, and the rename/contam
steps are absent from the haplotigs pool because they do not produce haplotigs.
The empty `{tol_id}.{hap}.*.all_haplotigs.curated.fa` placeholders that
`haplotig-files` creates never hide real haplotigs: an empty file yields to a
non-empty combined haplotigs file (`{tol_id}.1.haplotigs.fa`) in the same run
dir, which — as the combined file for both haplotypes — is hap1's.

The map pool holds a single step per haplotype, since only hic-remapping
produces a remapped map — but the same rules apply, and the point of resolving
it this way is that a ticket accumulates one hic-remapping run per round. Only
the `*normal.pretext` map counts: the `hr.pretext` alongside it is the curation
input and stays on the farm. The staged draft map that `setup` copies from NFS
is not canonical — a ticket has a canonical map only once hic-remapping has
run. A single-hap assembly has no hap2 map at all.

The practical consequence: **whichever pool step you ran most recently for a
haplotype owns that file.** There is no special case for recurate — running
`blast-contaminants` or `rename-and-orient` again after a recurate round makes
*that* rerun canonical. This is what lets a curator chain steps forward after
recurating without running `grit untrack` first.

Because the pools differ, one round can legitimately own the haplotigs while a
later round owns the FASTA. That is not a conflict, and `grit status` shows it
as such.

If nothing in a pool has a live tracked output — a fresh clone, a workdir
populated outside `grit` — resolution falls back to globbing the workdir:
`rename_and_orient*` run dirs first, then the `pretext_to_asm` output. The
fallback still skips run dirs that `grit` knows are untracked or still in
flight, so an `--untracked` run never becomes canonical by being the newest
directory on disk, and untracking the only run of a step leaves that file
type with no canonical file rather than changing nothing.

### What `--hap2` means

Without `--hap2` a command runs hap1 only; with it, hap1 **and** hap2. The
recurate commands are the exception, because each haplotype is recurated from
its own hand-curated AGP:

| Command | `--hap2` means |
|---|---|
| `post-curation` | hap1 and hap2 remapped |
| `rename-and-orient` | hap1 and hap2, hap2 reusing hap1's mapping table |
| `hic-remapping` | hap1 and hap2 |
| `pretext-to-asm-recurate` | hap2 **instead of** hap1 |
| `post-curation-recurate` | hap2 **instead of** hap1 |

`hic-remapping` (and so `post-curation`) skips a haplotype whose run is still in
flight, or whose canonical map is newer than its canonical FASTA — the map was
built from the current assembly, so remapping it again would change nothing.
After recurating only hap2, `hic-remapping --hap2` therefore remaps just hap2.

A `primary`/`alternate` ticket has no second haplotype: `hic-remapping --hap2`,
`rename-and-orient --hap2` and the recurate commands' `--hap2` refuse to run, and every resolver answers "not
found" for `alternate` rather than handing back the primary's files.

## User path

1. **Is curation in PretextView finished?**
   - No → keep curating. *(end)*
   - Yes → copy the AGP to the farm (`{workdir}/{tol_id}*.agp*`) → step 2.

2. **Do you need microchromosome-second-shot, blast-contaminants, or
   rename-and-orient?** These replace the default canonical FASTA (the plain
   `pretext-to-asm` output) with their own.
   - No → skip straight to step 7.
   - Yes → continue through steps 3-6, then step 7.

3. **Get a curated FASTA:** `grit pretext-to-asm -t {ticket}`.
   Canonical FASTA is now its output (`{tol_id}.{hap}.*.curated.fa`), which the
   steps below take as their input → step 4.

4. **Birds / microchromosomes: is second-shot needed?** It reads the
   `pretext-to-asm` output from step 3.
   - No → canonical unchanged → step 5.
   - Yes:
     1. `grit microchromosome-second-shot -t {ticket}`
     2. Curate the merged microchromosome map in PretextView → new AGP.
     3. Copy that AGP into the workdir.
     4. `grit microchromosome-combine -t {ticket}` — its output is now the
        freshest pool member, like any other step here.
     → step 5.

5. **Does it need a contaminant check?**
   - Yes → `grit blast-contaminants -t {ticket}`. Reads the current canonical
     FASTA; its decontaminated output becomes canonical → step 6.
   - No → canonical unchanged → step 6.

   > **Order matters here.** `blast-contaminants` finds scaffolds by matching
   > `SCAFFOLD_N`-style headers. If the current canonical FASTA came from
   > `rename-and-orient`, those headers have already been renamed, so nothing
   > matches. The step does not fail — it warns and produces a copy with
   > nothing removed. Run contaminant checking *before* renaming.

6. **Does it need renaming/orienting?**
   - Yes → `grit rename-and-orient -t {ticket} [--hap2]`. Reads the current
     canonical FASTA; its output becomes canonical → step 7.
   - No → canonical unchanged → step 7.

7. **Remap the Hi-C reads.**
   - If step 2 was "No" → `grit post-curation -t {ticket} [--hap2]`, which
     chains `pretext-to-asm`, `haplotig-files` and `hic-remapping`.
   - If step 2 was "Yes" → `grit hic-remapping -t {ticket} [--hap2]`, since
     `pretext-to-asm` already ran in step 3.
   - Either way the map is built from whichever pool member is currently
     freshest → step 8.

8. **Does the remapped map need re-curating?**
   - No → canonical is final for this round → step 9.
   - Yes:
     1. Curate `{hap}_remapped.pretext` (the `hic-remapping` output) in
        PretextView → new AGP.
     2. Drop it at `{workdir}/recurate/{tol_id}.{hap}.recurate.agp`.
     3. `grit pretext-to-asm-recurate -t {ticket} [--hap2]`, or
        `grit post-curation-recurate -t {ticket} [--hap2]` to chain
        `hic-remapping` straight after it.
     4. The step resolves the current canonical FASTA itself as its input, and
        its output becomes canonical — again with no special protection: a
        later `blast-contaminants`/`rename-and-orient`/`microchromosome-combine`
        rerun takes over.
     5. Back to `hic-remapping`, and repeat this step for another round.

   > If you want a *different* pool member to be canonical instead of whatever
   > is currently freshest, demote the freshest one with
   > `grit untrack -t {ticket} --run <run_id>`, taking the run's ID from the
   > step-history table of `grit status -t {ticket}` — any pool step's run works.
   > `grit retrack -t {ticket} --run <run_id>` puts it back, and
   > `--untracked` on the original run keeps it out of the pool from the start.
   > See [`examples.md` §7](examples.md#7-undoing-a-step-with-untrack-and-retrack).

9. `grit finalize-qc -t {ticket}`.

## Seeing what is canonical right now

`grit status -t {ticket}` answers this in two places:

- the **Canonical files** table — the resolved path per haplotype for assembly
  FASTA, haplotigs, chromosome list and Pretext map, with a found/not-found
  marker;
- the **Canonical** column of the step-history table — which of that step's
  outputs are currently canonical: `fa`, `hap` (haplotigs), `chr` (chromosome
  list), `map` (Pretext map), suffixed with a 1-based haplotype index when the
  ticket has more than one haplotype.

The canonical map is also what the `scp` download tip offers and what
`finalize-qc` ships to the curated-maps NFS dir, so an older round's map cannot
reach the release just because its run dir happens to sort last.

So `pretext_to_asm_recurate` reading `hap(1),chr(1)` while `rename_and_orient`
reads `fa(1)` means a rename-and-orient run owns the FASTA and an even newer
recurate round owns the other two — each canonical for different files. Both
tables come from the same resolution call, so they cannot disagree.

## Details that matter when changing this

For anyone editing `find_canonical_fa` / `find_canonical_chr_list` /
`find_canonical_haplotigs` / `find_canonical_map` in `grit/utils/helpers.py`:

- A step's candidate is normally its recorded output path. When the step's
  latest successful run recorded no such output key, its run dir is re-globbed
  with that step's own `_OUTPUT_SPECS` rather than dropping the step from the
  comparison — otherwise a run with incompletely recorded outputs hands
  canonical back to an older step, moving it *backwards* in time with nothing
  in `grit status` to show for it. For the same reason an *earlier* run of the
  same step never stands in for the latest one: a step offers only what its
  latest successful run recorded or left in its run dir.
- Haplotype prefixes are matched on dot-delimited tokens, so `primary` as a
  prefix does not collide with the `.primary.curated.fa` suffix that every
  curated FASTA carries.
- `pretext_to_asm_recurate` and `pretext_to_asm_recurate_hap2` are separate
  step names, as are `rename_and_orient` and `rename_and_orient_hap2`, and
  `hic_remapping` and `hic_remapping_hap2`. `[_hap2]` in the pool table means
  the `_hap2` step is in hap2's pool and the unsuffixed one in hap1's — never
  both — so one haplotype's run can never compete for the other's slot.
- `find_canonical_map` resolves a haplotype only from that haplotype's own
  step and output key, with no alias or no-prefix fallback. Keep it that way:
  the fallbacks that make sense for FASTA naming are what let hap1's file be
  returned as hap2's, which for a map means publishing the wrong haplotype's
  Hi-C map to NFS.

## Flowchart

The same decision path as a diagram. Note the loop back from step 8: after a
recurate round you can run the contaminant or renaming steps again, and *they*
become canonical — recurate holds no special position.

```mermaid
flowchart TD
    A{"Curation in PretextView finished?"} -->|No| A1["Keep curating"]
    A -->|Yes| B["Copy the AGP into the workdir"]
    B --> C{"Need microchromosome-second-shot,<br/>blast-contaminants or rename-and-orient?"}

    C -->|No| P0["grit post-curation<br/>(pretext-to-asm + haplotig-files + hic-remapping)<br/>--hap2 = ALSO hap2"]
    C -->|Yes| D["grit pretext-to-asm"]

    D --> E{"Birds: microchromosome<br/>second shot needed?"}
    E -->|Yes| E1["grit microchromosome-second-shot<br/>curate the merged map, copy the AGP"]
    E -->|No| G
    E1 --> E2["grit microchromosome-combine"]
    E2 --> G

    G{"Contaminant check?"}
    G -->|Yes| G1["grit blast-contaminants<br/>run this BEFORE renaming"]
    G -->|No| H
    G1 --> H

    H{"Rename / orient?"}
    H -->|Yes| H1["grit rename-and-orient<br/>--hap2 = hap2 after hap1"]
    H -->|No| R
    H1 --> R

    R["grit hic-remapping<br/>--hap2 = INSTEAD of hap1"]
    P0 --> I
    R --> I

    I{"Re-curate the remapped map?"}
    I -->|No| Z["grit finalize-qc"]
    I -->|Yes| K["Curate hap_remapped.pretext,<br/>drop the AGP in workdir/recurate/"]
    K --> L["grit pretext-to-asm-recurate<br/>--hap2 = INSTEAD of hap1<br/>(or post-curation-recurate, which also remaps)"]

    L --> J{"Anything else to redo?"}
    J -->|"Contaminants or renaming again"| G
    J -->|"Another recurate round"| R
    J -->|No| Z

    classDef canonical fill:#e8f0fe,stroke:#5b7fc7,color:#12233f
    class D,E2,G1,H1,L,R canonical
```

Highlighted nodes are the steps that produce a new canonical candidate; every
other node reads the canonical files without replacing them. Whichever
highlighted step ran most recently for a haplotype owns that haplotype's files
— bearing in mind that each step only competes for the file types it produces,
so `hic-remapping` owns the map alone and never the FASTA.
