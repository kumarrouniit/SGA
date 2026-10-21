import argparse
from datetime import datetime
from pathlib import Path

from sga.backlink_audit.reports import generate_reports_from_import


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate offline backlink reports from a JSON or CSV export."
    )
    parser.add_argument("input", type=Path, help="Explicit local provider export path")
    parser.add_argument("--format", choices=("json", "csv"))
    parser.add_argument("--output-dir", type=Path, default=Path("reports/backlinks"))
    parser.add_argument(
        "--audited-at",
        required=True,
        type=datetime.fromisoformat,
        help="Timezone-aware ISO-8601 audit timestamp",
    )
    parser.add_argument(
        "--import-timestamp",
        type=datetime.fromisoformat,
        help="Timezone-aware timestamp used only for CSV rows that omit import_timestamp",
    )
    arguments = parser.parse_args()
    if arguments.audited_at.tzinfo is None:
        parser.error("--audited-at must include a timezone")
    if (
        arguments.import_timestamp is not None
        and arguments.import_timestamp.tzinfo is None
    ):
        parser.error("--import-timestamp must include a timezone")
    with arguments.input.open("rb") as source:
        data = source.read(10_000_001)
    if len(data) > 10_000_000:
        parser.error("input file exceeds the 10 MB import limit")
    file_format = arguments.format or arguments.input.suffix.lstrip(".").casefold()
    if file_format not in {"json", "csv"}:
        parser.error("input extension must be .json or .csv, or provide --format")
    audit, outputs = generate_reports_from_import(
        data,
        file_format,
        arguments.audited_at,
        arguments.output_dir,
        import_timestamp=arguments.import_timestamp,
    )
    print(
        f"Audit {audit.audit_id}; analyzed {audit.summary.total_observed_records} records"
    )
    for path in outputs.values():
        print(path)


if __name__ == "__main__":
    main()
