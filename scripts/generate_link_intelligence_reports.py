import argparse
from pathlib import Path

from sga.link_audit.reports import generate_reports_from_evidence


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate M4B reports from saved crawl or link-audit JSON."
    )
    parser.add_argument("evidence", type=Path, help="Saved CrawlResponse or M4B JSON")
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()

    try:
        outputs = generate_reports_from_evidence(args.evidence, args.output_dir)
    except ValueError as exc:
        parser.error(str(exc))
    for output in outputs:
        print(output)


if __name__ == "__main__":
    main()
