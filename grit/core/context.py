"""
CurationContext — central state object for the curation pipeline.

Created via CurationContext.from_ticket(ticket_id, user_config) and passed to
all step functions. Holds no global state.
"""

from __future__ import annotations

import logging
import os
import re
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

import click
import yaml

log = logging.getLogger(__name__)

if TYPE_CHECKING:
    from grit.core.run_tracker import RunTracker


class UnsupportedAssemblyTypeError(click.ClickException):
    """YAML declares an assembly type grit recognises but cannot yet handle.

    A ClickException so the curator gets the message and exit code 1 rather than a
    traceback; it is still an ordinary exception when raised outside the CLI.
    """


@dataclass
class UserConfig:
    """Curator user config (loaded from ~/.grit/grit_curation_config.yaml)."""

    username: str
    pretext_maps_nfs: Path
    curated_pretext_maps_nfs: Path
    farm_host: str
    gritjiraissue_path: str
    email: str = ""

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "UserConfig":
        return cls(
            username=d["username"],
            pretext_maps_nfs=Path(d["pretext_maps_nfs"]),
            curated_pretext_maps_nfs=Path(d["curated_pretext_maps_nfs"]),
            farm_host=d["farm_host"],
            gritjiraissue_path=d["gritjiraissue_path"],
            email=d.get("email") or "",
        )


