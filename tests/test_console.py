"""Build Console: data collection and the rendered page."""
import json
import re
from pathlib import Path

from click.testing import CliRunner

from build_platform import console
from build_platform.cli.complete import complete_cmd
from build_platform.cli.console import console_cmd
from build_platform.cli.dispatch import dispatch_cmd
from build_platform.cli.gate import gate_group
from build_platform.cli.init import init_cmd
from build_platform.cli.package import package_cmd
from build_platform.cli.submit import submit_cmd
from build_platform.portfolio import Portfolio, save_portfolio

TOP_KEYS = {"generated", "root", "project", "profile", "phase", "ledger", "enforced",
            "attention", "tiles", "deliverables", "work_packages", "governance", "support",
            "team"}


def _init(root: Path, name: str = "demo") -> CliRunner:
    runner = CliRunner()
    r = runner.invoke(init_cmd, [
        "--root", str(root), "--name", name, "--mission", "Ship <b>it</b>", "--stack", "python",
        "--deliverable", "D-a:Title:why:accept", "--test-command", "true", "--json",
    ])
    assert r.exit_code == 0, r.output
    return runner


def _package(runner, root, *extra, title="thing"):
    r = runner.invoke(package_cmd, [
        "--root", str(root), "--title", title, "--workstream", "backend",
        "--deliverable", "D-a", "--tier", "2", "--executor", "build-backend-sme",
        "--spec", "do it", "--file", "app.py", "--accept", "works", "--json", *extra,
    ])
    assert r.exit_code == 0, r.output
    return json.loads(r.output)["wp_id"]


def _to_review(runner, root, wp):
    assert runner.invoke(dispatch_cmd, ["--root", str(root), "--wp", wp, "--json"]).exit_code == 0
    r = runner.invoke(submit_cmd, ["--root", str(root), "--wp", wp, "--file", "app.py",
                                   "--model", "sonnet", "--json"])
    assert r.exit_code == 0, r.output


def _verdict(runner, root, wp, gate, by, verdict="pass"):
    r = runner.invoke(gate_group, ["record", "--root", str(root), "--wp", wp, "--gate", gate,
                                   "--verdict", verdict, "--by", by, "--json"])
    assert r.exit_code == 0, r.output


def _worked_project(root: Path):
    runner = _init(root)
    done = _package(runner, root)
    _to_review(runner, root, done)
    _verdict(runner, root, done, "code-review", "build-code-review-sme")
    _verdict(runner, root, done, "qa", "build-qa-sme")
    assert runner.invoke(complete_cmd, ["--root", str(root), "--wp", done]).exit_code == 0
    forced = _package(runner, root)
    _to_review(runner, root, forced)
    r = runner.invoke(complete_cmd, ["--root", str(root), "--wp", forced, "--override",
                                     "--by", "user:m", "--reason", "hotfix tonight"])
    assert r.exit_code == 0, r.output
    waiting = _package(runner, root, "--risk", "high")
    _to_review(runner, root, waiting)
    _verdict(runner, root, waiting, "qa", "build-qa-sme", "fail")
    return runner, done, forced, waiting


def test_collect_shape_on_fresh_project(tmp_path):
    _init(tmp_path)
    data = console.collect(tmp_path)
    assert set(data) == TOP_KEYS
    json.dumps(data)  # serialisable
    assert data["project"]["name"] == "demo"
    assert data["phase"]["current"] == "discover"
    assert [p["status"] for p in data["phase"]["track"]] == ["current"] + ["ahead"] * 5
    assert data["ledger"]["ok"] and data["enforced"] is True
    assert data["work_packages"] == [] and data["attention"] == []
    assert data["tiles"]["wps_total"] == 0 and data["tiles"]["deliverables_total"] == 1
    assert data["tiles"]["tickets_open"] is None
    assert data["support"]["enabled"] is False
    assert len(data["governance"]["controls"]) == 14
    assert "not a certification" in data["governance"]["disclaimer"]
    assert any(g["area"] == "Lead" for g in data["team"])


def test_collect_with_gates_override_and_attention(tmp_path):
    _, done, forced, waiting = _worked_project(tmp_path)
    data = console.collect(tmp_path)
    rows = {w["id"]: w for w in data["work_packages"]}
    assert data["work_packages"][0]["id"] == waiting  # in review sorts before done
    assert [g["verdict"] for g in rows[done]["gates"]] == ["pass", "pass"]
    assert rows[forced]["overridden"] and rows[forced]["state"] == "done"
    assert [g["gate"] for g in rows[waiting]["gates"]] == ["code-review", "qa", "human-approval"]
    assert data["tiles"]["wps_by_state"]["done"] == 2
    assert data["deliverables"][0]["wps_done"] == 2 and data["deliverables"][0]["pct"] == 66
    texts = " | ".join(a["text"] for a in data["attention"])
    assert "hotfix tonight" in texts and f"{waiting} failed qa" in texts
    assert f"{waiting} is waiting on a named person" in texts
    assert data["attention"][0]["level"] == "critical"
    assert data["governance"]["overrides"][0]["by"] == "user:m"
    assert data["governance"]["activity"][0]["seq"] == data["ledger"]["records"]
    assert any(u["model"] == "sonnet" for u in data["governance"]["usage"])
    build = next(g for g in data["team"] if g["area"] == "Build")
    assert {"persona": "build-backend-sme", "wps": 3, "in_profile": True} in build["personas"]


