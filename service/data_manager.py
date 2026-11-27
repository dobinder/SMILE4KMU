import json
from typing import List, Dict, Any

import sqlalchemy
from sqlalchemy.engine import Connection, Row
from sqlalchemy.sql import text

from service.schemas import ColumnDefinition, DataPointCreate
from service.database import metadata, _row_to_dict, datasets_table

# CRUD Operations for data managment

# Mapping from our simple types to SQLAlchemy types
TYPE_MAPPING = {
    "string": sqlalchemy.String,
    "integer": sqlalchemy.Integer,
    "float": sqlalchemy.Float,
    "boolean": sqlalchemy.Boolean,
    "datetime": sqlalchemy.DateTime,
}

def get_dataset_schema(db: Connection, dataset_name: str) -> List[Dict]:
    """Fetches the schema for a given dataset from the master table."""
    query = datasets_table.select().where(datasets_table.c.name == dataset_name)
    result = db.execute(query).fetchone()
    if result:
        return json.loads(result.schema_json)
    return None

def list_datasets(db: Connection) -> List[Dict]:
    """Lists all datasets in the master table."""
    query = datasets_table.select()
    results = db.execute(query).fetchall()
    return [
        {"name": row.name, "columns": json.loads(row.schema_json)} for row in results
    ]

def create_dataset_table(db: Connection, name: str, columns: List[ColumnDefinition]):
    """
    Creates a new table for a dataset and records its schema in the master table.
    """
    # Check if dataset exists first (outside transaction)
    if get_dataset_schema(db, name) is not None:
        raise ValueError(f"Dataset '{name}' already exists.")

    # Prepare the schema data
    schema_to_store = [col.model_dump() for col in columns]

    # Insert schema record
    stmt = datasets_table.insert().values(
        name=name, schema_json=json.dumps(schema_to_store)
    )
    db.execute(stmt)

    # Create the actual table (DDL operations)
    table_columns = [
        sqlalchemy.Column("id", sqlalchemy.Integer, primary_key=True, index=True),
    ]

    # TODO: Handle conflict of column names with metadata table, rename or return exception
    for col in columns:
        sql_type = TYPE_MAPPING.get(col.dtype.lower())
        if not sql_type:
            raise TypeError(f"Unsupported data type: '{col.dtype}'")
        table_columns.append(sqlalchemy.Column(col.name, sql_type))

    # Add metadata
    table_columns.extend([
        sqlalchemy.Column("signer_id", sqlalchemy.String, nullable=False),
        sqlalchemy.Column("signature", sqlalchemy.String, nullable=False),
        sqlalchemy.Column("created_at", sqlalchemy.DateTime, server_default=sqlalchemy.func.now()),
    ])
    new_table = sqlalchemy.Table(name, sqlalchemy.MetaData(), *table_columns)
    new_table.create(db)

def delete_dataset(db: Connection, dataset_name: str):
    """Deletes a dataset's table and its entry in the master table."""
    # Check if dataset exists first
    if get_dataset_schema(db, dataset_name) is None:
        raise ValueError(f"Dataset '{dataset_name}' not found.")

    # Delete the record from the master table
    stmt = datasets_table.delete().where(datasets_table.c.name == dataset_name)
    db.execute(stmt)

    data_table = sqlalchemy.Table(dataset_name, sqlalchemy.MetaData())
    data_table.drop(db)

def add_data_to_dataset(db: Connection, dataset_name: str, data_point: Dict[str, Any], signature: str, signer_id: str):
    """Inserts a new data point into a dataset's table."""
    schema = get_dataset_schema(db, dataset_name)
    if not schema:
        raise ValueError(f"Dataset '{dataset_name}' not found.")

    schema_columns = {col['name'] for col in schema}
    incoming_columns = set(data_point.keys())
    if schema_columns != incoming_columns:
        raise ValueError(f"Data columns {incoming_columns} do not match dataset schema {schema_columns}")

    target_table = sqlalchemy.Table(dataset_name, sqlalchemy.MetaData(), autoload_with=db)

    insert_data = data_point.copy()
    insert_data['signature'] = signature # signature is already verified
    insert_data['signer_id'] = signer_id

    stmt = target_table.insert().values(**insert_data)
    db.execute(stmt)

