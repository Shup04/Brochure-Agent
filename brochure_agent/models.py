from pydantic import BaseModel, ConfigDict, Field

DEFAULT_MODEL = "gpt-6.2-sol"


class SourceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Room(SourceModel):
    name: str
    measurement: str


class Floor(SourceModel):
    heading: str = Field(description="Floor name and its area if explicitly listed, e.g. Main (1,020 sq. ft.)")
    rooms: list[Room]


class PhotoChoice(SourceModel):
    index: int = Field(description="Zero-based index printed immediately before the uploaded image")
    caption: str = Field(description="Empty for the cover. For gallery photos use one grounded, photo-specific caption.")


class BrochureCopy(SourceModel):
    address: str
    headline: str
    beds_baths: str
    price: str
    mls: str
    location: str
    style: str
    heating: str
    fireplace: str
    parking: list[str]
    includes: list[str]
    taxes: str
    year_built: int | None = Field(description="Construction year explicitly stated by a source")
    age_years: int | None = Field(description="Age in years explicitly stated by a source")
    floors: list[Floor]
    total: str = Field(description="Total area with units and label, e.g. Total (2,100 sq. ft.)")
    photos: list[PhotoChoice]
    warnings: list[str] = Field(description="Brief factual questions or omissions for the agent to review, excluded from print")
    summary: list[str] = Field(description=(
        "Front-page brochure copy, in reading order. After gathering the facts, select the details "
        "that tell this home's story and write the finished tour in the office voice. One bullet per entry."
    ))


class DraftResult(BaseModel):
    draft: dict[str, str]
    photo_order: list[int]
    warnings: list[str]
