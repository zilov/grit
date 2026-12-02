"""
Tests for CurationContext and build_context().
"""

from pathlib import Path
from types import SimpleNamespace

import click
import pytest

from grit.core.context import (
    CurationContext,
    UnsupportedAssemblyTypeError,
    _derive_workdir,
    _detect_assembly_type,
)
from tests.conftest import TEST_USER_CONFIG, TEST_YAML_HAP1, TEST_YAML_PRIMARY

_NOT_SUPPORTED = "paternal/maternal assemblies are not supported yet"

# --- _detect_assembly_type ---


def test_detect_assembly_type_hap1():
    atype, h1, h2 = _detect_assembly_type({"hap1": "...", "hap2": "..."})
    assert atype == "hap1"
    assert h1 == "hap1"
    assert h2 == "hap2"


def test_detect_assembly_type_primary():
    atype, h1, h2 = _detect_assembly_type({"primary": "..."})
    assert atype == "primary"
    assert h1 == "primary"
    assert h2 == "alternate"


def test_detect_assembly_type_unknown():
    with pytest.raises(ValueError, match="Cannot detect assembly type"):
        _detect_assembly_type({"unknown_key": "..."})


def test_detect_assembly_type_paternal_raises_not_supported():
    """CORR-14: paternal/maternal keys are recognised (not treated as unknown)
    but fail loudly — grit has no working paternal/maternal support yet."""
    with pytest.raises(UnsupportedAssemblyTypeError, match=_NOT_SUPPORTED):
        _detect_assembly_type({"paternal": "...", "maternal": "..."})


def test_detect_assembly_type_maternal_only_raises_not_supported():
    with pytest.raises(UnsupportedAssemblyTypeError, match=_NOT_SUPPORTED):
        _detect_assembly_type({"maternal": "..."})


def test_detect_assembly_type_hap3_key_raises_not_supported():
    """Extra haplotypes come from painted HAPn AGP tags, never from YAML keys."""
    with pytest.raises(UnsupportedAssemblyTypeError, match="hap3"):
        _detect_assembly_type({"hap1": "...", "hap2": "...", "hap3": "..."})


def test_unsupported_assembly_type_error_is_a_click_exception():
    """Must surface to the curator as a clean message + exit 1, not a traceback."""
    assert issubclass(UnsupportedAssemblyTypeError, click.ClickException)


def test_build_context_paternal_maternal_yaml_fails_loudly_not_silently():
    """A trio-style ticket YAML using paternal/maternal keys must fail at context
    build with a clear, actionable error — not a raw KeyError/ValueError traceback,
    and not silent mishandling that lets the ticket proceed."""
    yaml_data = {
        **TEST_YAML_HAP1,
        "paternal": TEST_YAML_HAP1["hap1"],
        "maternal": TEST_YAML_HAP1["hap2"],
    }
    del yaml_data["hap1"]
    del yaml_data["hap2"]

    with pytest.raises(UnsupportedAssemblyTypeError, match=_NOT_SUPPORTED):
        CurationContext.from_yaml("RC-trio", yaml_data, TEST_USER_CONFIG)


# --- _derive_workdir ---


def test_derive_workdir_replaces_draft_with_working():
    draft = Path("/lustre/scratch122/tol/data/3/5/f/9/5/8/Dipturus_intermedius/assembly/draft")
    result = _derive_workdir(draft, "dz11", "sDipInt39")
    assert "working" in str(result)
    assert "assembly/draft" not in str(result)
    assert "dz11_curation" in str(result)
    assert "sDipInt39" in str(result)


def test_derive_workdir_strips_version_from_tol_id():
    draft = Path("/lustre/scratch122/tol/data/3/5/f/Dipturus_intermedius/assembly/draft")
    result = _derive_workdir(draft, "user1", "sDipInt39.1")
    # version suffix .1 should be stripped from tol_id in workdir
    assert result.name == "sDipInt39"


def test_derive_workdir_raises_without_assembly_draft():
    bad_path = Path("/some/other/path/sDipInt39")
    with pytest.raises(ValueError, match="Expected 'assembly/draft'"):
        _derive_workdir(bad_path, "user1", "sDipInt39")


