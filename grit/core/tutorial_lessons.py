"""Lesson and scenario text for `grit tutorial` — data only, no engine logic."""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

_CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"
DEMO_YAML_HAPS = _CONFIG_DIR / "tutorial_demo.yaml"
DEMO_YAML_INSECT = _CONFIG_DIR / "tutorial_demo_insect.yaml"  # tutorial 5: sex-matcher


def _tol_id(ticket: str) -> str:
    """Return the ToL ID (YAML `specimen`) of the scenario whose sandbox ticket is *ticket*."""
    import yaml

    yaml_path = next(sc.yaml_path for sc in SCENARIOS if sc.ticket == ticket)
    return yaml.safe_load(yaml_path.read_text())["specimen"]


@dataclass(frozen=True)
class Lesson:
    """One step: what it is for, what the learner must type, what to check afterwards."""

    title: str
    why: str
    task: str
    command: str
    args: list[str] = field(default_factory=list)
    flag_hints: dict[str, str] = field(default_factory=dict)
    check: str = ""
    shows: str = ""
    manual_action: Callable[[str], None] | None = None
    needs_ticket: bool = True  # False for a command typed without -t (global `grit status`)
    run_of: str = ""  # step whose latest sandbox run ID the answer passes as -r


@dataclass(frozen=True)
class Scenario:
    """A named lesson chain with its own demo ticket."""

    key: str
    title: str
    blurb: str
    yaml_path: Path
    ticket: str
    lessons: list[Lesson]
    difficulty: str = ""
    is_overview: bool = False  # tutorial 0: no sandbox, runs the real CLI
    outro: str = ""  # extra tips for the "Scenario finished" panel


def _write_placeholder_agp(ticket: str, *, x_tagged: bool, name: str = "") -> None:
    """Write a ten-SUPER placeholder AGP, with SUPER_7 painted X (Z for a moth) when *x_tagged*."""
    from grit.core.registry import dry_run_root

    agp_path = dry_run_root() / ticket / (name or f"{_tol_id(ticket)}.pretext.agp_1")
    agp_path.parent.mkdir(parents=True, exist_ok=True)
    sex = "Z" if _tol_id(ticket).startswith("il") else "X"  # moths are ZW
    lines = []
    for n, scaffold in enumerate((4, 1, 7, 2, 9, 3, 12, 5, 6, 15), start=1):
        tag = f"\tPainted\t{sex}" if x_tagged and n == 7 else ""
        lines.append(f"SUPER_{n}\t1\t1000\t1\tW\tHAP1_SCAFFOLD_{scaffold}\t1\t1000\t+{tag}\n")
    agp_path.write_text("".join(lines))


def _copy_agp_into_workdir(ticket: str) -> None:
    """Write the placeholder AGP a curator would have scp'd in, X already named."""
    _write_placeholder_agp(ticket, x_tagged=True)


def _copy_untagged_agp_into_workdir(ticket: str) -> None:
    """Same AGP, before the sex chromosome has been named."""
    _write_placeholder_agp(ticket, x_tagged=False)


def _copy_recurate_agp_into_workdir(ticket: str, hap: str = "hap1") -> None:
    """Write *hap*'s recurate AGP into the workdir's recurate/ dir."""
    _write_placeholder_agp(
        ticket, x_tagged=True, name=f"recurate/{_tol_id(ticket)}.{hap}.recurate.agp"
    )


_STATUS_LESSON = Lesson(
    title="status — how to read what grit knows",
    why=(
        "Before running anything else, learn to read the one command you will run "
        "most often. `grit status -t <ticket>` shows, top to bottom:\n"
        "  • the ticket summary: species, assembly type, where the reads and the "
        "draft assembly are, and the workdir;\n"
        "  • Canonical files: the current assembly, haplotigs, chromosome list and "
        "remapped map for each haplotype;\n"
        "  • Step history: every step you ran, when, and whether it succeeded;\n"
        "  • curation results, once there are some: chromosome counts, sex "
        "chromosomes, breaks and joins, QV and completeness;\n"
        "  • tips: the next step to run and the scp commands for files you need locally.\n"
        "Right now only setup has run, so most of it is still empty."
    ),
    task="Ask grit what it knows about this ticket.",
    command="status",
)

_PRESS_ENTER_FOR_AGP = (
    "Press Enter and the tutorial puts a placeholder AGP into the sandbox workdir for you."
)

_AGP_MANUAL_LESSON = Lesson(
    title="Copy the curated AGP into the workdir",
    why=(
        "PretextView doesn't talk to grit directly. When you finish curating, you "
        "export the AGP yourself (Generate AGP in PretextView) and save it on your "
        "machine, then scp it onto the farm into this ticket's workdir so "
        "pretext-to-asm can find it:\n"
        "  scp ~/curations/work/<tol_id>/<tol_id>*.agp* "
        "<farm host>:<workdir>/\n"
        f"{_PRESS_ENTER_FOR_AGP}"
    ),
    task="",
    command="",
    manual_action=_copy_agp_into_workdir,
)

_AGP_MANUAL_LESSON_UNTAGGED = replace(
    _AGP_MANUAL_LESSON, manual_action=_copy_untagged_agp_into_workdir
)


