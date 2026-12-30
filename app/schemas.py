"""The published contract. Versioned: breaking changes bump SCHEMA_VERSION."""
from typing import List, Optional
from pydantic import BaseModel, Field

SCHEMA_VERSION = "1.0"

class Item(BaseModel):
    description: Optional[str] = Field(None, description="Printed item text")
    qty: Optional[float] = None
    unit_price: Optional[float] = None
    amount: Optional[float] = None

class Fields(BaseModel):
    invoice_number: Optional[str] = None
    vendor: Optional[str] = None
    date: Optional[str] = Field(None, description="YYYY-MM-DD")
    currency: Optional[str] = None
    subtotal: Optional[float] = None
    tax_rate: Optional[float] = None
    tax: Optional[float] = None
    total: Optional[float] = None

class Meta(BaseModel):
    provider: str
    mode: str
    latency_s: float
    cost_usd: float
    tokens_in: int = 0
    tokens_out: int = 0

class ExtractionResult(BaseModel):
    schema_version: str = SCHEMA_VERSION
    id: str
    status: str = Field(description="'ok' when every field is trusted, 'needs_review' otherwise")
    fields: Fields
    items: List[Item] = []
    confidence: dict = Field(default_factory=dict, description="0..1 per field; the pipeline's own estimate")
    review: List[str] = Field(default_factory=list, description="Fields a human should check before the numbers are used")
    issues: List[str] = Field(default_factory=list, description="Arithmetic checks that did not hold")
    meta: Meta

class JobAccepted(BaseModel):
    job_id: str
    status: str
    status_url: str

class JobStatus(BaseModel):
    job_id: str
    status: str = Field(description="queued | running | done | error")
    result: Optional[ExtractionResult] = None
    error: Optional[str] = None
