"""`grit setup --workdir PATH`: a ticket set up in a folder of the curator's choice."""

from pathlib import Path
from unittest.mock import patch

import click
import pytest
import yaml
from click.testing import CliRunner

from grit.core.click_cli import cli
from grit.core.context import CurationContext
from grit.core.registry import RegistryManager
from grit.steps.pre_curation import setup as setup_mod
from grit.steps.pre_curation.setup import _check_workdir_override, run_setup
from tests.conftest import TEST_USER_CONFIG, TEST_YAML_HAP1, plain, steps_of
from tests.test_jira_cache import _jira

DERIVED = CurationContext.from_yaml("RC-1", TEST_YAML_HAP1, TEST_USER_CONFIG).workdir


@pytest.fixture
def reg(tmp_path, monkeypatch):
    monkeypatch.setattr("grit.core.registry._DEFAULT_DIR", tmp_path / "reg")
    monkeypatch.setattr(setup_mod, "_NODE_LOCAL", Path("/node-local"))
    return RegistryManager()


@pytest.fixture(autouse=True)
def lustre(monkeypatch):
    """Every path is on lustre unless a test sets its own mounts."""
    monkeypatch.setattr(setup_mod, "_mounts", lambda: [("/", "lustre")])


@pytest.fixture
def cli_files(tmp_path):
    config = tmp_path / "config.yaml"
    config.write_text(yaml.safe_dump(TEST_USER_CONFIG))
    ticket_yaml = tmp_path / "RC-1.yaml"
    ticket_yaml.write_text(yaml.safe_dump(TEST_YAML_HAP1))
    return ["--config", str(config), "--yaml", str(ticket_yaml)]


# --- context -----------------------------------------------------------------


def test_from_yaml_uses_given_workdir_without_deriving(tmp_path, monkeypatch):
    monkeypatch.setattr("grit.core.context._derive_workdir", lambda *a: pytest.fail("derived"))
    ctx = CurationContext.from_yaml("RC-1", TEST_YAML_HAP1, TEST_USER_CONFIG, workdir=tmp_path)
    assert ctx.workdir == tmp_path
    assert ctx.assembly_curated_dir.name == "sDipInt39.1"


def test_from_ticket_uses_stored_workdir_only_with_marker(tmp_path, reg):
    wd = tmp_path / "train"
    reg.add_ticket("RC-1", "sDipInt39", "", wd, workdir_override=True)
    reg.add_ticket("RC-2", "sDipInt39", "", tmp_path / "stale")
    y = TEST_YAML_HAP1

    assert CurationContext.from_ticket("RC-1", TEST_USER_CONFIG, yaml_override=y).workdir == wd
    assert CurationContext.from_ticket("RC-2", TEST_USER_CONFIG, yaml_override=y).workdir == DERIVED
    other = tmp_path / "other"
    assert (
        CurationContext.from_ticket(
            "RC-1", TEST_USER_CONFIG, yaml_override=y, workdir_override=other
        ).workdir
        == other
    )


def test_from_ticket_stored_workdir_on_jira_and_cached_paths(tmp_path, reg):
    wd = tmp_path / "train"
    reg.add_ticket("RC-1", "sDipInt39", "", wd, workdir_override=True)
    yaml_path = tmp_path / "ticket.yaml"
    yaml_path.write_text(yaml.safe_dump(TEST_YAML_HAP1))
    calls = []
    jira = _jira(yaml_path, calls)

    fresh = CurationContext.from_ticket("RC-1", TEST_USER_CONFIG, gritjiraissue_module=jira)
    cached = CurationContext.from_ticket("RC-1", TEST_USER_CONFIG, gritjiraissue_module=jira)
    refreshed = CurationContext.from_ticket(
        "RC-1", TEST_USER_CONFIG, gritjiraissue_module=jira, refresh_jira=True
    )
    assert calls == ["RC-1", "RC-1"]
    assert fresh.workdir == cached.workdir == refreshed.workdir == wd