def _read(title: str, why: str) -> Lesson:
    """Return a text-only lesson that just waits for Enter."""
    return Lesson(
        title=title,
        why=why,
        task="",
        command="",
        manual_action=lambda _ticket: None,
    )


_QC_PASSED_LESSON = _read(
    "Send the genome to QC",
    "After finalize-qc you send the genome to QC. Say no comments come back "
    "(if only it were like that every time!) — then you can safely run pp.",
)


_TUTORIAL_0 = Scenario(
    key="overview",
    title="0 — Overview",
    blurb="What grit is and how it thinks, before you type a single step.",
    yaml_path=DEMO_YAML_HAPS,
    ticket="T-0",
    is_overview=True,
    lessons=[
        _read(
            "Before curation",
            (
                "The Tree of Life Assembly team (ToLA) builds the assembly. Before it "
                "reaches a curator, a few pipelines have already run on it:\n\n"
                "  • ASCC — contamination screening\n"
                "    https://github.com/sanger-tol/ascc\n"
                "  • TreeVal — quality metrics (N50, L50, QV, completeness, BUSCO) and "
                "the gaps, repeats, coverage and telomere tracks you see in PretextView\n"
                "    https://github.com/sanger-tol/treeval\n"
                "  • BlobToolKit — a manual contamination check, for some assemblies\n"
                "    https://blobtoolkit.genomehubs.org\n"
                "  • curationpretext — builds the Hi-C map you curate in PretextView\n"
                "    https://github.com/sanger-tol/curationpretext\n\n"
                "PretextView itself:\n"
                "    https://github.com/sanger-tol/PretextView"
            ),
        ),
        _read(
            "Assembly types and where the data lives",
            (
                "Most assemblies are one of two types: hap1/hap2, when the assembler "
                "could phase the genome with Hi-C data, or primary/alt, when it "
                "couldn't. Most of the tickets we get carry both haplotypes in one map "
                "(combine_for_curation in Jira). A YAML file in the species directory "
                "records where the reads, the assembly files and the other metadata "
                "are, and the Jira ticket carries a copy of it.\n\n"
                "A polyploid can come out of curation with more haplotypes than the "
                "YAML names: pretext-to-asm writes one per HAPn tag you paint in "
                "PretextView (hap3, hap4, …), and finalize-qc copies them all into the "
                "curated directory at the end."
            ),
        ),
        _read(
            "What a curator does",
            (
                "You take an assembly, read its Hi-C map and fix what's wrong: false "
                "inversions, misplaced contigs and shrapnel to put in the right place, "
                "false duplicates to remove, sex chromosomes to name, and more. Then "
                "you build a new Hi-C map to check the result, and finally submit the "
                "genome to ENA. The map isn't the only evidence you use: extra analyses "
                "run on the farm, our HPC cluster.\n\n"
                "A standard curation goes like this:\n"
                "  1. pick up a ticket in Jira and curate the map in PretextView;\n"
                "  2. export the AGP and build the curated FASTA with pretext-to-asm\n"
                "     https://github.com/sanger-tol/agp-tpf-utils\n"
                "  3. run any optional steps the assembly needs to reach standard;\n"
                "  4. build a new Hi-C map with curationpretext;\n"
                "  5. compute QV and completeness;\n"
                "  6. copy the assembly into the curated dir and send it to QC;\n"
                "  7. fix whatever the QC feedback asks for, then submit to ENA.\n"
                "The [bold]GRIT Curation SOP[/bold] covers each step in detail (if you "
                "don't have the link, ask any curator or email dz11@sanger.ac.uk)."
            ),
        ),
        _read(
            "What grit is",
            (
                "grit is a CLI that takes the file handling and job submission out of "
                "those steps. Each core and optional step is one command, the same "
                "shape every time: `grit <step> -t <ticket>`."
            ),
        ),
        _read(
            "How grit works",
            (
                "grit takes everything it needs from the ticket's YAML: assembly files, "
                "reads, assembly type. So the ticket ID is all you ever pass it. A "
                "curation starts like this:\n\n"
                "  grit setup -t RC-2345           creates the ticket's workdir on the farm\n"
                "  grit pretext-to-asm -t RC-2345  builds the curated FASTA from your AGP\n"
                "  grit hic-remapping -t RC-2345   submits the Hi-C remapping job\n\n"
                "Most steps submit an LSF job and return straight away. grit records "
                "every run of every step (started, success or failed), and you can "
                "check where a ticket stands at any time with:\n\n"
                "  grit status -t RC-2345\n\n"
                "Every command also takes --help to list its options."
            ),
        ),
    ],
)


