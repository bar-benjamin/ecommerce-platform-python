from datetime import datetime
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

type Attributes = dict[
    Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")],
    str | int | float | bool,
]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Category = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,49}$")]
Description = Annotated[str, StringConstraints(max_length=5000)]
PriceCents = Annotated[int, Field(ge=0, le=100_000_000)]


class ProductFields(BaseModel):
    """What describes a product. Stock is separate because it changes on every sale."""

    name: Name
    description: Description = ""
    category: Category
    price_cents: PriceCents
    attributes: Attributes = Field(default_factory=dict, max_length=50)


class CreateProductRequest(ProductFields):
    stock: int = Field(default=0, ge=0, le=1_000_000)


class UpdateProductRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    description: Description | None = None
    category: Category | None = None
    price_cents: PriceCents | None = None
    attributes: Attributes | None = Field(default=None, max_length=50)

    @model_validator(mode="after")
    def has_a_change(self) -> Self:
        if not self.changes():
            raise ValueError("Send at least one field to change")
        return self

    def changes(self) -> dict[str, object]:
        return self.model_dump(exclude_none=True)


class AdjustStockRequest(BaseModel):
    delta: int = Field(ge=-1_000_000, le=1_000_000, description="Units to add. Negative removes.")


class Product(ProductFields):
    id: str
    currency: str
    updated_at: datetime


class ProductPage(BaseModel):
    items: list[Product]
    next_cursor: str | None


class StockLevel(BaseModel):
    product_id: str
    stock: int


class ProductQuery(BaseModel):
    category: Category | None = None
    min_price_cents: PriceCents | None = None
    max_price_cents: PriceCents | None = None
    limit: int = Field(default=20, ge=1, le=100)
    cursor: str | None = Field(default=None, pattern=r"^[0-9a-f]{24}$")