def test_from_ticket_dry_run_ignores_override(tmp_path, monkeypatch):
    monkeypatch.setattr("grit.core.registry.dry_run_root", lambda: tmp_path / "dry")
    ctx = CurationContext.from_ticket(
        "RC-1",
        TEST_USER_CONFIG,
        yaml_override=TEST_YAML_HAP1,
        dry_run=True,
        workdir_override=tmp_path / "x",
    )
    assert ctx.workdir == tmp_path / "dry" / "RC-1"


# --- validation --------------------------------------------------------------


def test_check_relative_path_made_absolute(tmp_path, reg, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert _check_workdir_override(reg, "RC-1", Path("new")) == tmp_path / "new"


@pytest.mark.parametrize("non_empty", [False, True])
def test_check_existing_path_refused(tmp_path, reg, non_empty):
    wd = tmp_path / "wd"
    wd.mkdir()
    if non_empty:
        (wd / "original.fa").write_text(">x\n")
    with pytest.raises(click.UsageError, match="must be a new folder"):
        _check_workdir_override(reg, "RC-1", wd)


def test_check_node_local_refused(reg):
    with pytest.raises(click.UsageError, match="node-local"):
        _check_workdir_override(reg, "RC-1", Path("/node-local/me/wd"))


@pytest.mark.parametrize(
    "wd, ok",
    [("/lustre/x/wd", True), ("/lustre2/wd", False), ("/nfs/a b/wd", True), ("/nfs/wd", False)],
)
def test_check_refuses_non_lustre_longest_mount_wins(reg, monkeypatch, wd, ok):
    mounts = [("/", "ext4"), ("/lustre", "lustre"), ("/nfs", "nfs"), ("/nfs/a b", "lustre")]
    monkeypatch.setattr(setup_mod, "_mounts", lambda: mounts)
    if ok:
        assert _check_workdir_override(reg, "RC-1", Path(wd)) == Path(wd)
    else:
        with pytest.raises(click.UsageError, match="must be on lustre"):
            _check_workdir_override(reg, "RC-1", Path(wd))
    assert _check_workdir_override(reg, "RC-1", Path(wd), dry_run=True) == Path(wd)


def test_mounts_decodes_octal_escapes(monkeypatch):
    monkeypatch.undo()
    with patch.object(Path, "read_text", return_value="srv:/x /a\\040b nfs rw 0 0\n"):
        assert setup_mod._mounts() == [("/a b", "nfs")]


def test_check_inside_another_tickets_workdir_refused(tmp_path, reg):
    reg.add_ticket("RC-9", "x", "", tmp_path / "other")
    with pytest.raises(click.UsageError, match="inside RC-9"):
        _check_workdir_override(reg, "RC-1", tmp_path / "other" / "nested")


def test_check_registered_ticket_same_path_ok_other_path_refused(tmp_path, reg):
    wd = tmp_path / "wd"
    wd.mkdir()
    reg.add_ticket("RC-1", "x", "", wd, workdir_override=True)
    assert _check_workdir_override(reg, "RC-1", wd) == wd
    with pytest.raises(click.UsageError, match="grit remove -t RC-1"):
        _check_workdir_override(reg, "RC-1", tmp_path / "elsewhere")


def test_check_dry_run_ignores_the_tickets_own_sandbox_entry(tmp_path, reg):
    reg.add_ticket("RC-1", "x", "", tmp_path / "sandbox" / "RC-1")
    assert _check_workdir_override(reg, "RC-1", tmp_path / "wd", dry_run=True) == tmp_path / "wd"


# --- registry marker / re-run ------------------------------------------------


def test_add_ticket_marker_only_for_override_and_kept_on_rerun(tmp_path, reg):
    reg.add_ticket("RC-1", "x", "", tmp_path / "a")
    assert "workdir_override" not in reg.find_ticket("RC-1")
    reg.add_ticket("RC-2", "x", "", tmp_path / "b", workdir_override=True)
    reg.add_ticket("RC-2", "x", "", tmp_path / "b")
    assert reg.find_ticket("RC-2")["workdir_override"] is True


@patch("grit.steps.pre_curation.setup.print_pretext_scp_commands")
@patch("grit.steps.pre_curation.setup.setup_curation")
def test_step_after_setup_workdir_records_into_ticket(_setup, _scp, tmp_path, reg):
    wd = tmp_path / "train"
    ctx = CurationContext.from_ticket(
        "RC-1", TEST_USER_CONFIG, yaml_override=TEST_YAML_HAP1, workdir_override=wd
    )
    run_setup(ctx, workdir_override=wd)
    assert reg.find_ticket("RC-1")["workdir_override"] is True

    rerun = CurationContext.from_ticket("RC-1", TEST_USER_CONFIG, yaml_override=TEST_YAML_HAP1)
    assert rerun.workdir == wd
    run_dir = rerun.tracker.start("pretext_to_asm", "RC-1", "sDipInt39")
    rerun.tracker.finish("pretext_to_asm", run_dir, "success")
    assert [s["step"] for s in steps_of(wd, "pretext_to_asm")] == ["pretext_to_asm"] * 2

    run_setup(rerun)  # re-run without --workdir keeps the marker
    assert reg.find_ticket("RC-1")["workdir_override"] is True


@patch("grit.steps.pre_curation.setup.print_pretext_scp_commands")
@patch("grit.steps.pre_curation.setup.setup_curation")
def test_rerun_setup_of_derived_ticket_stays_derived(_setup, _scp, reg):
    ctx = CurationContext.from_ticket("RC-1", TEST_USER_CONFIG, yaml_override=TEST_YAML_HAP1)
    run_setup(ctx)
    again = CurationContext.from_ticket("RC-1", TEST_USER_CONFIG, yaml_override=TEST_YAML_HAP1)
    assert again.workdir == DERIVED
    assert "workdir_override" not in reg.find_ticket("RC-1")


# --- CLI modes ---------------------------------------------------------------


def test_cli_rerun_with_different_workdir_refused(tmp_path, reg, cli_files):
    reg.add_ticket("RC-1", "x", "", tmp_path / "old", workdir_override=True)
    result = CliRunner().invoke(
        cli, [*cli_files, "setup", "-t", "RC-1", "--workdir", str(tmp_path / "new")]
    )
    assert result.exit_code != 0
    assert "grit remove -t RC-1" in plain(result.output)


def test_cli_print_only_writes_nothing(tmp_path, reg, cli_files):
    wd = tmp_path / "train"
    result = CliRunner().invoke(
        cli, [*cli_files, "--print-only", "setup", "-t", "RC-1", "--workdir", str(wd)]
    )
    assert result.exit_code == 0, result.output
    assert f"mkdir -p {wd}" in plain(result.output)
    assert not wd.exists()
    assert reg.find_ticket("RC-1") is None


def test_cli_dry_run_validates_and_uses_sandbox(tmp_path, reg, cli_files, monkeypatch):
    dry = tmp_path / "dry"
    monkeypatch.setattr("grit.core.registry.dry_run_root", lambda: dry)
    wd = tmp_path / "train"
    args = [*cli_files, "--dry-run", "setup", "-t", "RC-1", "--workdir"]

    result = CliRunner().invoke(cli, [*args, str(wd)])
    assert result.exit_code == 0, result.output
    assert f"would create workdir → {wd}" in plain(result.output)
    assert not wd.exists()
    entry = RegistryManager(registry_dir=dry).find_ticket("RC-1")
    assert entry["workdir"] == str(dry / "RC-1") and "workdir_override" not in entry

    wd.mkdir()
    result = CliRunner().invoke(cli, [*args, str(wd)])
    assert result.exit_code != 0 and "must be a new folder" in plain(result.output)


# --- status ------------------------------------------------------------------


def test_status_curated_dir_fallback_uses_context(tmp_path, reg):
    wd = tmp_path / "train"
    wd.mkdir()
    reg.add_ticket("RC-1", "sDipInt39", "", wd, workdir_override=True)
    from grit.core.status import show_ticket_history

    with patch("grit.core.status.print_curation_results") as results:
        show_ticket_history(reg, "RC-1", TEST_USER_CONFIG, yaml_override=TEST_YAML_HAP1)
    expected = CurationContext.from_yaml("RC-1", TEST_YAML_HAP1, TEST_USER_CONFIG)
    assert results.call_args.kwargs["curated_dir"] == expected.assembly_curated_dir
