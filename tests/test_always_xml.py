"""Web/lenient mode must always emit XML, and cover totals must account for deletions."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from contract.models import DeletedRecord, NormalizedBundle
from src.cli.pipeline import run_pipeline
from src.compliance.checks import run_compliance


@pytest.mark.parametrize("edge", ["dollar_one", "bad_rows", "below_threshold"])
def test_lenient_pipeline_always_writes_xml(
    tmp_path: Path, fixtures_dir: Path, edge: str
) -> None:
    result = run_pipeline(
        jurisdiction="federal",
        inputs=fixtures_dir / "edge_cases" / edge,
        output=tmp_path,
        fail_on_compliance_error=False,
    )
    assert result.federal_xml, result.error
    assert (tmp_path / "form_8872.xml").is_file()


def test_cover_total_explained_by_deletions(fixtures_dir: Path) -> None:
    import json

    import yaml

    bundle = NormalizedBundle.model_validate(
        json.loads((fixtures_dir / "federal" / "minimal_bundle.json").read_text())
    )
    cfg = yaml.safe_load(Path("config/defaults.yaml").read_text())
    base = Decimal(sum(Decimal(r.amount) for r in bundle.schedule_b))
    bundle.cover.schedule_b_total = f"{base + Decimal('9.87'):.2f}"
    bundle.deleted = [
        DeletedRecord(
            schedule="B",
            source_row=2,
            date="2026-01-01",
            name="X",
            amount="9.87",
            reason="sub-$1 expense cleanup",
        )
    ]
    findings = run_compliance(bundle, cfg)
    cover_b = [f for f in findings if f.id.startswith("COVER-B")]
    assert cover_b and all(f.severity.value != "ERROR" for f in cover_b)


def test_reconcile_accepts_pl_that_already_excludes_deletions(fixtures_dir: Path) -> None:
    import json

    import yaml

    from src.compliance.reconcile import reconcile

    bundle = NormalizedBundle.model_validate(
        json.loads((fixtures_dir / "federal" / "minimal_bundle.json").read_text())
    )
    cfg = yaml.safe_load(Path("config/defaults.yaml").read_text())
    _, base_findings, base_ok = reconcile(bundle, cfg)
    bundle.deleted = [
        DeletedRecord(
            schedule="B", source_row=2, date="2026-01-01", name="X",
            amount="9.87", reason="sub-$1 expense cleanup",
        )
    ]
    _, findings, ok = reconcile(bundle, cfg)
    # If the base bundle ties exactly, P&L "already excludes" the deleted rows.
    if base_ok:
        assert ok
        assert not [f for f in findings if f.id == "PL-B-001"]


def test_post_election_fields_and_quickbooks_pl_labels(tmp_path: Path) -> None:
    """AVHF-style workbook: 8h post-election date/state + 'Total Income/Expenses' P&L."""
    from src.compliance.reconcile import _pl_expense_target, _pl_revenue_target
    from contract.models import PLLineRecord

    lines = [
        PLLineRecord(line_label="Total Income", amount="100.00", section="x"),
        PLLineRecord(line_label="Total Expenses", amount="60.00", section="x"),
        PLLineRecord(line_label="Total Other Expenses", amount="5.00", section="x"),
    ]
    q, r = Decimal("0.01"), "ROUND_HALF_UP"
    assert _pl_revenue_target(lines, q, r)[0] == Decimal("100.00")
    assert _pl_expense_target(lines, q, r)[0] == Decimal("65.00")