_TUTORIAL_1 = Scenario(
    key="basic",
    title="1 — Basic curation",
    blurb="The core chain end to end: setup through finalize-qc, on a two-haplotype assembly.",
    yaml_path=DEMO_YAML_HAPS,
    ticket="T-1",
    difficulty="easy",
    outro=(
        "Shortcuts for real tickets:\n"
        "  • `grit post-curation -t <ticket> --hap2` runs pretext-to-asm and "
        "hic-remapping in one go, for both haplotypes (drop --hap2 for hap1 only).\n"
        "  • finalize-qc runs qv and busco-curated (lineage from the ticket YAML, or "
        "--lineage when the YAML has none) itself if they haven't run yet, so you "
        "usually don't need to run them on their own."
    ),
    lessons=[
        _read(
            "The case",
            (
                "A routine ticket: a two-haplotype assembly (hap1 + hap2) is ready for "
                "curation. You set the ticket up, curate the map in PretextView, turn your "
                "AGP back into an assembly, remap the Hi-C reads to check your edits, check "
                "QV, and build the release for QC. Once QC passes, you run pp to prepare the "
                "submission."
            ),
        ),
        Lesson(
            title="setup — claim the ticket and build the workdir",
            why=(
                "Reads the ticket's YAML, creates the curation workdir, and copies the "
                "draft assembly into it as original.fa. Every later step resolves its "
                "inputs from what setup put there, so this always runs first. It does "
                "not copy the Pretext map — that map is downloaded separately (setup "
                "prints the scp command for it) and opened locally in PretextView."
            ),
            task="Run the setup step for this ticket. Every grit step needs -t <ticket>.",
            command="setup",
        ),
        _STATUS_LESSON,
        _AGP_MANUAL_LESSON,
        Lesson(
            title="pretext-to-asm — turn the curated map back into an assembly",
            why=(
                "pretext-to-asm takes the draft FASTA plus the AGP you just copied in "
                "and writes the curated FASTA for each haplotype, their chromosome "
                "lists and a log of the edits. Results land in "
                "workdir/pretext_to_asm/<timestamp>/."
            ),
            task=(
                "You have curated the Pretext map and copied the AGP in. Turn it back "
                "into an assembly. (? if you don't remember the step name.)"
            ),
            command="pretext-to-asm",
            check=(
                "the curated files in the Canonical files table, and the chromosome "
                "counts, sex chromosomes and breaks/joins under it"
            ),
        ),
        Lesson(
            title="hic-remapping — remap the HiC reads onto the curated assembly",
            why=(
                "Builds a fresh Pretext map from the curated assembly, so you can check "
                "your edits in PretextView before sending the ticket to QC. It submits "
                "a curationpretext job to LSF and returns straight away. Usually you "
                "remap only hap1, since curation focuses on one haplotype; --hap2 remaps "
                "both, for when you changed both. A haplotype whose map "
                "is already newer than its canonical FASTA is skipped, so re-running is "
                "safe."
            ),
            task="Remap the HiC reads for both haplotypes.",
            command="hic-remapping",
            args=["--hap2"],
            flag_hints={"--hap2": ("--hap2 runs both haplotypes; without it grit runs hap1 only.")},
            check=(
                "the remapped map for each haplotype in the Canonical files table, and "
                "the scp tip for downloading it. A ticket can collect several maps "
                "(one per remapping run); the table shows the latest one"
            ),
        ),
        Lesson(
            title="qv — QV and k-mer completeness",
            why=(
                "Runs MerquryFK on the curated assembly: QV measures base-level "
                "accuracy, k-mer completeness how much of the read k-mers the assembly "
                "contains. Both numbers go on the QC form, and status shows them once "
                "the run finishes."
            ),
            task="Compute QV and completeness for the curated assembly.",
            command="qv",
            check="the QV and Completeness tables at the bottom of the curation results",
        ),
        Lesson(
            title="finalize-qc — assemble the release",
            why=(
                "Copies the curated assembly, AGP and chromosome list into the ticket's "
                "assembly_curated/ release directory and the remapped map to the shared "
                "curated_pretext_maps/ dir, ready for another curator to QC. It uses "
                "the files in the Canonical files table, so check that table first."
            ),
            task="Build the release directory and the QC report.",
            command="finalize-qc",
        ),
        _QC_PASSED_LESSON,
        Lesson(
            title="status — the global view",
            why=(
                "`grit status` with no -t shows every active ticket, not just this "
                "one: species, last step, last run time, status. It's how you see "
                "what's in flight across your whole queue. Note where T-1 is now; "
                "you'll look again after pp."
            ),
            task="Show every active ticket: status, without -t this time.",
            command="status",
            needs_ticket=False,
        ),
        Lesson(
            title="pp — post-processing and submission prep",
            why=(
                "Once the ticket passes QC, pp runs the post-processing pipeline over "
                "the release directory: it adds the MT assembly to the final assembly "
                "and prepares the files for submission to ENA, then marks the ticket "
                "done in the registry. `pp` is a short alias for `post-processing`."
            ),
            task="Run post-processing on the finalized release.",
            command="pp",
        ),
        Lesson(
            title="status — the global view, after pp",
            why=(
                "The same `grit status`, now that pp has finished: T-1 has left the "
                "active list and shows up under Recently completed."
            ),
            task="Run the global status again.",
            command="status",
            needs_ticket=False,
        ),
    ],
)


