import argparse
from pathlib import Path

from sga.onpage_audit.engine import OnPageContentEngine
from sga.onpage_audit.reports import write_report_files
from sga.onpage_audit.schemas import OnPageAuditRequest
from sga.technical_audit.reports import (
    MAX_EVIDENCE_FILE_BYTES,
    validate_crawl_evidence,
)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate on-page SEO reports from saved M2 crawler evidence."
    )
    parser.add_argument("evidence_json", type=Path)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("reports/onpage-audit"),
    )
    parser.add_argument("--keyword", action="append", default=[])
    parser.add_argument(
        "--target-intent",
        choices=["informational", "navigational", "commercial", "transactional"],
    )
    parser.add_argument(
        "--page-goal",
        choices=["informational", "navigation", "lead_generation", "purchase"],
    )
    parser.add_argument("--minimum-word-count", type=int, default=100)
    parser.add_argument(
        "--maximum-average-sentence-words",
        type=float,
        default=35,
    )
    parser.add_argument(
        "--keyword-repetition-review-ratio",
        type=float,
        default=0.08,
    )
    args = parser.parse_args()
    if args.evidence_json.stat().st_size > MAX_EVIDENCE_FILE_BYTES:
        parser.error("Evidence file exceeds the 10 MB limit")
    crawl = validate_crawl_evidence(args.evidence_json.read_text(encoding="utf-8"))
    options = OnPageAuditRequest(
        crawl_evidence=crawl,
        target_keywords=args.keyword,
        target_intent=args.target_intent,
        page_goal=args.page_goal,
        minimum_word_count=args.minimum_word_count,
        maximum_average_sentence_words=args.maximum_average_sentence_words,
        keyword_repetition_review_ratio=args.keyword_repetition_review_ratio,
    )
    audit = OnPageContentEngine().analyze(crawl, options)
    paths = write_report_files(audit, args.output_dir)
    for path in paths:
        print(path)


if __name__ == "__main__":
    main()
