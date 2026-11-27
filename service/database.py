import sqlalchemy
from sqlalchemy import create_engine, Column, Integer, String, Text, DateTime, JSON
from sqlalchemy.engine import Row
import json
from typing import Dict, Any
import os
import datetime

from service.config import get_database_url

DATABASE_URL = get_database_url()

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False}  if "sqlite" in DATABASE_URL else {},
    json_serializer=json.dumps,
    json_deserializer=json.loads
)

metadata = sqlalchemy.MetaData()

# Table Definitions
datasets_table = sqlalchemy.Table(
    "_datasets",
    metadata,
    sqlalchemy.Column("id", sqlalchemy.Integer, primary_key=True, index=True),
    sqlalchemy.Column("name", sqlalchemy.String, unique=True, index=True, nullable=False),
    sqlalchemy.Column("schema_json", sqlalchemy.String, nullable=False),
)

models_table = sqlalchemy.Table(
    "_models",
    metadata,
    sqlalchemy.Column("id", sqlalchemy.Integer, primary_key=True, index=True),
    sqlalchemy.Column("model_id", sqlalchemy.String, index=True, nullable=False),
    sqlalchemy.Column("version", sqlalchemy.String, nullable=False),
    sqlalchemy.Column("model_data_b64", sqlalchemy.Text, nullable=False),
    sqlalchemy.Column("signer_id", sqlalchemy.String, nullable=False),
    sqlalchemy.Column("signature", sqlalchemy.String, nullable=False),
    sqlalchemy.Column("created_at", sqlalchemy.DateTime, server_default=sqlalchemy.func.now()),
    sqlalchemy.UniqueConstraint('model_id', 'version', name='uq_model_id_version')
)

quarantined_data_points_table = sqlalchemy.Table(
    "quarantined_data_points",
    metadata,
    Column("id", Integer, primary_key=True, index=True),
    Column("dataset_name", String, index=True, nullable=False),
    Column("data", JSON, nullable=False),
    Column("signature", Text, nullable=False),
    Column("signer_id", String, nullable=False),
    Column("quarantine_reason", Text, nullable=False),
    Column("quarantined_at", DateTime, default=datetime.datetime.utcnow)
)

quarantined_models_table = sqlalchemy.Table(
    "quarantined_models",
    metadata,
    Column("id", Integer, primary_key=True, index=True),
    Column("model_id", String, index=True, nullable=False),
    Column("version", String, index=True, nullable=False),
    Column("model_data", Text, nullable=False), # as base64 string
    Column("signature", Text, nullable=False),
    Column("signer_id", String, nullable=False),
    Column("quarantine_reason", Text, nullable=False),
    Column("quarantined_at", DateTime, default=datetime.datetime.utcnow)
)

def _row_to_dict(row: Row) -> Dict[str, Any]:
    """Converts a SQLAlchemy Row object to a dictionary."""
    if not row:
        return None
    return {key: getattr(row, key) for key in row._fields}