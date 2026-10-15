import argparse
from pathlib import Path

from sga.crawler.schemas import CrawlResponse
from sga.technical_audit.engine import TechnicalAuditEngine
from sga.technical_audit.reports import (
    MAX_EVIDENCE_FILE_BYTES,
    validate_crawl_evidence,
    write_report_files,
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate deterministic SEO audit reports from saved M2 crawl evidence."
    )
    parser.add_argument("evidence_json", type=Path)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("reports/technical-audit"),
    )
    args = parser.parse_args()
    if args.evidence_json.stat().st_size > MAX_EVIDENCE_FILE_BYTES:
        parser.error("Evidence file exceeds the 10 MB limit")
    evidence = validate_crawl_evidence(args.evidence_json.read_text(encoding="utf-8"))
    if not isinstance(evidence, CrawlResponse):
        raise TypeError("Validated input did not produce crawl evidence")
    audit = TechnicalAuditEngine().analyze(evidence)
    paths = write_report_files(audit, args.output_dir)
    for path in paths:
        print(path)


if __name__ == "__main__":
    main()
