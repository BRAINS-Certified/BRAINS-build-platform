"""Behaviour added from the first real programme run (parallel packages,
hashed baseline, briefs, batch packaging, rework count, approval to start)."""
import json
import subprocess

import pytest
from click.testing import CliRunner

from build_platform.cli.main import cli


def run(args, root, ok=True):
    res = CliRunner().invoke(cli, [*args, "--root", str(root), "--json"])
    if ok:
        assert res.exit_code == 0, res.output
    return res


def out(res):
    return json.loads(res.output.strip().splitlines()[-1])


@pytest.fixture
def proj(tmp_path):
    for cmd in (["git", "init", "-b", "main"], ["git", "config", "user.email", "t@t.test"],
                ["git", "config", "user.name", "T"], ["git", "config", "commit.gpgsign", "false"]):
        subprocess.run(cmd, cwd=tmp_path, check=True, capture_output=True)
    run(["init", "--name", "P", "--mission", "m", "--stack", "md", "--profile", "saas",
         "--test-command", "", "--phase", "build",
         "--deliverable", "D-1:One:why:it works"], tmp_path)
    (tmp_path / ".gitignore").write_text("*.lock\n")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "seed"], cwd=tmp_path, check=True, capture_output=True)
    return tmp_path


def pkg(root, title, files, **kw):
    args = ["package", "--title", title, "--workstream", "docs", "--deliverable", "D-1",
            "--tier", "2", "--executor", "build-docs-sme", "--spec", "s", "--accept", "a"]
    for f in files:
        args += ["--file", f]
    for k, v in kw.items():
        args += [f"--{k}"] if v is True else [f"--{k}", v]
    return out(run(args, root))["wp_id"]


def test_init_writes_profile_workstreams(proj):
    text = (proj / ".brains-build" / "workstreams.yml").read_text()
    assert "docs" in text and "governance" not in text and "privacy" in text


def test_parallel_packages_do_not_collide(proj):
    a = pkg(proj, "A", ["docs/a.md"])
    b = pkg(proj, "B", ["docs/b.md"])
    run(["dispatch", "--wp", a], proj)
    run(["dispatch", "--wp", b], proj)
    (proj / "docs").mkdir()
    (proj / "docs" / "a.md").write_text("a")
    (proj / "docs" / "b.md").write_text("b")
    res = out(run(["submit", "--wp", a], proj))
    assert res["scope"]["changed"] == ["docs/a.md"]
    assert res["scope"]["other_packages"] == {"docs/b.md": b}


def test_stray_file_still_refused_with_exit_4(proj):
    a = pkg(proj, "A", ["docs/a.md"])
    run(["dispatch", "--wp", a], proj)
    (proj / "stray.txt").write_text("x")
    res = run(["submit", "--wp", a], proj, ok=False)
    assert res.exit_code == 4


def test_folder_and_glob_scope(proj):
    a = pkg(proj, "A", ["docs/debt/", "notes/*.md"])
    run(["dispatch", "--wp", a], proj)
    (proj / "docs" / "debt").mkdir(parents=True)
    (proj / "docs" / "debt" / "x.csv").write_text("1")
    (proj / "notes").mkdir()
    (proj / "notes" / "n.md").write_text("n")
    res = out(run(["submit", "--wp", a], proj))
    assert res["scope"]["outside_scope"] == []
    assert len(res["scope"]["changed"]) == 2


def test_resubmit_reports_the_edited_file_and_brief_carries_findings(proj):
    a = pkg(proj, "A", ["docs/a.md"])
    run(["dispatch", "--wp", a], proj)
    (proj / "docs").mkdir()
    (proj / "docs" / "a.md").write_text("v1")
    run(["submit", "--wp", a], proj)
    run(["gate", "record", "--wp", a, "--gate", "code-review", "--verdict", "fail",
         "--by", "build-code-review-sme", "--finding", "header and rows out of step"], proj)
    run(["transition", "--wp", a, "--to", "defined", "--by", "build-pmo-lead",
         "--reason", "code-review failed"], proj)
    d = out(run(["dispatch", "--wp", a], proj))
    assert d["rework_rounds"] == 1
    brief = (proj / ".brains-build" / "runs" / a / "tier2-brief.md").read_text()
    assert "header and rows out of step" in brief
    (proj / "docs" / "a.md").write_text("v2")
    res = out(run(["submit", "--wp", a], proj))
    assert res["scope"]["changed"] == ["docs/a.md"]
    assert out(run(["gate", "status", "--wp", a], proj))["rework_rounds"] == 1