_TUTORIAL_2 = Scenario(
    key="references",
    title="2 — Working with references",
    blurb="Finding a reference genome and using it to check and rename chromosomes.",
    yaml_path=DEMO_YAML_HAPS,
    ticket="T-2",
    difficulty="medium",
    lessons=[
        _read(
            "The case",
            (
                "This species has a close relative with a chromosome-level genome on NCBI. "
                "You fetch it as a reference, curate, and compare your assembly against it: "
                "BUSCO gene order, a FastGA alignment and its best-match table. The "
                "comparison shows that one of your chromosomes, SUPER_7, matches the "
                "reference's X. You name it X in PretextView, re-curate, remap both "
                "haplotypes and send the ticket to QC."
            ),
        ),
        Lesson(
            title="setup",
            why="Same first step as always — build the workdir and stage the draft assembly.",
            task="Set the ticket up.",
            command="setup",
        ),
        Lesson(
            title="find-reference — get something to compare against",
            why=(
                "Downloads the closest reference genome on NCBI for this species and "
                "preps it for the synteny/alignment steps below. If the reference it "
                "picks doesn't suit you, pass --local /path/to/reference.fa to use your own."
            ),
            task="Find the closest reference genome for this species.",
            command="find-reference",
        ),
        _AGP_MANUAL_LESSON_UNTAGGED,
        Lesson(
            title="pretext-to-asm",
            why=(
                "After curating in PretextView you have an AGP file, which you just "
                "copied into the workdir. pretext-to-asm takes the draft FASTA plus "
                "that AGP and writes an updated curated FASTA, into "
                "workdir/pretext_to_asm/<timestamp>/."
            ),
            task="Turn the curated map back into an assembly.",
            command="pretext-to-asm",
            check="both haplotypes' assembly FA now point into pretext_to_asm/",
        ),
        Lesson(
            title="busco-synteny — compare gene order against the reference",
            why=(
                "Plots BUSCO gene positions in the curated assembly against the "
                "reference, so you can see at a glance whether chromosome-scale synteny "
                "holds up. The BUSCO lineage comes from the ticket YAML (busco_lineage: "
                "vertebrata_odb10 here); pass --lineage only to override it, or when the "
                "YAML has none. Because find-reference already ran, --reference is not "
                "needed here — it would only be for overriding the auto-search."
            ),
            task="Run BUSCO synteny against the reference find-reference picked.",
            command="busco-synteny",
            check=(
                "the scp line under 'Download busco-synteny plot' — run it on your laptop "
                "to see a real example plot (reference chromosomes on one side, curated "
                "ones on the other)."
            ),
        ),
        Lesson(
            title="fastga — a second, alignment-based comparison",
            why=(
                "Runs a whole-genome alignment (FastGA) of the curated assembly against "
                "the same reference — a different, complementary view from BUSCO "
                "synteny's gene-order one. --reference is optional here too, for the "
                "same reason: find-reference already ran."
            ),
            task="Run FastGA against the reference.",
            command="fastga",
        ),
        Lesson(
            title="fastga-stats — read the alignment as a table",
            why=(
                "Turns fastga's PAF into a plain table: for each curated scaffold, its "
                "best-matching reference chromosome and how much of it is covered. This "
                "is what you actually read to decide chromosome numbering, rather than "
                "the raw PAF."
            ),
            task="Summarise the FastGA alignment as a table.",
            command="fastga-stats",
        ),
        Lesson(
            title="super-to-scaffold — which scaffold is really each chromosome",
            why=(
                "After curation a chromosome (SUPER_n) can be made of more than one "
                "original scaffold. This reports the single largest scaffold within "
                "each SUPER and what fraction of it that scaffold makes up."
            ),
            task="Report the largest scaffold within each curated chromosome.",
            shows=(
                "Nothing is submitted: super-to-scaffold reads the curated AGP from the "
                "latest pretext-to-asm run, prints the table right here and saves it as "
                "a CSV."
            ),
            command="super-to-scaffold",
        ),
        Lesson(
            title="Rename the sex chromosomes by hand, then re-curate",
            why=(
                "Look back at the fastga-stats table: SUPER_7 has no sex-chromosome "
                "label yet, but it aligns to the reference's chrX — that is how synteny "
                "with a reference finds a sex chromosome. The renaming "
                "happens back in PretextView, by hand: relabel the scaffold, re-export "
                "the AGP, and copy the new one in exactly like before. `grit status` "
                "would tell you when a fresh AGP is expected and where."
                "\n" + _PRESS_ENTER_FOR_AGP
            ),
            task="",
            command="",
            manual_action=_copy_agp_into_workdir,
        ),
        Lesson(
            title="post-curation — pretext-to-asm and hic-remapping together",
            why=(
                "A shortcut for the two steps you'd otherwise run back to back: "
                "pretext-to-asm on the new AGP, then hic-remapping to build the next "
                "Pretext map. --hap2 runs both haplotypes."
            ),
            task="Run post-curation for both haplotypes.",
            command="post-curation",
            args=["--hap2"],
            flag_hints={"--hap2": ("--hap2 runs both haplotypes; without it grit runs hap1 only.")},
            check=(
                "the Step history now lists every step you have run on this ticket, and "
                "in Canonical files the assembly now points into a newer pretext_to_asm/ "
                "run dir than after your first pretext-to-asm: canonical moved to this "
                "re-curation, where SUPER_7 is already renamed to X. Below it there is also "
                "a new tip "
                "to download the FastGA results, in case you want to view the alignment "
                "in D-GENIES or another dot-plot tool."
            ),
        ),
        Lesson(
            title="finalize-qc",
            why="Ships whatever is canonical right now into the release directory.",
            task="Build the release directory and the QC report.",
            command="finalize-qc",
            check=(
                "the QV and Completeness tables under the curation results: finalize-qc "
                "ran qv for you, since it hadn't run on this ticket yet."
            ),
        ),
        _QC_PASSED_LESSON,
        Lesson(
            title="pp",
            why=(
                "Adds the MT assembly and prepares the submission files for ENA, then "
                "marks the ticket done."
            ),
            task="Run post-processing.",
            command="pp",
        ),
    ],
)


