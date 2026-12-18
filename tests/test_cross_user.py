"""Working on a colleague's ticket: `--user/-U` (TODO 65)."""

import getpass
import os
from pathlib import Path

import click
import pytest
import yaml
from click.testing import CliRunner

from grit.core.click_cli import cli
from grit.core.context import CurationContext
from grit.core.registry import RegistryManager
from grit.core.run_tracker import RunTracker, run_id
from grit.utils.helpers import _submit_bsub, write_fake_outputs
from tests.conftest import TEST_USER_CONFIG, TEST_YAML_HAP1, plain, seed_step, steps_of

ME = getpass.getuser()


@pytest.fixture
def alice(tmp_path):
    """Config, YAML and alice's derived workdir for RC-9 under tmp_path."""
    draft = tmp_path / "sp" / "assembly" / "draft" / "sDipInt39.1"
    data = {
        **TEST_YAML_HAP1,
        "hap1": str(draft / "sDipInt39.1.hap1.fa.gz"),
        "hap2": str(draft / "sDipInt39.1.hap2.fa.gz"),
    }
    (tmp_path / "RC-9.yaml").write_text(yaml.safe_dump(data))
    (tmp_path / "cfg.yaml").write_text(yaml.safe_dump(TEST_USER_CONFIG))
    workdir = tmp_path / "sp" / "working" / "alice_curation" / "sDipInt39"
    workdir.mkdir(parents=True)
    return tmp_path, data, workdir


def _grit(tmp_path, *args):
    base = ["--config", str(tmp_path / "cfg.yaml"), "--yaml", str(tmp_path / "RC-9.yaml")]
    return CliRunner().invoke(cli, [*base, *args])


def test_owner_gives_their_workdir_and_skips_the_registry(alice):
    _, data, workdir = alice
    RegistryManager().add_ticket("RC-9", "sDipInt39", "sp", workdir.parent / "mine")
    RegistryManager().cache_jira("RC-9", {"yaml_path": "/nope", "release_version": 1})

    ctx = CurationContext.from_ticket("RC-9", TEST_USER_CONFIG, yaml_override=data, owner="alice")

    assert ctx.workdir == workdir
    assert ctx.username == "alice"
    assert ctx.foreign


def test_status_user_is_read_only(alice, monkeypatch):
    tmp_path, _, workdir = alice
    run_dir = workdir / "qv" / "r1"
    seed_step(workdir, {"step": "qv", "status": "started", "run_dir": str(run_dir), "user": "bob"})
    seed_step(workdir, {"step": "qv", "status": "started", "run_dir": str(run_dir), "job_id": "5"})
    runs = (workdir / ".grit" / "runs.jsonl").read_bytes()

    def no_bjobs(_):
        raise AssertionError("bjobs asked")

    monkeypatch.setattr("grit.utils.helpers._check_bjobs", no_bjobs)
    result = _grit(tmp_path, "status", "-t", "RC-9", "-U", "alice")

    assert result.exit_code == 0, result.output
    assert "By" in plain(result.output) and "bob" in result.output
    assert (workdir / ".grit" / "runs.jsonl").read_bytes() == runs
    assert not RegistryManager().registry_path.exists()


def test_by_column_only_with_a_foreign_record(alice):
    tmp_path, _, workdir = alice
    seed_step(workdir, {"step": "qv", "status": "success", "run_dir": "r", "user": "alice"})
    result = _grit(tmp_path, "status", "-t", "RC-9", "-U", "alice")
    assert result.exit_code == 0, result.output
    assert " By " not in plain(result.output)


def test_status_user_needs_a_ticket(alice):
    assert _grit(alice[0], "status", "-U", "alice").exit_code == 2


def test_pending_jobs_skip_another_users_job(tmp_path):
    seed_step(tmp_path, {"step": "qv", "status": "started", "run_dir": "a", "job_id": "1"})
    seed_step(
        tmp_path,
        {"step": "qv", "status": "started", "run_dir": "b", "job_id": "2", "user": "bob"},
    )
    seed_step(
        tmp_path, {"step": "qv", "status": "started", "run_dir": "c", "job_id": "3", "user": ME}
    )
    assert [r["job_id"] for r in RunTracker(tmp_path).pending_jobs()] == ["1", "3"]


