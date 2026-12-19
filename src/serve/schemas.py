"""Public scoring contracts; labels are deliberately absent."""
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal


class Transaction(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False, extra='forbid')
    transaction_id: str | None = Field(default=None, min_length=1, max_length=128, pattern=r'^[A-Za-z0-9][A-Za-z0-9_.:-]*$')
    Time: float = Field(ge=0)
    Amount: float = Field(ge=0)
    V: list[float] = Field(min_length=28, max_length=28)


class BatchRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    dataset_id: str
    model: str
    mode: Literal['classical', 'quantum'] = 'classical'


class Review(BaseModel):
    model_config = ConfigDict(extra='forbid')
    verdict: Literal['fraud', 'legitimate', 'uncertain']
    note: str = Field(default='', max_length=2000)

    status: Literal["open", "resolved", "escalated"] | None = None


class BulkReview(Review):
    transaction_ids: list[str] = Field(min_length=1, max_length=500)