_TUTORIAL_3 = Scenario(
    key="canonical-changes",
    title="3 — Steps that change the canonical FASTA",
    blurb="Microchromosomes, contaminant screening, and a reference a collaborator already had.",
    yaml_path=DEMO_YAML_HAPS,
    ticket="T-3",
    difficulty="hard",
    lessons=[
        _read(
            "The case",
            (
                "An assembly with many small chromosomes. After the first curation you take a"
                " closer look at the small ones and merge them back in, then screen the "
                "leftover scaffolds for contamination. Then the collaborators who sent the "
                "sample ask for the chromosomes to be numbered and oriented like a reference "
                "they already have, reference.fa. Each of these steps changes the assembly, "
                "so the point of this tutorial is to watch which FASTA is canonical as you "
                "go."
            ),
        ),
        _read(
            "Why grit tracks canonical files",
            "Some steps change the assembly FASTA, and some the chromosome list too. "
            "grit has to track which version is current, so that the right files go "
            "to submission.\n\n"
            "After pretext-to-asm, these steps change the genome:\n"
            "  • microchromosome-combine: FASTA and chromosome list\n"
            "  • blast-contaminants: FASTA\n"
            "  • rename-and-orient: FASTA and chromosome list\n"
            "  • pretext-to-asm-recurate: FASTA and chromosome list\n\n"
            "Each time you run one of them, its output becomes the canonical FASTA "
            "(and chromosome list, if it writes one), and every later step uses it.\n\n"
            "No step outranks another: canonical is simply the output of whichever of "
            "these steps ran last. You'll watch it move in `grit status` as you go.",
        ),
        Lesson(
            title="setup",
            why="Same first step as always.",
            task="Set the ticket up.",
            command="setup",
        ),
        _AGP_MANUAL_LESSON,
        Lesson(
            title="pretext-to-asm",
            why=(
                "After curating in PretextView you have an AGP file, which you just "
                "copied into the workdir. pretext-to-asm takes the draft FASTA plus "
                "that AGP and writes an updated curated FASTA, into "
                "workdir/pretext_to_asm/<timestamp>/."
            ),
            task="Turn the curated map back into an assembly.",
            command="pretext-to-asm",
            check="both haplotypes' assembly FA now point into pretext_to_asm/",
        ),
        Lesson(
            title="microchromosome-second-shot — a closer look at the small chromosomes",
            why=(
                "Some assemblies (birds especially) have many small chromosomes that are "
                "easy to miscurate at whole-genome zoom. This splits the curated assembly "
                "into large and small scaffolds and builds a fresh, zoomed-in HiC map of "
                "just the small ones for a second curation pass."
            ),
            task="Run the microchromosome second-shot pre-step.",
            command="microchromosome-second-shot",
        ),
        Lesson(
            title="microchromosome-combine — merge the re-curated smalls back in",
            why=(
                "After curating the zoomed-in small-chromosome map and copying its AGP "
                "into the second-shot run's curated_small_agp/ directory, this rebuilds "
                "the small chromosomes from that AGP and stitches them back together "
                "with the large scaffolds from the first pass. Its merged output becomes "
                "the new canonical assembly."
            ),
            task="Combine the re-curated small chromosomes with the large ones.",
            command="microchromosome-combine",
            check="canonical FA moved again — now microchromosome_combine/",
        ),
        Lesson(
            title="blast-contaminants — screen the non-chromosome scaffolds",
            why=(
                "Blasts the non-SUPER scaffolds of the curated assembly — the shrapnel "
                "that didn't get placed into a chromosome — against core-nt. "
                "Chromosomes themselves are not blasted. It compares the phylum of each "
                "blast hit with the curated species' own phylum, and drops any scaffold "
                "whose phylum doesn't match. Watch canonical: grit has no hardcoded step "
                "order — the freshest successful tracked output wins, so canonical moves "
                "here simply because this ran last."
            ),
            task="Screen the curated assembly for contaminants.",
            command="blast-contaminants",
            check="canonical FA moved again — now blast_contaminants/",
        ),
        Lesson(
            title="find-reference --local — a reference a collaborator already had",
            why=(
                "A collaborator working on a related species asked for the chromosomes "
                "renamed and oriented against a reference they already had on disk, "
                "rather than whatever NCBI's automatic search would pick. --local skips "
                "the download and preps that file directly."
            ),
            task="Prep the collaborator's reference, reference.fa, instead of searching NCBI.",
            command="find-reference",
            args=["--local", "reference.fa"],
            flag_hints={
                "--local": (
                    "find-reference --local reference.fa preps the reference FASTA you "
                    "already have instead of downloading one from NCBI."
                )
            },
        ),
        Lesson(
            title="fastga — align against it",
            why=(
                "rename-and-orient works from a FastGA alignment, not the reference "
                "directly — this is what produces the PAF it will read next. "
                "--reference isn't needed here: find-reference (with --local) already ran."
            ),
            task="Align the curated assembly against the collaborator's reference.",
            command="fastga",
        ),
        Lesson(
            title="rename-and-orient — apply the collaborator's numbering",
            why=(
                "Reads fastga's PAF and renames/flips scaffolds so the chromosome "
                "numbering matches the reference. --hap2 runs both haplotypes."
            ),
            task="Rename and orient the chromosomes for both haplotypes in one go.",
            command="rename-and-orient",
            args=["--hap2"],
            flag_hints={"--hap2": ("--hap2 runs both haplotypes; without it grit runs hap1 only.")},
            check="canonical chained forward to rename_and_orient/",
        ),
        Lesson(
            title="hic-remapping",
            why="Build the next Pretext map from whatever is canonical now.",
            task="Remap the HiC reads for hap1.",
            command="hic-remapping",
        ),
        Lesson(
            title="finalize-qc",
            why="Ships whatever is canonical right now.",
            task="Build the release directory and the QC report.",
            command="finalize-qc",
        ),
        _QC_PASSED_LESSON,
        Lesson(
            title="pp",
            why=(
                "Adds the MT assembly and prepares the submission files for ENA, then "
                "marks the ticket done."
            ),
            task="Run post-processing.",
            command="pp",
        ),
    ],
)