# --- build_context (hap1) ---


def test_build_context_hap1_basic(mock_ctx):
    assert mock_ctx.ticket_id == "RC-1234"
    assert mock_ctx.tol_id == "sDipInt39"
    assert mock_ctx.assembly_type == "hap1"
    assert mock_ctx.hap1_prefix == "hap1"
    assert mock_ctx.hap2_prefix == "hap2"
    assert mock_ctx.combine_for_curation is True
    assert mock_ctx.read_type == "hifi"


def test_build_context_workdir_contains_username(mock_ctx):
    assert "testuser_curation" in str(mock_ctx.workdir)


def test_build_context_workdir_derived_from_draft(mock_ctx):
    assert "working/testuser_curation/sDipInt39" in str(mock_ctx.workdir)
    assert "assembly/draft" not in str(mock_ctx.workdir)


def test_build_context_versioned_tol_id(mock_ctx):
    assert mock_ctx.tol_id_versioned == "sDipInt39.1"


def test_build_context_nfs_paths(mock_ctx):
    assert mock_ctx.pretext_maps_nfs == Path("/nfs/treeoflife-01/teams/grit/data/pretext_maps")


def test_build_context_no_teloseq_by_default(mock_ctx):
    assert mock_ctx.teloseq == ""


def test_build_context_bsub_ram_defaults_to_none(mock_ctx):
    assert mock_ctx.bsub_ram is None


def test_build_context_bsub_ram_override():
    ctx = CurationContext.from_ticket(
        "RC-1234", TEST_USER_CONFIG, yaml_override=TEST_YAML_PRIMARY, bsub_ram=64000
    )
    assert ctx.bsub_ram == 64000


# --- build_context (primary) ---


# --- read_type (CORR-16) ---


def test_build_context_read_type_defaults_to_hifi_when_pacbio_read_type_missing():
    """No pacbio_read_type key in the YAML — read_type still defaults to hifi."""
    yaml_data = {k: v for k, v in TEST_YAML_HAP1.items() if k != "pacbio_read_type"}
    ctx = CurationContext.from_yaml("RC-1234", yaml_data, TEST_USER_CONFIG)
    assert ctx.read_type == "hifi"


def test_build_context_read_type_respects_non_hifi_pacbio_read_type():
    """The YAML's pacbio_read_type field must actually take effect, not be
    collapsed to 'hifi' regardless of its value (CORR-16)."""
    yaml_data = {**TEST_YAML_HAP1, "pacbio_read_type": "clr"}
    ctx = CurationContext.from_yaml("RC-1234", yaml_data, TEST_USER_CONFIG)
    assert ctx.read_type == "clr"


def test_build_context_primary_type(mock_ctx_primary):
    assert mock_ctx_primary.assembly_type == "primary"
    assert mock_ctx_primary.hap1_prefix == "primary"
    assert mock_ctx_primary.hap2_prefix == "alternate"
    assert mock_ctx_primary.combine_for_curation is False


def test_build_context_primary_tol_id(mock_ctx_primary):
    assert mock_ctx_primary.tol_id == "ilHelSara1"


# --- build_context with teloseq ---


def test_build_context_with_teloseq():
    yaml_with_telo = {**TEST_YAML_PRIMARY, "teloseq": "TTAGG"}
    # teloseq is passed via yaml_override — but in build_context it comes from a Jira field
    # verify that with yaml_override teloseq is empty (Jira is not accessible)
    ctx = CurationContext.from_ticket("RC-0001", TEST_USER_CONFIG, yaml_override=yaml_with_telo)
    assert ctx.teloseq == ""  # teloseq is read from Jira customfield, not from YAML


# --- real YAML fixtures ---


def test_real_hap1_assembly_draft_dir_has_version(real_ctx_hap1_hap2):
    """assembly_draft_dir must be the versioned subdir, not the parent of it."""
    ctx = real_ctx_hap1_hap2
    assert ctx.assembly_draft_dir.name == "uoEpiScra1.20241115"


def test_real_hap1_assembly_draft_dir_ends_with_draft_subdir(real_ctx_hap1_hap2):
    ctx = real_ctx_hap1_hap2
    assert "assembly/draft/uoEpiScra1.20241115" in str(ctx.assembly_draft_dir)


