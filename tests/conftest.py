"""
Test fixtures for grit.

mock_ctx — ready-made CurationContext built from test YAML without accessing Jira/NFS/Lustre.
"""

import os
import re as _re
from pathlib import Path as _Path

import pytest
import yaml as _yaml

from grit.core.context import CurationContext

_ANSI = _re.compile(r"\x1b\[[0-9;]*m")
_BOX = {ord(ch): " " for ch in "\u2502\u256d\u256e\u256f\u2570\u2500"}


@pytest.fixture(autouse=True)
def _wide_console(monkeypatch):
    """Render rich tables at a curator-terminal width, not the 80-col non-tty default."""
    from grit.utils.output import console

    monkeypatch.setattr(console, "width", 120)


@pytest.fixture(autouse=True)
def _umask_022():
    """Run every test under umask 022, so bsub commands don't depend on the runner's umask."""
    old = os.umask(0o022)
    yield
    os.umask(old)


@pytest.fixture(autouse=True)
def _isolated_registry(tmp_path_factory, monkeypatch):
    """Point the default registry at a temp dir, so tests never read the real ~/.grit."""
    monkeypatch.setattr("grit.core.registry._DEFAULT_DIR", tmp_path_factory.mktemp("grit_home"))


@pytest.fixture(autouse=True)
def _busco_lineages(tmp_path_factory, monkeypatch):
    """Point BUSCO at a local lineages dir, so tests never depend on lustre."""
    from grit.steps.optional import busco_curated

    root = tmp_path_factory.mktemp("busco") / "lineages"
    for name in ("insecta_odb10", "mollusca_odb10"):
        (root / name).mkdir(parents=True)
    monkeypatch.setattr(busco_curated, "_BUSCO_LINEAGES", str(root))


def plain(output: str) -> str:
    """CLI output with colour codes and rich's panel decoration removed.

    rich-click paints and boxes error messages whenever it believes the stream
    is a terminal, which it does under CI but not under a plain local pytest
    run — so a literal substring check against result.output passes on a laptop
    and fails in CI. Compare against this instead.
    """
    return " ".join(_ANSI.sub("", output).translate(_BOX).split())


# --- test USER_CONFIG ---
TEST_USER_CONFIG = {
    "username": "testuser",
    "pretext_maps_nfs": "/nfs/treeoflife-01/teams/grit/data/pretext_maps",
    "curated_pretext_maps_nfs": "/nfs/treeoflife-01/teams/grit/data/curated_pretext_maps",
    "farm_host": "farm22",
    "gritjiraissue_path": "/software/grit/lib",
}

# --- test YAML (mimics data from Jira) ---
TEST_YAML_HAP1 = {
    "specimen": "sDipInt39",
    "species": "Dipturus intermedius",
    "hap1": "/lustre/scratch122/tol/data/3/5/f/9/5/8/Dipturus_intermedius/assembly/draft/sDipInt39.1/sDipInt39.1.hap1.decontaminated.fa.gz",  # noqa: E501
    "hap2": "/lustre/scratch122/tol/data/3/5/f/9/5/8/Dipturus_intermedius/assembly/draft/sDipInt39.1/sDipInt39.1.hap2.decontaminated.fa.gz",  # noqa: E501
    "hic_read_dir": "/lustre/scratch122/tol/data/3/5/f/9/5/8/Dipturus_intermedius/genomic_data/sDipInt39/hic-arima2",  # noqa: E501
    "pacbio_read_dir": "/lustre/scratch122/tol/data/3/5/f/9/5/8/Dipturus_intermedius/genomic_data/sDipInt39/pacbio",  # noqa: E501
    "pacbio_read_type": "hifi",
    "ont_read_dir": None,
    "combine_for_curation": True,
    "release_version": 1,
}

TEST_YAML_PRIMARY = {
    "specimen": "ilHelSara1",
    "species": "Heliconius sara",
    "primary": "/lustre/scratch122/tol/data/1/2/a/b/c/d/Heliconius_sara/assembly/draft/ilHelSara1.1/ilHelSara1.1.primary.decontaminated.fa.gz",  # noqa: E501
    "hic_read_dir": "/lustre/scratch122/tol/data/1/2/a/b/c/d/Heliconius_sara/genomic_data/ilHelSara1/hic-arima2",  # noqa: E501
    "pacbio_read_dir": "/lustre/scratch122/tol/data/1/2/a/b/c/d/Heliconius_sara/genomic_data/ilHelSara1/pacbio",  # noqa: E501
    "pacbio_read_type": "hifi",
    "ont_read_dir": None,
    "combine_for_curation": False,
    "release_version": 1,
}


@pytest.fixture
def mock_ctx():
    """CurationContext for a dual-haplotype assembly (hap1/hap2)."""
    ctx = CurationContext.from_ticket("RC-1234", TEST_USER_CONFIG, yaml_override=TEST_YAML_HAP1)
    ctx.tracker = None  # unit tests must not touch the filesystem via tracker
    return ctx


@pytest.fixture
def mock_ctx_primary():
    """CurationContext for a single-haplotype assembly (primary/alternate)."""
    ctx = CurationContext.from_ticket("RC-5678", TEST_USER_CONFIG, yaml_override=TEST_YAML_PRIMARY)
    ctx.tracker = None
    return ctx


