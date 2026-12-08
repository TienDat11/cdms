import math
from typing import Any, Literal

from pydantic import BaseModel, Field


class CategoryDto(BaseModel):
    id: int | None = None
    name: str | None = None


class ProductDto(BaseModel):
    productId: int
    sku: str | None = None
    partnerSKU: str | None = None
    productName: str | None = None
    assetType: str | None = None
    hasSerial: bool = False
    hasExpiration: bool = False
    color: str | None = None
    size: str | None = None
    description: str | None = None
    isActive: bool = True
    units: list[str] | None = None
    categories: list[CategoryDto] = Field(default_factory=list)


class CreateProductDto(BaseModel):
    unitCode: str
    unitName: str
    categories: list[Any] = Field(default_factory=list)
    sku: str
    partnerSKU: str | None = None
    productName: str
    serialType: int | None = None
    isExpiryDate: bool = False
    color: str | None = None
    size: str | None = None
    description: str | None = None
    assetType: str = "Single"


class UpdateProductDto(BaseModel):
    unitCode: str | None = None
    unitName: str | None = None
    categories: list[Any] | None = None
    sku: str | None = None
    partnerSKU: str | None = None
    productName: str | None = None
    serialType: int | None = None
    isExpiryDate: bool | None = None
    color: str | None = None
    size: str | None = None
    description: str | None = None
    assetType: str | None = None


class WebhookSubscriberDto(BaseModel):
    endpoint: str = Field(..., min_length=1)


class FailureWindowRequest(BaseModel):
    mode: Literal["500", "timeout"]
    seconds: float = Field(..., ge=0)


def build_paged_list(
    items: list[dict[str, Any]],
    page_index: int,
    page_size: int,
    total_count: int,
) -> dict[str, Any]:
    total_pages = math.ceil(total_count / page_size) if page_size > 0 else 0
    return {
        "pageIndex": page_index,
        "pageSize": page_size,
        "totalCount": total_count,
        "totalPages": total_pages,
        "indexFrom": page_index * page_size,
        "items": items,
        "hasPreviousPage": page_index > 0,
        "hasNextPage": (page_index + 1) < total_pages,
    }