def test_real_hap1_curated_dir(real_ctx_hap1_hap2):
    ctx = real_ctx_hap1_hap2
    assert str(ctx.assembly_curated_dir).endswith("assembly/curated/uoEpiScra1.1")
    assert "assembly/draft" not in str(ctx.assembly_curated_dir)
    assert "20241115" not in str(ctx.assembly_curated_dir)


def test_real_hap1_assembly_type(real_ctx_hap1_hap2):
    ctx = real_ctx_hap1_hap2
    assert ctx.assembly_type == "hap1"
    assert ctx.tol_id == "uoEpiScra1"
    assert ctx.combine_for_curation is True


def test_real_hap1_workdir(real_ctx_hap1_hap2):
    ctx = real_ctx_hap1_hap2
    assert "working/testuser_curation/uoEpiScra1" in str(ctx.workdir)
    assert "assembly/draft" not in str(ctx.workdir)


def test_real_primary_assembly_draft_dir_has_version(real_ctx_primary):
    ctx = real_ctx_primary
    assert ctx.assembly_draft_dir.name == "xbLimHian1.20240425"


def test_real_primary_assembly_type(real_ctx_primary):
    ctx = real_ctx_primary
    assert ctx.assembly_type == "primary"
    assert ctx.tol_id == "xbLimHian1"
    assert ctx.combine_for_curation is False


def test_real_primary_curated_dir(real_ctx_primary):
    ctx = real_ctx_primary
    assert str(ctx.assembly_curated_dir).endswith("assembly/curated/xbLimHian1.1")
    assert "20240425" not in str(ctx.assembly_curated_dir)


# --- dry_run isolation ---


def test_dry_run_flag_threads_through_to_context():
    ctx = CurationContext.from_ticket(
        "RC-1234", TEST_USER_CONFIG, yaml_override=TEST_YAML_HAP1, dry_run=True
    )
    assert ctx.dry_run is True


def test_dry_run_defaults_to_false(mock_ctx):
    assert mock_ctx.dry_run is False


def test_dry_run_workdir_isolated_from_real_workdir(tmp_path, monkeypatch):
    """A dry_run=True context's workdir/tracker registry must live under
    dry_run_root(), never under the real derived workdir or ~/.grit."""
    monkeypatch.setattr("grit.core.registry.dry_run_root", lambda: tmp_path)

    real_ctx = CurationContext.from_ticket(
        "RC-1234", TEST_USER_CONFIG, yaml_override=TEST_YAML_HAP1, dry_run=False
    )
    dry_ctx = CurationContext.from_ticket(
        "RC-1234", TEST_USER_CONFIG, yaml_override=TEST_YAML_HAP1, dry_run=True
    )

    assert dry_ctx.workdir != real_ctx.workdir
    assert tmp_path in dry_ctx.workdir.parents or dry_ctx.workdir == tmp_path
    assert "assembly/draft" not in str(real_ctx.workdir)

    # tracker's underlying registry points at the monkeypatched dry_run_root, not ~/.grit
    assert dry_ctx.tracker._registry.dir == tmp_path
    assert dry_ctx.tracker.workdir == dry_ctx.workdir


def test_print_only_takes_precedence_over_dry_run(tmp_path, monkeypatch):
    """If both --print-only and --dry-run are set, --print-only wins: dry_run
    resolves to False so no step fakes outputs, but paths stay in the sandbox so
    the printed commands resolve against the sandbox's state."""
    monkeypatch.setattr("grit.core.registry.dry_run_root", lambda: tmp_path)

    ctx = CurationContext.from_ticket(
        "RC-1234",
        TEST_USER_CONFIG,
        yaml_override=TEST_YAML_HAP1,
        print_only=True,
        dry_run=True,
    )

    assert ctx.dry_run is False
    assert ctx.print_only is True
    assert tmp_path in ctx.workdir.parents
    assert ctx.tracker._registry.dir == tmp_path