def test_collect_with_support_initialised(tmp_path):
    _init(tmp_path)
    from build_platform import support
    support.init_support(tmp_path)
    support.save_maintenance(tmp_path, [t.model_copy(update={"scheduled_from": None})
                                        for t in support.load_maintenance(tmp_path)])
    support.new_ticket(tmp_path, title="Cannot log in", reporter="a@example.com",
                       external_ref="https://example.com/issues/1", by="user:m")
    support.open_incident(tmp_path, title="Outage", severity="sev1", by="user:m")
    data = console.collect(tmp_path)
    assert data["support"]["enabled"] is True
    assert data["tiles"]["tickets_open"] == 1 and data["tiles"]["incidents_open"] == 1
    texts = " | ".join(a["text"] for a in data["attention"])
    assert "1 incident(s) open" in texts and "not yet triaged" in texts
    assert "maintenance task(s) overdue" in texts
    html = console.render_console(tmp_path).read_text(encoding="utf-8")
    assert "Cannot log in" in html and "Outage" in html and "never done" in html


def test_support_failure_is_tolerated(tmp_path, monkeypatch):
    _init(tmp_path)
    import build_platform.support as support

    def boom(*a, **k):
        raise RuntimeError("broken")
    monkeypatch.setattr(support, "support_summary", boom)
    data = console.collect(tmp_path)
    assert data["support"] == {"enabled": False}
    assert "bbp support init" in console.render_console(tmp_path).read_text(encoding="utf-8")


def test_render_contains_key_figures_and_default_path(tmp_path):
    _, done, forced, waiting = _worked_project(tmp_path)
    out = console.render_console(tmp_path)
    assert out == tmp_path / ".brains-build" / "dashboards" / "console.html"
    html = out.read_text(encoding="utf-8")
    for needle in ("demo", "ledger intact", "gates enforced", "hotfix tonight", done, waiting,
                   "BBP-01", "ISO/IEC 27001:2022", "not a certification", "aria-current=\"step\"",
                   "build-backend-sme", "human-approval"):
        assert needle in html, needle
    assert html.count('<button role="tab"') == 5


def test_render_escapes_markup_in_user_text(tmp_path):
    runner = _init(tmp_path)
    _package(runner, tmp_path, title="<script>alert(1)</script>")
    html = console.render_console(tmp_path).read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "Ship &lt;b&gt;it&lt;/b&gt;" in html
    assert html.count("<script") == 1  # only the console's own inline script


def test_page_loads_nothing_from_the_network(tmp_path):
    _worked_project(tmp_path)
    html = console.render_console(tmp_path).read_text(encoding="utf-8")
    assert not re.search(r"""(?:src|href)\s*=\s*["']?(?:https?:)?//""", html)
    assert "@import" not in html and "url(" not in html
    assert "<link" not in html and "<iframe" not in html and "<img" not in html


def test_cli_writes_page_and_json(tmp_path):
    runner = _init(tmp_path)
    out = tmp_path / "page.html"
    r = runner.invoke(console_cmd, ["--root", str(tmp_path), "--out", str(out)])
    assert r.exit_code == 0, r.output
    assert r.output.strip() == str(out) and out.exists()
    r = runner.invoke(console_cmd, ["--root", str(tmp_path), "--json"])
    assert set(json.loads(r.output)) == TOP_KEYS


def test_portfolio_console(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    a, b = tmp_path / "a", tmp_path / "b"
    for root, name in ((a, "alpha"), (b, "beta")):
        root.mkdir()
        _init(root, name)
    save_portfolio(Portfolio(projects=[str(a), str(b), str(tmp_path / "gone")]), home)
    data = console.collect_portfolio(home)
    assert [p["project"]["name"] for p in data["projects"]] == ["alpha", "beta"]
    assert data["errors"][0]["error"] == "not a build project"
    out = console.render_portfolio_console(home)
    assert out == home / ".brains-build-console.html"
    html = out.read_text(encoding="utf-8")
    assert 'id="proj-switch"' in html and "alpha" in html and "beta" in html
    assert html.count('class="proj"') == 2 and "could not be read" in html