_TUTORIAL_4 = Scenario(
    key="recurate",
    title="4 — Curating an already-curated map",
    blurb=(
        "A second curation round on a map that has already been curated once "
        "and remapped with hic-remapping."
    ),
    yaml_path=DEMO_YAML_HAPS,
    ticket="T-4",
    difficulty="medium",
    lessons=[
        _read(
            "The case",
            (
                "You curate both haplotypes and remap them as usual. Then more fixes turn out"
                " to be needed (typically after QC feedback), and instead of continuing to"
                " curate in the original map you make them directly in the remapped maps from"
                " the first round: you recurate hap1 on top of the current assembly, then"
                " hap2 the same way from its own map."
            ),
        ),
        Lesson(
            title="setup",
            why="Same first step as always.",
            task="Set the ticket up.",
            command="setup",
        ),
        _AGP_MANUAL_LESSON,
        Lesson(
            title="post-curation — the first full round",
            why=(
                "Runs pretext-to-asm, haplotig-files and hic-remapping in sequence — a "
                "shortcut for the usual first-round chain, ending with a fresh Pretext "
                "map ready for a second look."
            ),
            task="Run the first post-curation round, remapping both haplotypes.",
            command="post-curation",
            args=["--hap2"],
            flag_hints={
                "--hap2": (
                    "post-curation --hap2 remaps hap1 and hap2 — each recurate round "
                    "starts from that haplotype's remapped map."
                )
            },
            check=(
                "both remapped maps in Canonical files, and the scp tips to download them. "
                "Those maps are what you curate in the second round"
            ),
        ),
        _read(
            "How recuration works",
            "Instead of going back to the original map, you can take the map from the "
            "first round of hic-remapping and make your changes directly in it. Then "
            "copy the new AGP into workdir/recurate/ and run post-curation-recurate "
            "(or pretext-to-asm-recurate, then hic-remapping) to build the updated "
            "assembly and its remapped map. These steps use the current canonical FASTA "
            "as original.fa, and their output becomes canonical.\n\n"
            "Try not to use this often: part of the record of what changed relative to "
            "the original draft genome is lost. But some cases can't be done without "
            "it, when continuing to curate in the original map would take too long.\n\n"
            "General advice: use it after you get QC feedback. Otherwise it's easy to "
            "get lost in genome versions.",
        ),
        Lesson(
            title="Copy the recurate AGP into workdir/recurate/",
            why=(
                "Curate hap1's remapped map in PretextView, export the AGP, and scp it "
                "into the ticket's recurate/ dir, which setup created:\n"
                "  scp ~/curations/work/<tol_id>/<tol_id>.hap1*.agp* "
                "<farm host>:<workdir>/recurate/\n"
                "Any name matching <tol_id>*hap1*.agp* works.\n"
                "Press Enter and the tutorial puts a placeholder AGP into the sandbox's "
                "recurate/ dir for you."
            ),
            task="",
            command="",
            manual_action=_copy_recurate_agp_into_workdir,
        ),
        Lesson(
            title="post-curation-recurate — curate the remapped map again",
            why=(
                "Applies the recurate AGP on top of the current canonical FASTA, then "
                "remaps again — a shortcut for pretext-to-asm-recurate + hic-remapping."
            ),
            task="Recurate hap1's remapped map.",
            command="post-curation-recurate",
            check=(
                "hap1's assembly FA and chr list in Canonical files now point into "
                "pretext_to_asm_recurate/, and its map into a new hic_remapping/ run"
            ),
        ),
        Lesson(
            title="Copy hap2's recurate AGP into workdir/recurate/",
            why=(
                "Same for hap2: curate its remapped map, export the AGP and scp it into "
                "recurate/ — any name matching <tol_id>*hap2*.agp* works, so it sits "
                "beside hap1's without being mistaken for it.\n"
                "Press Enter and the tutorial puts it there for you."
            ),
            task="",
            command="",
            manual_action=lambda ticket: _copy_recurate_agp_into_workdir(ticket, "hap2"),
        ),
        Lesson(
            title="post-curation-recurate --hap2 — the second haplotype",
            why=(
                "Each haplotype is recurated from its own AGP, so here --hap2 means hap2 "
                "instead of hap1 — hap1's recurated files stay as they are."
            ),
            task="Recurate hap2's remapped map.",
            command="post-curation-recurate",
            args=["--hap2"],
            flag_hints={
                "--hap2": (
                    "post-curation-recurate --hap2 recurates hap2 (instead of hap1) from "
                    "its own AGP."
                )
            },
            check=(
                "hap2's files now point into pretext_to_asm_recurate_hap2/ and "
                "hic_remapping_hap2/, while hap1's still point into pretext_to_asm_recurate/"
            ),
        ),
        Lesson(
            title="finalize-qc",
            why="Ships whatever is canonical now — the recurated assembly, not the first round.",
            task="Build the release directory and the QC report.",
            command="finalize-qc",
        ),
        _QC_PASSED_LESSON,
        Lesson(
            title="pp",
            why=(
                "Adds the MT assembly and prepares the submission files for ENA, then "
                "marks the ticket done."
            ),
            task="Run post-processing.",
            command="pp",
        ),
    ],
)


