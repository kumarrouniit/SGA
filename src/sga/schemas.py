from typing import Annotated, Literal

from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    field_validator,
    model_validator,
)

EvidenceField = Literal[
    "url",
    "http_status",
    "page_title",
    "meta_description",
    "headings",
    "body_text",
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SeoEvidence(StrictModel):
    http_status: int | None = Field(default=None, ge=100, le=599)
    page_title: str | None = Field(default=None, min_length=1, max_length=300)
    meta_description: str | None = Field(default=None, min_length=1, max_length=1000)
    headings: list[str] | None = Field(default=None, max_length=40)
    body_text: str | None = Field(default=None, min_length=1, max_length=6000)


class SeoAnalysisRequest(SeoEvidence):
    url: AnyHttpUrl

    @field_validator("url")
    @classmethod
    def url_must_not_contain_credentials(cls, value: AnyHttpUrl) -> AnyHttpUrl:
        if value.username is not None or value.password is not None:
            raise ValueError("URL must not contain credentials")
        return value

    @field_validator("headings")
    @classmethod
    def validate_headings(cls, value: list[str] | None) -> list[str] | None:
        if value is not None and any(not heading.strip() for heading in value):
            raise ValueError("headings must not contain blank values")
        return value

    @model_validator(mode="after")
    def require_seo_evidence(self) -> "SeoAnalysisRequest":
        if all(
            value is None
            for value in (
                self.http_status,
                self.page_title,
                self.meta_description,
                self.headings,
                self.body_text,
            )
        ):
            raise ValueError("provide at least one SEO evidence field besides url")
        return self

    def supplied_evidence(self) -> dict[str, object]:
        return self.model_dump(mode="json", exclude_none=True)

    def evidence_snapshot(self) -> SeoEvidence:
        return SeoEvidence.model_validate(
            self.model_dump(exclude={"url"}, exclude_none=True)
        )

    def supplied_evidence_fields(self) -> set[str]:
        return set(self.supplied_evidence())


class Finding(StrictModel):
    code: str = Field(min_length=1, max_length=60, pattern=r"^[a-z0-9_]+$")
    title: str = Field(min_length=1, max_length=160)
    description: str = Field(min_length=1, max_length=1000)
    severity: Literal["info", "low", "medium", "high"]
    evidence_refs: Annotated[list[EvidenceField], Field(min_length=1, max_length=6)]
    confidence: float = Field(ge=0, le=1)


class Recommendation(StrictModel):
    action: str = Field(min_length=1, max_length=500)
    rationale: str = Field(min_length=1, max_length=700)
    evidence_refs: Annotated[list[EvidenceField], Field(min_length=1, max_length=6)]


class SeoAnalysis(StrictModel):
    summary: str = Field(min_length=1, max_length=1000)
    findings: Annotated[list[Finding], Field(min_length=1, max_length=12)]
    recommendations: Annotated[list[Recommendation], Field(min_length=1, max_length=12)]
    confidence: float = Field(ge=0, le=1)
    limitations: Annotated[list[str], Field(min_length=1, max_length=8)]


class SeoAnalysisResponse(SeoAnalysis):
    _claim_diagnostics: list[dict] = PrivateAttr(default_factory=list)
    url: AnyHttpUrl
    evidence: SeoEvidence


class ClaudeStatus(StrictModel):
    status: Literal["configured", "unconfigured"]
    models: Annotated[list[str], Field(min_length=3, max_length=3)]


class SystemStatus(StrictModel):
    application: Literal["ok"] = "ok"
    claude: ClaudeStatus