# --- real YAML fixtures (loaded from files) ---

_FIXTURES_DIR = _Path(__file__).parent / "fixtures"


@pytest.fixture
def real_ctx_hap1_hap2():
    """CurationContext built from the real uoEpiScra1 hap1/hap2 YAML fixture."""
    with open(_FIXTURES_DIR / "uoEpiScra1_hap1_hap2.yaml") as f:
        yaml_data = _yaml.safe_load(f)
    return CurationContext.from_ticket("RC-real-hap", TEST_USER_CONFIG, yaml_override=yaml_data)


@pytest.fixture
def real_ctx_primary():
    """CurationContext built from the real xbLimHian1 primary YAML fixture."""
    with open(_FIXTURES_DIR / "xbLimHian1_primary.yaml") as f:
        yaml_data = _yaml.safe_load(f)
    return CurationContext.from_ticket("RC-real-primary", TEST_USER_CONFIG, yaml_override=yaml_data)


@pytest.fixture
def fake_workdir(tmp_path, mock_ctx):
    """
    Populate a tmp_path with a minimal workdir structure for a hap1/hap2 ticket.

    Creates the canonical files that real step runs would produce, so tests for
    context-from-workdir (_extend_from_workdir) and RunTracker can run without
    a server or real data.

    Layout produced:
        tmp_path/
            original.fa                                 (setup output)
            sDipInt39.1.hap1.hr.pretext                 (copy_pretext_maps output)
            reference/
                GCA_000001.fa                           (find_reference output)
            sex_matcher/
                Best_match_sDipInt39.txt                (sex_matcher output)
            pretext_to_asm/
                2025-06-02T14_00_00/
                    sDipInt39.1.hap1.curated.fa
                    sDipInt39.1.curated.agp
            hic_remapping/
                2025-06-02T15_00_00/
                    sDipInt39.1.hap1.hr.pretext         (remapped map)
            .grit_reg/
                grit_registry.json           (isolated registry, seeded with step history)
    """
    mock_ctx.workdir = tmp_path
    tol_id = mock_ctx.tol_id  # sDipInt39
    tol_id_v = mock_ctx.tol_id_versioned  # sDipInt39.1

    # setup outputs
    (tmp_path / "original.fa").write_text(">seq1\nACGT\n")
    (tmp_path / f"{tol_id_v}.hap1.hr.pretext").write_text("")

    # find_reference output
    ref_dir = tmp_path / "reference"
    ref_dir.mkdir()
    (ref_dir / "GCA_000001.fa").write_text(">ref\nACGT\n")

    # sex_matcher output
    sm_dir = tmp_path / "sex_matcher"
    sm_dir.mkdir()
    (sm_dir / f"Best_match_{tol_id}.txt").write_text("XX\n")

    # pretext_to_asm run dir
    pta_ts = "2025-06-02T14_00_00"
    pta_dir = tmp_path / "pretext_to_asm" / pta_ts
    pta_dir.mkdir(parents=True)
    (pta_dir / f"{tol_id_v}.hap1.curated.fa").write_text(">curated\nACGT\n")
    (pta_dir / f"{tol_id_v}.curated.agp").write_text("")

    # hic_remapping run dir
    hic_ts = "2025-06-02T15_00_00"
    hic_dir = tmp_path / "hic_remapping" / hic_ts
    hic_dir.mkdir(parents=True)
    (hic_dir / f"{tol_id_v}.hap1.hr.pretext").write_text("")

    # Seed step history directly in an isolated registry
    from grit.core.registry import RegistryManager
    from grit.core.run_tracker import RunTracker

    reg = RegistryManager(registry_dir=tmp_path / ".grit_reg")
    reg.add_ticket(mock_ctx.ticket_id, tol_id, "species", tmp_path)
    for step, ts, run_dir in [
        ("setup_curation", "2025-06-02T10_00_00", tmp_path),
        ("pretext_to_asm", pta_ts, pta_dir),
        ("hic_remapping", hic_ts, hic_dir),
    ]:
        seed_step(
            tmp_path,
            {
                "step": step,
                "timestamp": ts,
                "status": "success",
                "ticket_id": mock_ctx.ticket_id,
                "tol_id": tol_id,
                "run_dir": str(run_dir),
            },
        )

    # Attach a tracker pointing to the real tmp_path
    mock_ctx.tracker = RunTracker(tmp_path, registry=reg)

    return tmp_path


def seed_step(workdir: _Path, record: dict) -> None:
    """Append *record* to *workdir*'s step history, as RunTracker does."""
    from grit.core.run_tracker import RUNS_FILE, append_record

    (workdir / ".grit").mkdir(parents=True, exist_ok=True)
    append_record(workdir / ".grit" / RUNS_FILE, record)


def steps_of(workdir: _Path, step: str | None = None) -> list[dict]:
    """Return *workdir*'s step records, optionally only *step*'s."""
    from grit.core.run_tracker import RUNS_FILE, read_records

    records = read_records(workdir / ".grit" / RUNS_FILE)
    return [r for r in records if step is None or r.get("step") == step]
