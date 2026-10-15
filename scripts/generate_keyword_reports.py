import argparse
from pathlib import Path

from pydantic import ValidationError

from sga.keyword_audit.reports import write_keyword_reports
from sga.keyword_audit.schemas import KeywordAuditResponse

MAX_AUDIT_BYTES = 10_000_000


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate M5 keyword reports from a saved validated audit JSON."
    )
    parser.add_argument("audit_json", type=Path)
    parser.add_argument("--output-dir", type=Path, default=Path("reports/keywords"))
    args = parser.parse_args()
    with args.audit_json.open("rb") as source:
        data = source.read(MAX_AUDIT_BYTES + 1)
    if not data or len(data) > MAX_AUDIT_BYTES:
        parser.error("saved keyword audit must contain 1 byte to 10 MB")
    try:
        audit = KeywordAuditResponse.model_validate_json(data)
    except (ValidationError, ValueError) as exc:
        parser.error(f"saved keyword audit is invalid: {exc}")
    paths = write_keyword_reports(audit, args.output_dir)
    for filename, path in paths.items():
        print(f"{filename}: {path}")


if __name__ == "__main__":
    main()