def test_brief_lists_real_gates_and_standing_facts(proj):
    run(["facts", "add", "Public repos: A11Y, template-repo"], proj)
    a = pkg(proj, "A", ["docs/a.md"], sensitive="infra")
    run(["dispatch", "--wp", a], proj)
    brief = (proj / ".brains-build" / "runs" / a / "tier2-brief.md").read_text()
    assert "code-review, qa, security" in brief
    assert "Public repos: A11Y" in brief
    assert out(run(["govern", "verify"], proj))["ok"]


def test_public_tag_needs_a_person(proj):
    a = pkg(proj, "A", ["docs/a.md"], sensitive="public")
    assert "human-approval" in out(run(["gate", "status", "--wp", a], proj))["required"]


def test_approval_before_start(proj):
    a = pkg(proj, "A", ["docs/a.md"], **{"approve-before-start": True})
    assert run(["dispatch", "--wp", a], proj, ok=False).exit_code == 6
    assert run(["gate", "approve-start", "--wp", a, "--by", "build-pmo-lead"], proj,
               ok=False).exit_code == 2
    run(["gate", "approve-start", "--wp", a, "--by", "user:matthew"], proj)
    run(["dispatch", "--wp", a], proj)


def test_package_validation(proj):
    base = ["package", "--title", "T", "--workstream", "docs", "--tier", "2",
            "--executor", "build-docs-sme", "--spec", "s", "--accept", "a"]
    assert run([*base, "--deliverable", "D-nope"], proj, ok=False).exit_code == 2
    assert run([*base, "--deliverable", "D-1", "--phase", "later"], proj, ok=False).exit_code == 2
    res = out(run([*base, "--deliverable", "D-1", "--workstream", "research",
                   "--executor", "conference"], proj))
    assert res["phase"] == "build" and len(res["warnings"]) == 2
    assert "research" in (proj / ".brains-build" / "workstreams.yml").read_text()


def test_batch_file_is_all_or_nothing_and_resolves_keys(proj):
    plan = proj / "plan.yml"
    entry = ("- key: {k}\n  title: {k}\n  workstream: docs\n  deliverable: {d}\n  tier: 2\n"
             "  executor: build-docs-sme\n  spec: s\n  accept: [a]\n  depends_on: [{dep}]\n")
    plan.write_text(entry.format(k="decide", d="D-1", dep="")
                    + entry.format(k="merge", d="D-nope", dep="decide"))
    assert run(["package", "--from-file", str(plan)], proj, ok=False).exit_code == 2
    assert out(run(["status"], proj))["total_wps"] == 0
    plan.write_text(entry.format(k="decide", d="D-1", dep="")
                    + entry.format(k="merge", d="D-1", dep="decide"))
    assert out(run(["package", "--from-file", str(plan), "--dry-run"], proj))["would_create"] == 2
    created = out(run(["package", "--from-file", str(plan)], proj))["created"]
    assert created[1]["depends_on"] == [created[0]["wp_id"]]


def test_append_spec_with_reason(proj):
    a = pkg(proj, "A", ["docs/a.md"])
    run(["edit", "--wp", a, "--append-spec", "Carried from WP-0003: fix the table",
         "--reason", "advisory finding carried forward", "--by", "user:matthew"], proj)
    wp = out(run(["status", "--wp", a], proj))
    assert wp["spec"].endswith("Carried from WP-0003: fix the table")
    assert "advisory finding carried forward" in wp["history"][-1]["event"]


def test_persona_list_marks_profile(proj):
    res = out(run(["persona", "list"], proj))
    assert res["profile"] == "saas"