@dataclass
class CurationContext:
    """
    Full context for a single curation ticket.

    All paths are computed; all fields from the Jira YAML are parsed.
    Created via CurationContext.from_ticket() or CurationContext.from_yaml().
    """

    # --- identifiers ---
    ticket_id: str
    tol_id: str
    species: str

    # --- assembly type ---
    assembly_type: str  # 'hap1' | 'primary' (paternal/maternal rejected, see _detect_assembly_type)
    hap1_prefix: str  # 'hap1' | 'primary'
    hap2_prefix: str  # 'hap2' | 'alternate'
    combine_for_curation: bool  # merged map flag

    # --- sequencing data ---
    hic_dir: Path
    long_reads_dir: Path
    read_type: str  # 'hifi' | 'ont'

    # --- assembly paths ---
    assembly_draft_dir: Path  # .../assembly/draft/<tol_id.date>/
    assembly_curated_dir: Path  # .../assembly/curated/<tol_id.release>/

    # --- working directory ---
    workdir: Path  # .../working/<username>_curation/<tol_id>/, or setup --workdir's path

    # --- NFS paths (from user config) ---
    pretext_maps_nfs: Path
    curated_pretext_maps_nfs: Path

    # --- farm access ---
    farm_host: str
    username: str
    email: str = ""

    # --- optional fields ---
    teloseq: str = ""  # "--teloseq TTAGG" or ""
    release_version: int = 1  # release version from the ticket
    print_only: bool = False  # if True, print commands instead of running them
    dry_run: bool = False  # if True, isolate workdir/registry under dry_run_root()
    untracked: bool = False  # if True, tracker.start() marks runs as non-canonical
    bsub_ram: int | None = None  # if set, overrides a step's default LSF memory limit (MB)
    chromosome_list_files: int | None = None  # Jira "Chromosome list files"; None if unset/no Jira
    foreign: bool = False  # another curator's ticket (`--user`): no registry read or written
    forked_from: str | None = None  # `grit fork`: the curator whose ticket this copies

    # --- raw data ---
    yaml_data: dict[str, Any] = field(default_factory=dict)
    yaml_path: Path | None = None  # filesystem path to the ticket's YAML, if known

    # --- run tracking (populated by from_yaml) ---
    tracker: RunTracker | None = field(default=None, repr=False, compare=False)

    @property
    def tol_id_versioned(self) -> str:
        """Example: sDipInt39.1"""
        return f"{self.tol_id}.{self.release_version}"

    @property
    def recurate_dir(self) -> Path:
        """Where the curator drops re-curated AGPs for pretext-to-asm-recurate."""
        return self.workdir / "recurate"

    # ------------------------------------------------------------------
    # Constructors
    # ------------------------------------------------------------------

    @classmethod
    def from_yaml(
        cls,
        ticket_id: str,
        yaml_data: dict[str, Any],
        user_config: dict[str, Any],
        *,
        teloseq: str = "",
        print_only: bool = False,
        dry_run: bool = False,
        untracked: bool = False,
        bsub_ram: int | None = None,
        yaml_path: Path | None = None,
        workdir: Path | None = None,
    ) -> "CurationContext":
        """
        Build a CurationContext directly from a parsed YAML dict and user config.

        This is the canonical constructor — all field derivation lives here.
        """
        cfg = UserConfig.from_dict(user_config)

        # print_only takes precedence over dry_run — resolved once, here, so every
        # step's `if ctx.dry_run:` check inherits it. Paths still follow the
        # requested dry_run: --dry-run --print-only prints the real commands
        # against the sandbox's state.
        sandbox = dry_run
        dry_run = dry_run and not print_only

        assembly_type, hap1_prefix, hap2_prefix = _detect_assembly_type(yaml_data)

        tol_id: str = yaml_data["specimen"]
        species: str = yaml_data.get("species", "")
        hic_dir = Path(yaml_data["hic_read_dir"])

        pacbio_dir_raw: str = yaml_data.get("pacbio_read_dir") or ""
        ont_dir_raw: str = yaml_data.get("ont_read_dir") or ""
        pacbio_read_type: str = yaml_data.get("pacbio_read_type") or ""

        if pacbio_dir_raw:
            long_reads_dir = Path(pacbio_dir_raw)
            read_type = pacbio_read_type if pacbio_read_type else "hifi"
        elif ont_dir_raw:
            long_reads_dir = Path(ont_dir_raw.replace("fasta", ""))
            read_type = "ont"
        else:
            raise ValueError(f"No long reads found in YAML for ticket {ticket_id}")

        # assembly_draft_dir = versioned subdir, e.g. .../assembly/draft/sDipInt39.1/
        assembly_draft_dir = Path(yaml_data[assembly_type]).parent

        combine_for_curation: bool = bool(yaml_data.get("combine_for_curation", False))
        release_version: int = int(yaml_data.get("release_version", 1))

        assembly_curated_dir = (
            Path(str(assembly_draft_dir.parent).replace("assembly/draft", "assembly/curated"))
            / f"{tol_id}.{release_version}"
        )

        from grit.core.registry import RegistryManager, dry_run_root
        from grit.core.run_tracker import RunTracker

        if sandbox:
            # Keyed by ticket_id, not tol_id — two dry-run tickets sharing a
            # YAML fixture (same tol_id) must get independent sandboxes.
            workdir = dry_run_root() / ticket_id
            assembly_curated_dir = (
                dry_run_root() / ticket_id / "assembly_curated" / f"{tol_id}.{release_version}"
            )
            tracker = RunTracker(
                workdir,
                print_only=print_only,
                registry=RegistryManager(registry_dir=dry_run_root()),
                hap_prefixes=(hap1_prefix, hap2_prefix),
            )
        else:
            workdir = workdir or _derive_workdir(
                assembly_draft_dir.parent, cfg.username, tol_id, release_version
            )
            tracker = RunTracker(
                workdir, print_only=print_only, hap_prefixes=(hap1_prefix, hap2_prefix)
            )

        return cls(
            ticket_id=ticket_id,
            tol_id=tol_id,
            species=species,
            assembly_type=assembly_type,
            hap1_prefix=hap1_prefix,
            hap2_prefix=hap2_prefix,
            combine_for_curation=combine_for_curation,
            hic_dir=hic_dir,
            long_reads_dir=long_reads_dir,
            read_type=read_type,
            assembly_draft_dir=assembly_draft_dir,
            assembly_curated_dir=assembly_curated_dir,
            workdir=workdir,
            pretext_maps_nfs=cfg.pretext_maps_nfs,
            curated_pretext_maps_nfs=cfg.curated_pretext_maps_nfs,
            farm_host=cfg.farm_host,
            username=cfg.username,
            email=cfg.email,
            teloseq=teloseq,
            release_version=release_version,
            print_only=print_only,
            dry_run=dry_run,
            untracked=untracked,
            bsub_ram=bsub_ram,
            yaml_data=yaml_data,
            yaml_path=yaml_path,
            tracker=tracker,
        )

    @classmethod
    def from_ticket(
        cls,
        ticket_id: str,
        user_config: dict[str, Any],
        *,
        gritjiraissue_module=None,
        yaml_override: dict[str, Any] | None = None,
        print_only: bool = False,
        dry_run: bool = False,
        untracked: bool = False,
        bsub_ram: int | None = None,
        refresh_jira: bool = False,
        workdir_override: Path | None = None,
        owner: str | None = None,
        detect_owner: Callable[[str], None] | None = None,
    ) -> "CurationContext":
        """
        Build context from the registry's cached Jira fields, else Jira (or yaml_override).

        With *owner* (another curator's username) the workdir is theirs and no registry
        is read or written. With *detect_owner*, an unregistered ticket whose workdir
        exists only under one colleague becomes theirs once the callback returns.
        """
        if owner:
            if dry_run:
                raise click.UsageError("--user and --dry-run can't be combined.")
            user_config = {**user_config, "username": owner}
        cfg = UserConfig.from_dict(user_config)

        from grit.core.registry import RegistryManager

        yaml_path: Path | None = None
        registry = RegistryManager.for_run(dry_run)
        entry = {} if owner else registry.find_ticket(ticket_id) or {}
        cached = None if (refresh_jira or yaml_override is not None) else entry.get("jira")
        if workdir_override is None and entry.get("workdir_override"):
            workdir_override = Path(entry["workdir"])

        if yaml_override is not None:
            yaml_data = yaml_override
            teloseq_raw = ""
            chr_lists = None
        elif cached and Path(cached["yaml_path"]).is_file():
            log.debug("%s: using Jira fields cached in the registry", ticket_id)
            yaml_path = Path(cached["yaml_path"])
            yaml_data = yaml.safe_load(yaml_path.read_text())
            if cached["release_version"] is not None:
                yaml_data = {**yaml_data, "release_version": cached["release_version"]}
            teloseq_raw = cached["teloseq"]
            chr_lists = None  # edited in Jira after finalize-qc; pp refreshes
        else:
            if gritjiraissue_module is None:
                sys.path.insert(0, os.path.expanduser(cfg.gritjiraissue_path))
                import GritJiraIssue as gritjiraissue_module  # noqa: N811

            jira_issue = gritjiraissue_module.GritJiraIssue(ticket_id)
            yaml_data = jira_issue.yaml
            try:
                yaml_data = {**yaml_data, "release_version": int(jira_issue.get_release_version())}
            except (TypeError, ValueError):
                log.warning(
                    "%s: Jira release_version field is empty; using %s",
                    ticket_id,
                    yaml_data.get("release_version", 1),
                )
            teloseq_raw = jira_issue.issue_json["fields"].get("customfield_11650") or ""
            chr_lists = _jira_int(jira_issue.issue_json["fields"].get("customfield_13210"))

            raw_yaml_path = jira_issue.get_custom_field("yaml")
            yaml_path = Path(raw_yaml_path) if raw_yaml_path else None
            if yaml_path and not owner:  # a YAML kept only as an attachment can't be cached
                registry.cache_jira(
                    ticket_id,
                    {
                        "yaml_path": str(yaml_path),
                        "release_version": yaml_data.get("release_version"),
                        "teloseq": teloseq_raw,
                    },
                )

        teloseq = f"--teloseq {teloseq_raw}" if teloseq_raw else ""

        yaml_kwargs = dict(
            teloseq=teloseq,
            print_only=print_only,
            dry_run=dry_run,
            untracked=untracked,
            bsub_ram=bsub_ram,
            yaml_path=yaml_path,
            workdir=workdir_override,
        )
        ctx = cls.from_yaml(ticket_id, yaml_data, user_config, **yaml_kwargs)
        if detect_owner and not (owner or entry or ctx.dry_run or ctx.workdir.exists()):
            owner = _find_owner(ticket_id, ctx.workdir)
            if owner:
                detect_owner(owner)
                user_config = {**user_config, "username": owner}
                ctx = cls.from_yaml(ticket_id, yaml_data, user_config, **yaml_kwargs)
        forked_from = entry.get("forked_from")
        if forked_from:  # a fork never publishes over its source's release or maps
            ctx = replace(
                ctx,
                assembly_curated_dir=ctx.workdir / "curated" / ctx.assembly_curated_dir.name,
                curated_pretext_maps_nfs=ctx.workdir / "curated" / "pretext_maps",
                forked_from=forked_from,
            )
        return replace(ctx, chromosome_list_files=chr_lists, foreign=bool(owner))


