"""Parsers for curation step output files used in `grit status -t`."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Data containers
# ---------------------------------------------------------------------------


@dataclass
class CurationResults:
    autosomes: int | None = None  # non-sex, non-unloc chromosomes
    allosomes: str = ""  # e.g. "ZW", "XY", "Z1W1W2"
    b_chromosomes: str = ""  # e.g. "B1B2B3", the Jira form's format
    cuts: int | None = None
    breaks: int | None = None
    joins: int | None = None
    sex_matches: list[tuple[str, str]] = field(default_factory=list)  # (scaffold, count)
    qv_text: str | None = None
    completeness_text: str | None = None
    busco_lineage: str | None = None
    busco_summary: str | None = None  # the C:...% line of BUSCO's short summary

    def has_any(self) -> bool:
        return any(
            [
                self.autosomes is not None,
                self.cuts is not None,
                self.sex_matches,
                self.qv_text,
                self.completeness_text,
                self.busco_summary,
            ]
        )


# ---------------------------------------------------------------------------
# Individual parsers
# ---------------------------------------------------------------------------


def parse_chromosome_list(path: Path) -> tuple[int, list[str], list[str]]:
    """Return (autosome_count, [sex_chrom_ids], [b_chrom_ids]) from one haplotype
    CSV, deduped within the file. Unlocalized scaffolds (marker on either the
    scaffold name or the chromosome label) are excluded from all three."""
    autosomes = 0
    seen_sex_ids: set[str] = set()
    sex_ids = []
    b_ids: list[str] = []
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(",")
        if len(parts) < 2:
            continue
        scaffold_name = parts[0].strip()
        chrom_id = parts[1].strip()
        if "unloc" in scaffold_name.lower() or "unloc" in chrom_id.lower():
            continue
        if re.fullmatch(r"B\d+", chrom_id, re.IGNORECASE):
            if chrom_id not in b_ids:
                b_ids.append(chrom_id)
        elif re.search(r"[XYZW]", chrom_id, re.IGNORECASE):
            if chrom_id not in seen_sex_ids:
                seen_sex_ids.add(chrom_id)
                sex_ids.append(chrom_id)
        else:
            autosomes += 1
    return autosomes, sex_ids, b_ids


_SEX_SORT_ORDER = {"Z": 0, "X": 0, "W": 1, "Y": 1}


def _build_allosome_string(sex_ids: list[str]) -> str:
    """Build canonical allosome string from sex chrom IDs across all haplotypes
    (not deduped — e.g. ["Z", "Z"] is a real ZZ pair, one per haplotype).

    Single sex chrom found → append "O" (e.g. "Z" → "ZO").
    Multiple → sort Z/X before W/Y, then join (e.g. ["W", "Z"] → "ZW", ["Z", "Z"] → "ZZ").
    """
    if not sex_ids:
        return ""
    if len(sex_ids) == 1:
        return sex_ids[0] + "O"

    def sort_key(s: str) -> tuple:
        letter = re.sub(r"\d", "", s).upper()
        num = int(m.group()) if (m := re.search(r"\d+", s)) else 0
        return (_SEX_SORT_ORDER.get(letter, 2), num, letter)

    return "".join(sorted(sex_ids, key=sort_key))


def parse_pta_log(path: Path) -> tuple[int, int, int] | None:
    """Return (cuts, breaks, joins) from pretext_to_asm log, or None if not found."""
    m = re.search(
        r"Curation made (\d+) cuts? in (?:\w+\s+)?contigs?,\s*"
        r"(\d+) breaks? at (?:\w+\s+)?gaps? and (\d+) joins?",
        path.read_text(),
    )
    if m:
        return int(m.group(1)), int(m.group(2)), int(m.group(3))
    return None


def parse_sex_matcher(path: Path, n: int = 5) -> list[tuple[str, str]]:
    """Return top-n (scaffold, count) pairs from a Best_match* file."""
    lines = path.read_text().splitlines()
    results = []
    for line in lines[1:]:  # skip header
        line = line.strip()
        if not line:
            continue
        parts = line.split(",")
        if len(parts) >= 2:
            results.append((parts[0].strip(), parts[1].strip()))
        if len(results) >= n:
            break
    return results


def parse_lsf_exit_reason(log_path: Path) -> str | None:
    """Return the LSF ``TERM_*`` termination reason from a bsub log file, or None.

    LSF appends a line like ``TERM_MEMLIMIT: job killed after reaching LSF
    memory usage limit.`` to the job's stdout/stderr log when it kills a job.
    """
    if not log_path.exists():
        return None
    m = re.search(r"\b(TERM_\w+):", log_path.read_text())
    return m.group(1) if m else None


def find_lsf_log(run_dir: Path) -> Path | None:
    """Return the most likely bsub log file in *run_dir*, or None if not found.

    Prefers stderr-style files (``e_*``, ``*.err``) since LSF's TERM_ message
    is always written there; falls back to stdout-style files.
    """
    if not run_dir.is_dir():
        return None
    for pattern in ("e_*", "*.err", "o_*", "*.out", "*.log"):
        matches = sorted(run_dir.glob(pattern))
        if matches:
            return matches[0]
    return None


def read_tabular(path: Path) -> str:
    """Return file content with whitespace-only lines stripped."""
    return "\n".join(line for line in path.read_text().splitlines() if line.strip())


# ---------------------------------------------------------------------------
# Collector
# ---------------------------------------------------------------------------


def collect_curation_results(
    tracker,
    workdir: Path,
    tol_id: str,
    curated_dir: Path | None = None,
) -> CurationResults:
    """
    Gather all available curation result data for a ticket workdir.

    Searches pretext_to_asm and sex_matcher run dirs (via tracker).
    QV / completeness files are looked up in:
      1. curated_dir/merquryk/  (assembly curated dir, passed from ctx)
      2. workdir/merquryk/      (fallback)
    """
    r = CurationResults()

    pta_dir = tracker.latest_run_dir("pretext_to_asm") if tracker else None
    sex_dir = tracker.latest_run_dir("sex_matcher") if tracker else None

    # --- chromosome list (aggregate across all haplotype CSVs) ---
    for d in [d for d in (pta_dir, workdir) if d and d.exists()]:
        csv_files = sorted(d.glob(f"{tol_id}*.chromosome.list.csv"))
        if csv_files:
            all_sex_ids: list[str] = []
            all_b_ids: set[str] = set()
            parsed_any = False
            for csv_path in csv_files:
                try:
                    autosomes, sex_ids, b_ids = parse_chromosome_list(csv_path)
                except Exception as e:
                    log.warning("Failed to parse chromosome list %s: %s", csv_path, e)
                    continue
                if not parsed_any:
                    r.autosomes = autosomes  # use first successfully parsed hap
                    parsed_any = True
                all_sex_ids.extend(sex_ids)
                all_b_ids.update(b.upper() for b in b_ids)
            if parsed_any:
                r.allosomes = _build_allosome_string(all_sex_ids)
                r.b_chromosomes = "".join(sorted(all_b_ids, key=lambda b: int(b[1:])))
            break

    # --- pretext_to_asm log (cuts / breaks / joins) ---
    if pta_dir and pta_dir.exists():
        log_files = list(pta_dir.glob(f"{tol_id}*.log"))
        if log_files:
            try:
                parsed = parse_pta_log(log_files[0])
                if parsed:
                    r.cuts, r.breaks, r.joins = parsed
            except Exception as e:
                log.warning("Failed to parse pretext_to_asm log %s: %s", log_files[0], e)

    # --- pretext_to_asm_micro log (birds microchromosome workflow) ---
    # If the ticket went through microchromosome-second-shot/-combine, add its
    # breaks/joins to the main round's totals so `grit status` reports one
    # combined figure. Skipped entirely if the main parse above found nothing.
    if r.breaks is not None and tracker:
        pta_micro_dir = tracker.latest_run_dir("pretext_to_asm_micro")
        if pta_micro_dir and pta_micro_dir.exists():
            micro_log_files = list(pta_micro_dir.glob(f"{tol_id}*.log"))
            if micro_log_files:
                try:
                    micro_parsed = parse_pta_log(micro_log_files[0])
                    if micro_parsed:
                        micro_cuts, micro_breaks, micro_joins = micro_parsed
                        r.cuts += micro_cuts
                        r.breaks += micro_breaks
                        r.joins += micro_joins
                except Exception as e:
                    log.warning(
                        "Failed to parse pretext_to_asm_micro log %s: %s", micro_log_files[0], e
                    )

    # --- sex matcher ---
    for d in [d for d in (sex_dir, workdir) if d and d.exists()]:
        best_files = list(d.glob("Best_match*"))
        if best_files:
            try:
                r.sex_matches = parse_sex_matcher(best_files[0])
            except Exception as e:
                log.warning("Failed to parse sex matcher output %s: %s", best_files[0], e)
            break

    # --- QV and completeness: tracker outputs first, curated_dir/merquryk fallback ---
    qv_path = (
        Path(tracker.get_output("qv", "qv")) if tracker and tracker.get_output("qv", "qv") else None
    )
    comp_path = (
        Path(tracker.get_output("qv", "completeness_stats"))
        if tracker and tracker.get_output("qv", "completeness_stats")
        else None
    )

    if curated_dir:
        mdir = curated_dir / "merquryk"
        if qv_path is None:
            qv_path = mdir / f"{tol_id}.qv"
        if comp_path is None:
            comp_path = mdir / f"{tol_id}.completeness.stats"

    if qv_path and qv_path.exists():
        try:
            r.qv_text = read_tabular(qv_path)
        except Exception as e:
            log.warning("Failed to read QV file %s: %s", qv_path, e)

    if comp_path and comp_path.exists():
        try:
            r.completeness_text = read_tabular(comp_path)
        except Exception as e:
            log.warning("Failed to read completeness file %s: %s", comp_path, e)

    # --- BUSCO curated: short_summary.specific.<lineage>.<out>.txt ---
    busco_summary = tracker.get_output("busco_curated", "summary") if tracker else None
    if busco_summary and Path(busco_summary).exists():
        try:
            lines = Path(busco_summary).read_text().splitlines()
            r.busco_summary = next((s.strip() for s in lines if s.strip().startswith("C:")), None)
            r.busco_lineage = Path(busco_summary).name.split(".")[2]
        except Exception as e:
            log.warning("Failed to read BUSCO summary %s: %s", busco_summary, e)

    return r