def add_data_to_dataset_batch(db: Connection, dataset_name: str, items: List[DataPointCreate], signer_id: str):
    """Inserts a batch of new data points into a dataset's table using a single bulk insert."""
    schema = get_dataset_schema(db, dataset_name)
    if not schema:
        raise ValueError(f"Dataset '{dataset_name}' not found.")

    schema_columns = {col['name'] for col in schema}
    target_table = sqlalchemy.Table(dataset_name, sqlalchemy.MetaData(), autoload_with=db)

    insert_values = []
    for item in items:
        incoming_columns = set(item.data.keys())
        if schema_columns != incoming_columns:
            raise ValueError(f"Data columns {incoming_columns} do not match dataset schema {schema_columns}")

        insert_data = item.data.copy()
        insert_data['signature'] = item.signature  # signature is already verified
        insert_data['signer_id'] = signer_id
        insert_values.append(insert_data)

    # Execute bulk insert
    if insert_values:
        stmt = target_table.insert()
        db.execute(stmt, insert_values)

def list_data_points(db: Connection, dataset_name: str, skip: int, limit: int, include_metadata: bool = False) -> List[Dict]:
    """Retrieves a paginated list of data points from a dataset."""
    if get_dataset_schema(db, dataset_name) is None:
        raise ValueError(f"Dataset '{dataset_name}' not found.")

    target_table = sqlalchemy.Table(dataset_name, sqlalchemy.MetaData(), autoload_with=db)
    query = target_table.select().offset(skip).limit(limit)
    rows = db.execute(query).fetchall()
    
    results = [_row_to_dict(row) for row in rows]

    if not include_metadata:
        for res in results:
            res.pop("id", None)
            res.pop("signature", None)
            res.pop("signer_id", None)
            res.pop("created_at", None)
            
    return results

def get_data_point(db: Connection, dataset_name: str, point_id: int) -> Dict[str, Any]:
    """Retrieves a single data point by its ID."""
    if get_dataset_schema(db, dataset_name) is None:
        raise ValueError(f"Dataset '{dataset_name}' not found.")

    target_table = sqlalchemy.Table(dataset_name, sqlalchemy.MetaData(), autoload_with=db)
    query = target_table.select().where(target_table.c.id == point_id)
    result = db.execute(query).fetchone()
    return _row_to_dict(result)

def update_data_point(db: Connection, dataset_name: str, point_id: int, data: Dict[str, Any], signature: str, signer_id: str) -> Dict[str, Any]:
    """Updates a data point by its ID."""
    if get_dataset_schema(db, dataset_name) is None:
        raise ValueError(f"Dataset '{dataset_name}' not found.")

    target_table = sqlalchemy.Table(dataset_name, sqlalchemy.MetaData(), autoload_with=db)
    update_data = data.copy()
    update_data['signature'] = signature
    update_data['signer_id'] = signer_id

    stmt = target_table.update().where(target_table.c.id == point_id).values(**update_data)
    result = db.execute(stmt)

    if result.rowcount == 0:
        return None # Indicate that the row was not found to be updated

    # Fetch the updated row
    query = target_table.select().where(target_table.c.id == point_id)
    updated_row = db.execute(query).fetchone()
    return _row_to_dict(updated_row)

def delete_data_point(db: Connection, dataset_name: str, point_id: int) -> bool:
    """Deletes a data point by its ID. Returns True if deleted, False otherwise."""
    if get_dataset_schema(db, dataset_name) is None:
        raise ValueError(f"Dataset '{dataset_name}' not found.")

    target_table = sqlalchemy.Table(dataset_name, sqlalchemy.MetaData(), autoload_with=db)

    stmt = target_table.delete().where(target_table.c.id == point_id)
    result = db.execute(stmt)
    return result.rowcount > 0