def _find_owner(ticket_id: str, my_workdir: Path) -> str | None:
    """The one other curator with a workdir for this ticket; UsageError if several."""
    owners = sorted(
        p.parent.name.removesuffix("_curation")
        for p in my_workdir.parent.parent.glob(f"*_curation/{my_workdir.name}")
        if p.is_dir()
    )
    if len(owners) > 1:
        raise click.UsageError(
            f"{ticket_id} has workdirs for {', '.join(owners)}; pick one with -U USERNAME."
        )
    return owners[0] if owners else None


def _jira_int(raw: Any) -> int | None:
    """An int from a Jira number or single-select (``{"value": "1"}``) field, else None."""
    if isinstance(raw, dict):
        raw = raw.get("value")
    try:
        return int(float(raw))
    except (TypeError, ValueError):
        return None


def _detect_assembly_type(
    yaml_data: dict[str, Any],
) -> tuple[str, str, str]:
    """
    Detects assembly type from YAML keys.

    Returns:
        (assembly_type, hap1_prefix, hap2_prefix)
    """
    extra = sorted(
        k for k in yaml_data if re.fullmatch(r"hap\d+", str(k)) and k not in ("hap1", "hap2")
    )
    if extra:
        raise UnsupportedAssemblyTypeError(
            f"YAML haplotype keys beyond hap2 ({', '.join(extra)}) are not supported yet — "
            "extra haplotypes come from the HAPn tags painted in PretextView, not the YAML."
        )
    if "hap1" in yaml_data:
        return "hap1", "hap1", "hap2"
    elif "primary" in yaml_data:
        return "primary", "primary", "alternate"
    elif "paternal" in yaml_data or "maternal" in yaml_data:
        # placeholder: paternal/maternal keys are recognised here, but nothing downstream
        # (this function, is_single_hap, the canonical-resolution helpers) has real trio
        # support yet — fail loudly instead of silently mishandling the ticket.
        raise UnsupportedAssemblyTypeError(
            "paternal/maternal assemblies are not supported yet — grit only "
            "handles hap1/hap2 and primary/alternate assembly YAML today."
        )
    else:
        raise ValueError(f"Cannot detect assembly type from YAML keys: {list(yaml_data.keys())}")


def _derive_workdir(
    assembly_draft_dir: Path, username: str, tol_id: str, release_version: int = 1
) -> Path:
    """
    Derives the working directory from the draft assembly path.

    Logic: replace 'assembly/draft' with 'working', append /<username>_curation/<tol_id>/
    (<tol_id>.<v> for release_version >= 2).

    Example:
        .../Dipturus_intermedius/assembly/draft/sDipInt39.1/
        → .../Dipturus_intermedius/working/<username>_curation/sDipInt39/
    """
    draft_str = str(assembly_draft_dir)
    if "assembly/draft" not in draft_str:
        raise ValueError(f"Expected 'assembly/draft' in draft path, got: {assembly_draft_dir}")
    working_base = draft_str.replace("assembly/draft", "working")
    # strip version suffix from tol_id if present (sDipInt39.1 → sDipInt39)
    tol_id_base = tol_id.split(".")[0] if "." in tol_id else tol_id
    if release_version >= 2:
        tol_id_base = f"{tol_id_base}.{release_version}"
    return Path(working_base) / f"{username}_curation" / tol_id_base
