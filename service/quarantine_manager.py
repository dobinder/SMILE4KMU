from sqlalchemy.engine import Connection
from typing import Dict, Any, List
import base64
from sqlalchemy import select

from service.database import quarantined_data_points_table, quarantined_models_table, _row_to_dict
from service import data_manager, model_manager


def add_quarantined_data_point(
    db: Connection,
    dataset_name: str,
    data: Dict[str, Any],
    signature: str,
    signer_id: str,
    reason: str
):
    """Adds a data point to the quarantine table."""
    stmt = quarantined_data_points_table.insert().values(
        dataset_name=dataset_name,
        data=data,
        signature=signature,
        signer_id=signer_id,
        quarantine_reason=reason
    )
    db.execute(stmt)

def add_quarantined_model(
    db: Connection,
    model_id: str,
    version: str,
    model_data_bytes: bytes,
    signature: str,
    signer_id: str,
    reason: str
):
    """Adds a model to the quarantine table."""
    # Store model data as base64 string in the database for easier storage in JSON/Text column
    model_data_b64 = base64.b64encode(model_data_bytes).decode('utf-8')
    stmt = quarantined_models_table.insert().values(
        model_id=model_id,
        version=version,
        model_data=model_data_b64,
        signature=signature,
        signer_id=signer_id,
        quarantine_reason=reason
    )
    db.execute(stmt)

def list_quarantined_data_points(db: Connection) -> List[Dict[str, Any]]:
    """Lists an overview of all quarantined data points without the actual data."""
    query = select(
        quarantined_data_points_table.c.id,
        quarantined_data_points_table.c.dataset_name,
        quarantined_data_points_table.c.signer_id,
        quarantined_data_points_table.c.quarantine_reason,
        quarantined_data_points_table.c.quarantined_at
    ).order_by(quarantined_data_points_table.c.id)
    results = db.execute(query).fetchall()
    return [_row_to_dict(row) for row in results]

def list_quarantined_models(db: Connection) -> List[Dict[str, Any]]:
    """Lists an overview of all quarantined models without the model data."""
    query = select(
        quarantined_models_table.c.id,
        quarantined_models_table.c.model_id,
        quarantined_models_table.c.version,
        quarantined_models_table.c.signer_id,
        quarantined_models_table.c.quarantine_reason,
        quarantined_models_table.c.quarantined_at
    ).order_by(quarantined_models_table.c.id)
    results = db.execute(query).fetchall()
    return [_row_to_dict(row) for row in results]

def get_quarantined_data_point_details(db: Connection, quarantine_id: int) -> Dict[str, Any]:
    """Gets details for a single quarantined data point by its quarantine ID."""
    query = quarantined_data_points_table.select().where(quarantined_data_points_table.c.id == quarantine_id)
    result = db.execute(query).fetchone()
    return _row_to_dict(result)

def get_quarantined_model_details(db: Connection, quarantine_id: int) -> Dict[str, Any]:
    """Gets details for a single quarantined model by its quarantine ID."""
    query = quarantined_models_table.select().where(quarantined_models_table.c.id == quarantine_id)
    result = db.execute(query).fetchone()
    return _row_to_dict(result)

def delete_quarantined_data_point(db: Connection, quarantine_id: int) -> bool:
    """Deletes a data point from quarantine. Returns True if deleted."""
    stmt = quarantined_data_points_table.delete().where(quarantined_data_points_table.c.id == quarantine_id)
    result = db.execute(stmt)
    return result.rowcount > 0

def delete_quarantined_model(db: Connection, quarantine_id: int) -> bool:
    """Deletes a model from quarantine. Returns True if deleted."""
    stmt = quarantined_models_table.delete().where(quarantined_models_table.c.id == quarantine_id)
    result = db.execute(stmt)
    return result.rowcount > 0

def unquarantine_data_point(db: Connection, quarantine_id: int) -> bool:
    """
    Moves a quarantined data point to the main dataset table and deletes it from quarantine.
    This is a transactional operation.
    """
    # 1. Fetch the quarantined item
    item = get_quarantined_data_point_details(db, quarantine_id)
    if not item:
        return False # Not found

    # 2. Add it to the main dataset
    # This will raise ValueError if dataset or schema is incorrect, which will rollback the transaction.
    data_manager.add_data_to_dataset(
        db,
        dataset_name=item['dataset_name'],
        data_point=item['data'],
        signature=item['signature'],
        signer_id=item['signer_id']
    )

    # 3. Delete from quarantine
    delete_quarantined_data_point(db, quarantine_id)

    return True

def unquarantine_model(db: Connection, quarantine_id: int) -> bool:
    """
    Moves a quarantined model to the main models table and deletes it from quarantine.
    This is a transactional operation.
    """
    # 1. Fetch the quarantined item
    item = get_quarantined_model_details(db, quarantine_id)
    if not item:
        return False # Not found

    # The model data is stored as a base64 string, need to decode it back to bytes
    model_data_bytes = base64.b64decode(item['model_data'])

    # 2. Add it to the main models table
    # This will raise ValueError if model/version exists, which will rollback the transaction.
    model_manager.add_model(
        db,
        model_id=item['model_id'],
        version=item['version'],
        model_data=model_data_bytes,
        signature=item['signature'],
        signer_id=item['signer_id']
    )

    # 3. Delete from quarantine
    delete_quarantined_model(db, quarantine_id)

    return True