@pytest.mark.parametrize(("mask", "prefixed"), [(0o002, True), (0o022, False)])
def test_bsub_job_keeps_a_group_writable_umask(monkeypatch, mask, prefixed):
    os.umask(mask)
    sent = []
    monkeypatch.setattr(
        "grit.utils.helpers._run", lambda cmd, *_: sent.append(cmd) or "Job <7> is submitted"
    )
    _submit_bsub("run.sh", "-q normal")
    assert ('"umask 002 && run.sh"' in sent[0]) is prefixed


@pytest.mark.parametrize(
    "args",
    [
        ["--dry-run", "qv", "-t", "RC-9", "-U", "alice"],
        ["setup", "-t", "RC-9", "-U", "alice"],
        ["done", "-t", "RC-9", "-U", "alice"],
        ["remove", "-t", "RC-9", "-U", "alice"],
        ["--dry-run", "status", "-t", "RC-9", "-U", "alice"],
    ],
)
def test_user_refused(alice, args):
    result = _grit(alice[0], *args)
    assert result.exit_code == 2, result.output
    assert not RegistryManager().registry_path.exists()


def test_step_with_user_tracks_in_their_workdir(alice):
    tmp_path, _, workdir = alice
    result = _grit(tmp_path, "--print-only", "qv", "-t", "RC-9", "-U", "alice")
    assert result.exit_code == 0, result.output
    assert str(workdir) in plain(result.output)
    assert not RegistryManager().registry_path.exists()


def test_my_epilogue_finishes_a_run_on_their_workdir(alice):
    _, data, workdir = alice
    ctx = CurationContext.from_ticket("RC-9", TEST_USER_CONFIG, yaml_override=data, owner="alice")
    run_dir = ctx.tracker.start("rename_and_orient", "RC-9", ctx.tol_id)
    written = write_fake_outputs("rename_and_orient", run_dir, ctx.tol_id)

    result = CliRunner().invoke(
        cli,
        ["_state-update", "--workdir", str(workdir), "--step", "rename_and_orient"]
        + ["--run-dir", str(run_dir), "--status", "success"],
    )

    assert result.exit_code == 0, result.output
    last = steps_of(workdir, "rename_and_orient")[-1]
    assert (last["status"], last["outputs"], last["user"]) == ("success", written, ME)


# --- grit fork (phase 3) ---------------------------------------------------


@pytest.fixture
def forked(alice, monkeypatch):
    """alice's RC-9 with one pretext_to_asm run, forked into tmp_path/fork."""
    from grit.steps.pre_curation import setup as setup_mod

    monkeypatch.setattr(setup_mod, "_mounts", lambda: [("/", "lustre")])
    monkeypatch.setattr(setup_mod, "_NODE_LOCAL", Path("/node-local"))
    tmp_path, data, workdir = alice
    her_run = workdir / "pretext_to_asm" / "r1"
    her_run.mkdir(parents=True)
    (her_run / "her.fa").write_text(">a\nA\n")
    seed_step(
        workdir,
        {
            "step": "pretext_to_asm",
            "status": "success",
            "run_dir": str(her_run),
            "outputs": {"hap1_fa": str(her_run / "her.fa")},
            "user": "alice",
        },
    )
    fork = tmp_path / "fork"
    result = _grit(tmp_path, "fork", "-t", "RC-9", "-U", "alice", "--workdir", str(fork))
    assert result.exit_code == 0, result.output
    return data, workdir, fork, her_run


def _fork_ctx(data):
    return CurationContext.from_ticket("RC-9", TEST_USER_CONFIG, yaml_override=data)


def test_fork_copies_history_and_registers_a_workdir_override(forked):
    _, workdir, fork, _ = forked
    assert steps_of(fork) == steps_of(workdir)
    entry = RegistryManager().find_ticket("RC-9")
    assert (entry["workdir"], entry["workdir_override"], entry["forked_from"]) == (
        str(fork),
        True,
        "alice",
    )


def test_fork_resolves_to_her_files_until_a_run_of_mine(forked):
    from grit.utils.helpers import find_canonical_fa

    data, workdir, fork, her_run = forked
    her_runs = (workdir / ".grit" / "runs.jsonl").read_bytes()
    ctx = _fork_ctx(data)
    assert ctx.workdir == fork
    assert find_canonical_fa(ctx, "hap1") == her_run / "her.fa"

    run_dir = ctx.tracker.start("pretext_to_asm", "RC-9", ctx.tol_id)
    (run_dir / "mine.fa").write_text(">b\nC\n")
    ctx.tracker.finish(
        "pretext_to_asm", run_dir, "success", outputs={"hap1_fa": str(run_dir / "mine.fa")}
    )

    assert find_canonical_fa(_fork_ctx(data), "hap1") == run_dir / "mine.fa"
    hers = CurationContext.from_ticket("RC-9", TEST_USER_CONFIG, yaml_override=data, owner="alice")
    assert find_canonical_fa(hers, "hap1") == her_run / "her.fa"
    assert (workdir / ".grit" / "runs.jsonl").read_bytes() == her_runs