def test_dry_run_isolates_every_writable_path(tmp_path, monkeypatch):
    """Regression guard: every real-filesystem path a dry-run context computes
    must live under the monkeypatched dry_run_root(), not the real derived
    location — not just workdir. Catches future fields with the same bug as
    assembly_curated_dir (constructed straight from the real YAML draft path,
    with no dry_run isolation) before they cause data loss."""
    monkeypatch.setattr("grit.core.registry.dry_run_root", lambda: tmp_path)

    ctx = CurationContext.from_yaml("RC-1234", TEST_YAML_HAP1, TEST_USER_CONFIG, dry_run=True)

    assert tmp_path in ctx.workdir.parents or ctx.workdir == tmp_path
    assert tmp_path in ctx.assembly_curated_dir.parents or ctx.assembly_curated_dir == tmp_path
    assert ctx.assembly_curated_dir != ctx.workdir
    assert "assembly/curated" not in str(ctx.assembly_curated_dir)


def test_dry_run_workdir_is_keyed_by_ticket_id_not_tol_id(tmp_path, monkeypatch):
    """Two dry-run tickets sharing a YAML fixture (hence the same tol_id) must
    get independent sandboxes — a real curator never runs two tickets for the
    same tol_id at once, but a developer testing two different --dry-run
    pipeline orderings against the same species fixture does exactly that."""
    monkeypatch.setattr("grit.core.registry.dry_run_root", lambda: tmp_path)

    ctx_a = CurationContext.from_yaml("scenario-a", TEST_YAML_HAP1, TEST_USER_CONFIG, dry_run=True)
    ctx_b = CurationContext.from_yaml("scenario-b", TEST_YAML_HAP1, TEST_USER_CONFIG, dry_run=True)

    assert ctx_a.tol_id == ctx_b.tol_id  # same species/YAML fixture
    assert ctx_a.workdir != ctx_b.workdir
    assert ctx_a.workdir == tmp_path / "scenario-a"
    assert ctx_a.assembly_curated_dir != ctx_b.assembly_curated_dir


# --- release_version from Jira ---


class _FakeJiraIssue:
    release_version = "2"

    def __init__(self, ticket_id):
        self.yaml = dict(TEST_YAML_HAP1)
        self.issue_json = {"fields": {}}

    def get_custom_field(self, name):
        return None

    def get_release_version(self):
        return str(int(self.release_version))


def test_derive_workdir_v2_gets_version_suffix():
    draft = Path("/lustre/scratch122/tol/data/3/5/f/Dipturus_intermedius/assembly/draft")
    assert _derive_workdir(draft, "user1", "sDipInt39.1", 2).name == "sDipInt39.2"
    assert _derive_workdir(draft, "user1", "sDipInt39.1", 1).name == "sDipInt39"


def test_from_ticket_takes_release_version_from_jira():
    module = SimpleNamespace(GritJiraIssue=_FakeJiraIssue)
    ctx = CurationContext.from_ticket("RC-0002", TEST_USER_CONFIG, gritjiraissue_module=module)
    assert ctx.release_version == 2
    assert ctx.assembly_curated_dir.name == "sDipInt39.2"
    assert ctx.workdir.name == "sDipInt39.2"


def test_from_ticket_empty_jira_release_version_falls_back(caplog):
    class _NoVersion(_FakeJiraIssue):
        release_version = None

    module = SimpleNamespace(GritJiraIssue=_NoVersion)
    ctx = CurationContext.from_ticket("RC-0002", TEST_USER_CONFIG, gritjiraissue_module=module)
    assert ctx.release_version == 1
    assert ctx.workdir.name == "sDipInt39"
    assert "release_version" in caplog.text


@pytest.mark.parametrize("raw, expected", [({"value": "1"}, 1), (2.0, 2), (None, None)])
def test_from_ticket_reads_chromosome_list_files(raw, expected):
    class _WithChrLists(_FakeJiraIssue):
        def __init__(self, ticket_id):
            super().__init__(ticket_id)
            self.issue_json = {"fields": {"customfield_13210": raw}}

    module = SimpleNamespace(GritJiraIssue=_WithChrLists)
    ctx = CurationContext.from_ticket("RC-0002", TEST_USER_CONFIG, gritjiraissue_module=module)
    assert ctx.chromosome_list_files == expected
