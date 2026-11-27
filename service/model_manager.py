import base64
from typing import List, Dict, Any, Tuple

import sqlalchemy
from sqlalchemy import and_
from sqlalchemy.engine import Connection, Row

from service.database import metadata, _row_to_dict, models_table


def add_model(db: Connection, model_id: str, version: str, model_data: bytes, signature: str, signer_id: str):
    """
    Serializes and stores a new model version in the database.
    The model data is base64 encoded for storage.
    """
    if get_model_metadata(db, model_id, version):
        raise ValueError(f"Model '{model_id}' with version '{version}' already exists.")

    model_data_b64 = base64.b64encode(model_data).decode('utf-8')

    stmt = models_table.insert().values(
        model_id=model_id,
        version=version,
        model_data_b64=model_data_b64,
        signature=signature,
        signer_id=signer_id
    )
    db.execute(stmt)


def get_model_metadata(db: Connection, model_id: str, version: str) -> Dict[str, Any]:
    """Retrieves metadata for a specific model version."""
    query = models_table.select().where(
        and_(models_table.c.model_id == model_id, models_table.c.version == version)
    )
    result = db.execute(query).fetchone()
    if not result:
        return None

    row_dict = _row_to_dict(result)
    row_dict.pop("model_data_b64", None) # Don't return the model data itself
    return row_dict

def get_model_for_download(db: Connection, model_id: str, version: str) -> Dict[str, Any]:
    """
    Retrieves the full model data, including the base64-encoded object,
    for client-side download.
    """
    query = models_table.select().where(
        and_(models_table.c.model_id == model_id, models_table.c.version == version)
    )
    result = db.execute(query).fetchone()
    if not result:
        return None

    return _row_to_dict(result)

def list_all_models(db: Connection) -> List[Dict[str, Any]]:
    """Lists all unique model IDs and their available versions."""
    query = sqlalchemy.select(
        models_table.c.model_id,
        models_table.c.version,
        models_table.c.signer_id,
        models_table.c.created_at
    ).order_by(models_table.c.model_id, models_table.c.version)

    results = db.execute(query).fetchall()
    
    # Group by model_id
    model_map = {}
    for row in results:
        if row.model_id not in model_map:
            model_map[row.model_id] = []
        model_map[row.model_id].append({
            "version": row.version,
            "signer_id": row.signer_id,
            "created_at": row.created_at.isoformat()
        })

    return [{"model_id": model_id, "versions": versions} for model_id, versions in model_map.items()]


def list_model_versions(db: Connection, model_id: str) -> List[Dict[str, Any]]:
    """Lists all available versions for a specific model ID."""
    query = models_table.select().where(models_table.c.model_id == model_id).order_by(models_table.c.version)
    results = db.execute(query).fetchall()
    if not results:
        return None # To indicate model_id not found

    return [
        {
            "version": row.version,
            "signer_id": row.signer_id,
            "signature": row.signature,
            "created_at": row.created_at.isoformat()
        } for row in results
    ]


def delete_model(db: Connection, model_id: str, version: str) -> bool:
    """Deletes a specific model version. Returns True if deleted, False otherwise."""
    stmt = models_table.delete().where(
        and_(models_table.c.model_id == model_id, models_table.c.version == version)
    )
    result = db.execute(stmt)
    return result.rowcount > 0