def test_fork_publishes_into_its_own_workdir(forked):
    ctx = _fork_ctx(forked[0])
    assert ctx.assembly_curated_dir == forked[2] / "curated" / "sDipInt39.1"
    assert ctx.curated_pretext_maps_nfs.is_relative_to(forked[2])


def test_fork_refuses_pp(forked):
    from grit.steps.post_curation.post_processing import run_post_processing

    with pytest.raises(click.UsageError, match="fork of alice"):
        run_post_processing(_fork_ctx(forked[0]))


def test_fork_refuses_a_ticket_already_mine(forked):
    tmp_path = forked[2].parent
    result = _grit(tmp_path, "fork", "-t", "RC-9", "-U", "alice", "--workdir", str(tmp_path / "f2"))
    assert result.exit_code == 2
    assert "already in your registry" in result.output


# --- owner detection without -U (TODO 69) ---


def test_status_finds_the_owner_without_user(alice):
    tmp_path, _, workdir = alice
    seed_step(workdir, {"step": "qv", "status": "success", "run_dir": "r", "user": "alice"})
    result = _grit(tmp_path, "status", "-t", "RC-9")
    assert result.exit_code == 0, result.output
    assert "alice_curation" in plain(result.output)
    assert "not found in registry" not in result.output
    assert not (RegistryManager().find_ticket("RC-9"))


def test_two_owners_are_ambiguous(alice):
    tmp_path, _, workdir = alice
    (workdir.parent.parent / "bob_curation" / workdir.name).mkdir(parents=True)
    result = _grit(tmp_path, "status", "-t", "RC-9")
    assert result.exit_code == 2
    assert "alice, bob" in result.output


def _untrack(alice, monkeypatch, interactive, answer=""):
    tmp_path, _, workdir = alice
    run_dir = str(workdir / "qv" / "r1")
    seed_step(workdir, {"step": "qv", "status": "success", "run_dir": run_dir, "user": "alice"})
    monkeypatch.setattr("grit.core.click_cli._interactive", lambda: interactive)
    mask = os.umask(0o022)
    try:
        base = ["--config", str(tmp_path / "cfg.yaml"), "--yaml", str(tmp_path / "RC-9.yaml")]
        result = CliRunner().invoke(
            cli, [*base, "untrack", "-t", "RC-9", "-r", run_id(run_dir)], input=answer
        )
    finally:
        os.umask(mask)
    return result, RunTracker(workdir).history("qv")[-1]


def test_write_asks_before_touching_their_history(alice, monkeypatch):
    result, last = _untrack(alice, monkeypatch, True, "y\n")
    assert result.exit_code == 0, result.output
    assert last["status"] == "untracked" and last["user"] == ME


@pytest.mark.parametrize(("interactive", "answer"), [(True, "n\n"), (False, "")])
def test_write_refused_without_a_yes(alice, monkeypatch, interactive, answer):
    result, last = _untrack(alice, monkeypatch, interactive, answer)
    assert result.exit_code == 2, result.output
    output = click.unstyle(result.output)
    assert "-U alice" in output or "Not writing" in output
    assert last["status"] == "success"


def test_my_own_ticket_is_never_detected(alice):
    tmp_path, data, workdir = alice
    mine = workdir.parent.parent / f"{ME}_curation" / workdir.name
    RegistryManager().add_ticket("RC-9", "sDipInt39", "sp", mine)
    ctx = CurationContext.from_ticket(
        "RC-9", TEST_USER_CONFIG, yaml_override=data, detect_owner=lambda o: 1 / 0
    )
    assert not ctx.foreign


def test_print_only_step_uses_the_detected_workdir(alice):
    tmp_path, _, workdir = alice
    result = _grit(tmp_path, "--print-only", "qv", "-t", "RC-9")
    assert result.exit_code == 0, result.output
    assert str(workdir) in plain(result.output)
