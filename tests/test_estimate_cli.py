from typer.testing import CliRunner

from autohijdra.application import CaseStore
from autohijdra.cli import app


def test_estimate_requires_explicit_research_opt_in(tmp_path):
    path = CaseStore(tmp_path).save("case", {"sentinel": True})
    before = path.read_bytes()
    result = CliRunner().invoke(app, ["estimate", str(path)])
    assert result.exit_code == 2
    assert "Requires --research-unvalidated" in result.output
    assert path.read_bytes() == before


def test_estimate_cli_saves_with_version_token(tmp_path, monkeypatch):
    import autohijdra.application.estimates as estimates
    store = CaseStore(tmp_path)
    path = store.save("case", {"sentinel": True})
    monkeypatch.setattr(estimates, "apply_estimates", lambda document: {
        **document, "evidence": {"estimates": {"totals": {
            "cistern": 10, "ventricle": 4, "total": 14}}}})
    result = CliRunner().invoke(app, ["estimate", str(path), "--research-unvalidated"])
    assert result.exit_code == 0, result.output
    assert store.load("case")["evidence"]["estimates"]["totals"]["total"] == 14
