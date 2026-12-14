"""Summarize question-and-paragraph evidence from the shared website crawl."""

from pydantic import Field

from sga.crawler.schemas import CrawlResponse, QuestionHeadingEvidence
from sga.schemas import StrictModel


class QuestionPage(StrictModel):
    url: str
    questions: list[QuestionHeadingEvidence]


class AnswerReadiness(StrictModel):
    successful_pages: int
    pages_with_evidence: int
    question_headings: int
    headings_with_paragraph: int
    pages: list[QuestionPage]
    scope: str = Field(
        default="Up to 20 main-content headings ending in a question mark per page. "
        "The check records the first paragraph before the next heading. "
        "Review the text for relevance and accuracy. Answer engine appearances "
        "require separate measurement."
    )


def assess_answer_readiness(crawl: CrawlResponse) -> AnswerReadiness:
    successful_urls = set()
    observed_pages = {}
    for page in crawl.pages:
        if 200 <= page.http_status < 300:
            url = str(page.final_url)
            successful_urls.add(url)
            if page.question_headings is not None:
                observed_pages.setdefault(url, page.question_headings)

    return AnswerReadiness(
        successful_pages=len(successful_urls),
        pages_with_evidence=len(observed_pages),
        question_headings=sum(map(len, observed_pages.values())),
        headings_with_paragraph=sum(
            question.paragraph_excerpt is not None
            for questions in observed_pages.values()
            for question in questions
        ),
        pages=[
            QuestionPage(url=url, questions=questions)
            for url, questions in observed_pages.items()
            if questions
        ],
    )