_TUTORIAL_5 = Scenario(
    key="other",
    title="5 — Other commands",
    blurb="sex-matcher, an untracked contaminant check, and recovering from a bad rename.",
    yaml_path=DEMO_YAML_INSECT,
    ticket="T-5",
    difficulty="medium",
    lessons=[
        _read(
            "The case",
            (
                "Here you curate a moth (Lepidoptera). First you run sex-matcher to find the "
                "sex chromosomes. While curating you notice a few scaffolds that look like "
                "contamination and decide to remove them straight from the Hi-C map, but "
                "before that you check with blast-contaminants that they really are "
                "contaminants. Then the colleagues who sent the sample ask for the "
                "chromosomes to be renamed to match a reference they sent, reference.fa. You "
                "do that with rename-and-orient, but it doesn't come out as expected, so you "
                "roll the change back in grit and redo it."
            ),
        ),
        Lesson(
            title="setup",
            why="Same first step as always.",
            task="Set the ticket up.",
            command="setup",
        ),
        Lesson(
            title="sex-matcher — check for sex chromosomes",
            why=(
                "Runs a BUSCO-based comparison to spot likely sex chromosomes before you "
                "curate. grit only runs it for insects and nematodes, i.e. ToL IDs "
                "starting ic, il, id or n — this ticket is ilTutDemo1, a moth. Its results "
                "show up as a Best_match file, and `grit status` will list this run once "
                "it's done."
            ),
            task="Run sex-matcher.",
            command="sex-matcher",
            check=(
                "Sex matches under the curation results: HAP1_SCAFFOLD_12 and "
                "HAP2_SCAFFOLD_12 carry far more Z-linked genes than any other scaffold, "
                "so that scaffold is the Z. Keep it in mind while you curate"
            ),
        ),
        _AGP_MANUAL_LESSON,
        Lesson(
            title="pretext-to-asm",
            why=(
                "After curating in PretextView you have an AGP file, which you just "
                "copied into the workdir. pretext-to-asm takes the draft FASTA plus "
                "that AGP and writes an updated curated FASTA, into "
                "workdir/pretext_to_asm/<timestamp>/."
            ),
            task="Turn the curated map back into an assembly.",
            command="pretext-to-asm",
            check="both haplotypes' assembly FA now point into pretext_to_asm/",
        ),
        Lesson(
            title="blast-contaminants --untracked — look without committing",
            why=(
                "Blasts the non-SUPER scaffolds against core-nt and compares phylum to "
                "flag contaminants, same as always — but --untracked means this run's "
                "output is never canonical, no matter how fresh it is. That's the point "
                "here: you want to *see* what blast calls a contaminant so you can decide "
                "by hand whether to remove it from the map yourself, without this run "
                "silently becoming the assembly every later step consumes."
            ),
            task="Run the contaminant screen without letting it become canonical.",
            command="blast-contaminants",
            args=["--untracked"],
            flag_hints={
                "--untracked": (
                    "--untracked (-u) runs the step but keeps its output out of the "
                    "canonical pool — useful for looking without committing."
                )
            },
        ),
        Lesson(
            title="Remove the flagged scaffolds by hand, then copy the new AGP in",
            why=(
                "blast-contaminants found that HAP1_SCAFFOLD_123 and HAP1_SCAFFOLD_234 are "
                "bacterial contamination. They are listed in the run's BED file:\n"
                "  <workdir>/blast_contaminants/<run>/hap1/<tol_id>.hap1.contaminated.bed\n"
                "So you deleted them in PretextView yourself, re-exported, and now copy "
                "the new AGP in — the same action as always."
                "\n" + _PRESS_ENTER_FOR_AGP
            ),
            task="",
            command="",
            manual_action=_copy_agp_into_workdir,
        ),
        Lesson(
            title="post-curation",
            why="pretext-to-asm on the new AGP, then hic-remapping, in one command.",
            task="Run post-curation.",
            command="post-curation",
        ),
        Lesson(
            title="find-reference --local — the colleagues' reference",
            why=(
                "The colleagues sent their own reference, reference.fa, so skip the NCBI "
                "search: --local preps that file to align and rename against."
            ),
            task="Prep the colleagues' reference, reference.fa.",
            command="find-reference",
            args=["--local", "reference.fa"],
            flag_hints={
                "--local": (
                    "find-reference --local reference.fa preps the reference FASTA you "
                    "already have instead of downloading one from NCBI."
                )
            },
        ),
        Lesson(
            title="fastga",
            why="Align the curated assembly against it — rename-and-orient reads this PAF next.",
            task="Run FastGA against the reference.",
            command="fastga",
        ),
        Lesson(
            title="rename-and-orient — and this time we forgot --untracked",
            why=(
                "Renames and orients both haplotypes from the FastGA alignment — but "
                "suppose the result comes out wrong (a bad reference match, a coverage "
                "threshold that renamed too little) and, worse, you forgot --untracked, "
                "so this bad output is now canonical. Nothing is lost; the next lesson "
                "backs it out."
            ),
            task="Rename and orient both haplotypes.",
            command="rename-and-orient",
            args=["--hap2"],
            flag_hints={"--hap2": ("--hap2 runs both haplotypes; without it grit runs hap1 only.")},
            check="canonical FA moved to rename_and_orient/ — the run you don't want",
        ),
        Lesson(
            title="untrack — put canonical back",
            why=(
                "`grit untrack` marks one run non-canonical without deleting anything — "
                "the run dir, files and history all stay, they just stop counting. "
                "Canonical falls back to the next-freshest tracked output. It takes -r / "
                "--run with the run's ID: run `grit status -t <ticket>` first and copy the "
                "ID of the rename_and_orient row from the step-history table."
            ),
            task="Demote the bad hap1 rename-and-orient run.",
            command="untrack",
            run_of="rename_and_orient",
            flag_hints={
                "--run": (
                    "untrack needs the run's ID: -r <ID of the rename_and_orient row in "
                    "grit status -t <ticket>>."
                )
            },
            check=(
                "hap1's assembly FA fell back to pretext_to_asm/ — but hap2's still points "
                "into rename_and_orient_hap2/, the bad run"
            ),
            shows=(
                "untrack runs nothing on the farm — no bsub, no tool. It appends a "
                'status="untracked" record for this run straight to the registry, so '
                "canonical resolution skips it from then on."
            ),
        ),
        Lesson(
            title="untrack — and hap2's run too",
            why=(
                "rename-and-orient --hap2 tracks each haplotype as its own step: hap2's "
                "run is rename_and_orient_hap2, with its own ID. Untracking the "
                "rename_and_orient run only demoted hap1, so the bad hap2 output is still "
                "canonical. Untrack it as well."
            ),
            task="Demote the bad hap2 rename-and-orient run.",
            command="untrack",
            run_of="rename_and_orient_hap2",
            flag_hints={
                "--run": (
                    "this time the hap2 run: -r <ID of the rename_and_orient_hap2 row in "
                    "grit status -t <ticket>>."
                )
            },
            check="both haplotypes' assembly FA are back in pretext_to_asm/",
            shows=(
                "Again nothing runs on the farm: a registry record marks the hap2 run untracked."
            ),
        ),
        Lesson(
            title="rename-and-orient --mapping-table — redo it correctly",
            why=(
                "With the coverage threshold or the reference sorted out, redo the "
                "rename with a pre-built mapping table instead of a fresh FastGA PAF — "
                "useful when you already know the correct chromosome-to-scaffold mapping "
                "and don't want to re-run the alignment. --hap2 redoes hap2 with the same "
                "table."
            ),
            task="Redo the rename for both haplotypes using a correct, pre-built mapping table.",
            command="rename-and-orient",
            args=["--mapping-table", "table.tsv", "--hap2"],
            flag_hints={
                "--mapping-table": (
                    "--mapping-table (-mt) <file> reuses a pre-built chromosome mapping "
                    "instead of a FastGA PAF — no fresh alignment needed."
                ),
                "--hap2": "--hap2 runs both haplotypes; without it grit runs hap1 only.",
            },
            check=(
                "canonical is rename_and_orient/ and rename_and_orient_hap2/ again, this "
                "time the correct runs"
            ),
        ),
        Lesson(
            title="finalize-qc",
            why="Ships whatever is canonical now — the corrected rename.",
            task="Build the release directory and the QC report.",
            command="finalize-qc",
        ),
        _QC_PASSED_LESSON,
        Lesson(
            title="pp",
            why=(
                "Adds the MT assembly and prepares the submission files for ENA, then "
                "marks the ticket done."
            ),
            task="Run post-processing.",
            command="pp",
        ),
    ],
)


SCENARIOS: list[Scenario] = [
    _TUTORIAL_0,
    _TUTORIAL_1,
    _TUTORIAL_2,
    _TUTORIAL_3,
    _TUTORIAL_4,
    _TUTORIAL_5,
]


def find_scenario(key: str) -> Scenario | None:
    """Return the scenario registered under *key*, or None."""
    return next((s for s in SCENARIOS if s.key == key), None)
