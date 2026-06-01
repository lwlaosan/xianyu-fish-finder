from pydantic import BaseModel, Field


class SearchRequest(BaseModel):
    keyword: str = Field(min_length=1, max_length=120)
    requirement: str = Field(min_length=1, max_length=2000)
    max_pages: int | None = Field(default=None, ge=1, le=5)
    max_items: int | None = Field(default=None, ge=1, le=100)


class ItemSummary(BaseModel):
    title: str
    price: str = ""
    area: str = ""
    seller: str = ""
    url: str
    item_id: str = ""
    publish_time: str = ""
    description: str = ""


class JudgeResult(BaseModel):
    is_match: bool = False
    confidence: int = Field(default=0, ge=0, le=100)
    reason: str = ""
    matched_signals: list[str] = Field(default_factory=list)
    raw_response: str = ""
    error: str = ""


class SearchResult(BaseModel):
    item: ItemSummary
    judge: JudgeResult


class SearchResponse(BaseModel):
    keyword: str
    requirement: str
    candidate_count: int
    analyzed_count: int
    matched_count: int
    results: list[SearchResult]
    candidates: list[SearchResult] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
