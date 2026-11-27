from typing import Dict, Any, List, Optional
from pydantic import BaseModel, field_validator, ConfigDict
from datetime import datetime
import re


class ColumnDefinition(BaseModel):
    name: str
    dtype: str  # e.g., "string", "integer", "float"

    @field_validator('name')
    def validate_column_name(cls, v):
        if not re.match(r'^[a-zA-Z_][a-zA-Z0-9_]*$', v):
            raise ValueError("Column name must be a valid identifier (letters, numbers, underscores, not starting with a number).")
        return v


class DatasetCreate(BaseModel):
    name: str
    columns: List[ColumnDefinition]

    @field_validator('name')
    def validate_dataset_name(cls, v):
        if not re.match(r'^[a-zA-Z_][a-zA-Z0-9_]*$', v):
            raise ValueError("Dataset name must be a valid identifier (letters, numbers, underscores, not starting with a number).")
        return v

class DataPointCreate(BaseModel):
    data: Dict[str, Any]
    signature: str

class DataPointUpdate(BaseModel):
    data: Dict[str, Any]
    signature: str # A new signature is required for the updated data

class DataPointCreateBatch(BaseModel):
    items: List[DataPointCreate]

class DatasetInfo(BaseModel):
    name: str
    columns: List[ColumnDefinition]

# Generic response for a single data point.
# The actual keys will vary based on the dataset schema, which Pydantic handles.
class DataPointResponse(BaseModel):
    id: int
    signature: str
    created_at: datetime


class ModelCreate(BaseModel):
    model_data_b64: str  # Base64 encoded pickled model
    signature: str

class ModelDownload(BaseModel):
    model_id: str
    version: str
    signer_id: str
    signature: str
    model_data_b64: str

# TODO: Status as Enum?
class DataPointAddResult(BaseModel):
    status: str # "added" or "quarantined"
    message: Optional[str] = None
    reason: Optional[str] = None # Only if status is "quarantined"
    data: Optional[Dict[str, Any]] = None # Original data if quarantined

class ModelAddResult(BaseModel):
    status: str # "added" or "quarantined"
    message: Optional[str] = None
    reason: Optional[str] = None # Only if status is "quarantined"
    model_id: Optional[str] = None # Original model_id if quarantined
    version: Optional[str] = None # Original version if quarantined
    created_at: Optional[datetime] = None


class QuarantinedDataPointDetail(BaseModel):
    data: Dict[str, Any] # Or a unique identifier for the data point
    reason: str

class DataPointBatchResponse(BaseModel):
    added_count: int
    quarantined_count: int
    quarantined_details: List[QuarantinedDataPointDetail]
    message: str # A summary message


class QuarantinedDataPointInfo(BaseModel):
    id: int
    dataset_name: str
    signer_id: str
    quarantine_reason: str
    quarantined_at: datetime

class QuarantinedModelInfo(BaseModel):
    id: int
    model_id: str
    version: str
    signer_id: str
    quarantine_reason: str
    quarantined_at: datetime

class QuarantinedDataPointDetailResponse(QuarantinedDataPointInfo):
    data: Dict[str, Any]
    signature: str

    model_config = ConfigDict(from_attributes=True)

class QuarantinedModelDetailResponse(QuarantinedModelInfo):
    signature: str
    # We intentionally do not expose the model_data itself

    model_config = ConfigDict(from_attributes=True)