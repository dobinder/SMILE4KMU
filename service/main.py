from typing import List, Dict, Any

from dotenv import load_dotenv
from contextlib import asynccontextmanager

from service.checks.validators import validate_model_payload
from shared.loader import load_extensions, filter_named, select_named
from shared.model_protection import ModelProtection
load_dotenv()  # Load environment variables from .env file
from fastapi import FastAPI, HTTPException, status, Query, Depends, Response
import base64

from service import data_manager, model_manager, schemas, security, database, quarantine_manager
# from service.checks.loader import load_checks_from_directory
from service.checks.base import DataQualityCheck, ModelQualityCheck
from service.config import get_protector_enabled, get_protector_name, get_enabled_model_checks, get_enabled_data_checks
from service.security import ClientInfo, require_role
from shared.pqcrypto import signed_data_object, signed_model_object
import logging
from pathlib import Path
import os

from fastapi.responses import JSONResponse

engine = database.engine
database.metadata.create_all(bind=engine)

# data_quality_checks: List[DataQualityCheck] = load_checks_from_directory("service.checks.data_checks", DataQualityCheck)
# model_quality_checks: List[ModelQualityCheck] = load_checks_from_directory("service.checks.model_checks", ModelQualityCheck)
data_quality_checks: List[DataQualityCheck] = filter_named(
    load_extensions("service.checks.data_checks", DataQualityCheck),
    get_enabled_data_checks(), "SMILE_ENABLED_DATA_CHECKS"
)
model_quality_checks: List[ModelQualityCheck] = filter_named(
    load_extensions("service.checks.model_checks", ModelQualityCheck),
    get_enabled_model_checks(), "SMILE_ENABLED_MODEL_CHECKS"
)
logging.info(f"Active data checks: {[check.name for check in data_quality_checks]}")
logging.info(f"Active model checks: {[check.name for check in model_quality_checks]}")


# SMILE_PROTECTOR_ENABLED is the master switch and wins outright: when it is
# off, a leftover SMILE_PROTECTOR name is ignored rather than being an error.
if get_protector_enabled():
    protectors = load_extensions("shared.model_protector", ModelProtection)
    model_protector = select_named(protectors, get_protector_name(), "SMILE_PROTECTOR")
else:
    model_protector = None

if model_protector:
    logging.info(f"Server-side model protection active: {model_protector.__class__.__name__}")
    # Protectors that use the PKI keys need to know which identity the server runs as
    # (SMILE_IDENTITY = name of the server certificate) and where the certificates are
    # (next to the CA certificate).
    if os.environ.get("SMILE_IDENTITY") and os.environ.get("CA_CERT_PATH"):
        model_protector.bind_identity(Path(os.environ["CA_CERT_PATH"]).parent, os.environ["SMILE_IDENTITY"])
else:
    logging.info("Server-side model protection inactive")

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Manages the application's lifespan. This function is called once on startup
    and once on shutdown.
    """
    # Startup Logic
    logging.info("Running startup tasks for quality checks...")
    all_checks = data_quality_checks + model_quality_checks
    for check in all_checks:
        try:
            check.start()
            logging.info(f"Successfully started check: {check.name}")
        except Exception as e:
            logging.error(f"Error starting check '{check.name}': {e}", exc_info=True)
    
    yield 
    
    # Shutdown Logic
    logging.info("Running shutdown tasks for quality checks...")
    all_checks = data_quality_checks + model_quality_checks
    for check in all_checks:
        try:
            check.stop()
            logging.info(f"Successfully stopped check: {check.name}")
        except Exception as e:
            logging.error(f"Error stopping check '{check.name}': {e}", exc_info=True)

    if model_protector:
        try:
            model_protector.stop()
            logging.info("Model protector stopped.")
        except Exception as e:
            logging.error(f"Error stopping protector: {e}", exc_info=True)

app = FastAPI(
    title="Machine Learning Data Service",
    description="A service to manage datasets and data points for ML projects.",
    version="0.1.0",
    lifespan=lifespan
)

@app.post(
    "/datasets",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(security.require_role("manage_datasets"))])
def create_dataset(dataset: schemas.DatasetCreate, client: security.ClientInfo = Depends(security.get_client_info)):
    """
    Creates a new dataset. A new table will be created in the database
    with the specified name and columns.
    """
    try:
        with engine.begin() as conn:
            data_manager.create_dataset_table(conn, name=dataset.name, columns=dataset.columns)
        return {"message": f"Dataset '{dataset.name}' created successfully."}
    except (ValueError, TypeError) as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        # Catch-all for other potential DB errors
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"An unexpected database error occurred: {e}")

@app.get(
    "/datasets",
    response_model=List[schemas.DatasetInfo],
    dependencies=[Depends(security.require_role("read_data"))])
def get_all_datasets(client: security.ClientInfo = Depends(security.get_client_info)):
    """Lists all available datasets and their schemas."""
    with engine.connect() as conn:
        return data_manager.list_datasets(conn)

@app.get(
    "/datasets/{dataset_name}",
    response_model=schemas.DatasetInfo,
    dependencies=[Depends(security.require_role("read_data"))])
def get_dataset_details(dataset_name: str, client: security.ClientInfo = Depends(security.get_client_info)):
    """Retrieves the schema for a specific dataset."""
    with engine.connect() as conn:
        schema = data_manager.get_dataset_schema(conn, dataset_name)
        if not schema:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Dataset '{dataset_name}' not found.")
        return {"name": dataset_name, "columns": schema}

@app.delete(
    "/datasets/{dataset_name}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(security.require_role("manage_datasets"))])
def delete_dataset(dataset_name: str, client: security.ClientInfo = Depends(security.get_client_info)):
    """
    Deletes a dataset. This will permanently remove the dataset's schema
    and all associated data points.
    """
    try:
        with engine.begin() as conn:
            data_manager.delete_dataset(conn, dataset_name)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"An unexpected database error occurred: {e}")


@app.post(
    "/datasets/{dataset_name}/data",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(security.require_role("write_data"))])
def add_data_point(dataset_name: str, data_point: schemas.DataPointCreate, client: security.ClientInfo = Depends(security.get_client_info)):
    """
    Adds a new data point to the specified dataset.
    The data point's signature will be verified before insertion.
    """
    # 1. Verify signature
    if not security.verify_signature(
        data=signed_data_object(dataset_name, data_point.data),
        signature_b64=data_point.signature,
        public_key=client.signing_keys
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid signature for the provided data.",
        )

    # 2. Run data quality checks
    failed_checks = []
    for check in data_quality_checks:
        passed, reason = check.check(data_point.data)
        if not passed:
            failed_checks.append(f"{check.name}: {reason}")

    if failed_checks:
        with engine.begin() as conn:
            quarantine_manager.add_quarantined_data_point(
                conn, dataset_name, data_point.data, data_point.signature, client.common_name, "; ".join(failed_checks)
            )
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content=schemas.DataPointAddResult(
                status="quarantined",
                reason=f"Data point failed quality checks: {'; '.join(failed_checks)}",
                data=data_point.data
            ).model_dump()
        )

    # 2. Add data to the database, including the signer's identity
    try:
        with engine.begin() as conn:
            data_manager.add_data_to_dataset(conn, dataset_name, data_point.data, data_point.signature, client.common_name)
        return schemas.DataPointAddResult(
            status="added",
            message=f"Data point added to '{dataset_name}' successfully."
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))
    

@app.post(
    "/datasets/{dataset_name}/data/batch",
    status_code=status.HTTP_201_CREATED,
    response_model=schemas.DataPointBatchResponse, # Add response_model
    dependencies=[Depends(security.require_role("write_data"))])
def add_data_points_batch(
    dataset_name: str, batch: schemas.DataPointCreateBatch, client: security.ClientInfo = Depends(security.get_client_info)
):
    """Adds a batch of new data points to the specified dataset."""
    valid_items = []
    quarantined_items_for_response: List[schemas.QuarantinedDataPointDetail] = [] # For structured response
    quarantined_items_for_db = [] # For DB insertion

    for item in batch.items:
        # Signature verification
        if not security.verify_signature(
            data=signed_data_object(dataset_name, item.data),
            signature_b64=item.signature,
            public_key=client.signing_keys
        ):
            quarantined_items_for_response.append(schemas.QuarantinedDataPointDetail(
                data=item.data,
                reason="Invalid signature for the provided data."
            ))
            quarantined_items_for_db.append({
                "original_item": item,
                "reason": "Invalid signature for the provided data."
            })
            continue # Skip quality checks if signature is invalid

        # Run data quality checks
        failed_checks = []
        for check in data_quality_checks:
            passed, reason = check.check(item.data)
            if not passed:
                failed_checks.append(f"{check.name}: {reason}")

        if failed_checks:
            quarantined_items_for_response.append(schemas.QuarantinedDataPointDetail(
                data=item.data,
                reason="; ".join(failed_checks)
            ))
            quarantined_items_for_db.append({
                "original_item": item,
                "reason": "; ".join(failed_checks)
            })
        else:
            valid_items.append(item)

    if not valid_items and not quarantined_items_for_db:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No data points provided in the batch.")

    try:
        with engine.begin() as conn:
            if valid_items:
                data_manager.add_data_to_dataset_batch(conn, dataset_name, valid_items, client.common_name)
            for item_info in quarantined_items_for_db:
                original_item = item_info["original_item"]
                quarantine_manager.add_quarantined_data_point(
                    conn, dataset_name, original_item.data, original_item.signature, client.common_name, item_info["reason"]
                )

        message_parts = []
        if valid_items:
            message_parts.append(f"{len(valid_items)} data points added to '{dataset_name}' successfully.")
        if quarantined_items_for_db:
            message_parts.append(f"{len(quarantined_items_for_db)} data points failed quality checks and were quarantined.")

        return schemas.DataPointBatchResponse(
            added_count=len(valid_items),
            quarantined_count=len(quarantined_items_for_db),
            quarantined_details=quarantined_items_for_response,
            message=" ".join(message_parts)
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"An unexpected error occurred during batch processing: {e}")


@app.get(
    "/datasets/{dataset_name}/data",
    response_model=List[Dict[str, Any]],
    dependencies=[Depends(security.require_role("read_data"))])
def get_data_points(
    dataset_name: str,
    skip: int = 0,
    limit: int = Query(default=100, lte=1000),
    include_metadata: bool = False,
    client: security.ClientInfo = Depends(security.get_client_info)):
    """Retrieves data points from a dataset with pagination."""
    try:
        with engine.connect() as conn:
            return data_manager.list_data_points(conn, dataset_name, skip, limit, include_metadata)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))

@app.get(
    "/datasets/{dataset_name}/data/{point_id}",
    response_model=Dict[str, Any],
    dependencies=[Depends(security.require_role("read_data"))])
def get_data_point(dataset_name: str, point_id: int, client: security.ClientInfo = Depends(security.get_client_info)):
    """Retrieves a single data point by its ID."""
    with engine.connect() as conn:
        point = data_manager.get_data_point(conn, dataset_name, point_id)
        if not point:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Data point with ID {point_id} not found.")
        return point

@app.put(
    "/datasets/{dataset_name}/data/{point_id}",
    response_model=Dict[str, Any],
    dependencies=[Depends(security.require_role("write_data"))])
def update_data_point(
    dataset_name: str,
    point_id: int,
    data_update: schemas.DataPointUpdate,
    client: security.ClientInfo = Depends(security.get_client_info)
):
    """Updates a data point."""
    if not security.verify_signature(
        data=signed_data_object(dataset_name, data_update.data),
        signature_b64=data_update.signature,
        public_key=client.signing_keys
    ):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid signature.")

    # Run the same data quality checks as add_data_point so an update cannot be
    # used to slip past the checks that creation enforces. On failure the
    # proposed data is quarantined and the stored point is left unchanged.
    failed_checks = []
    for check in data_quality_checks:
        passed, reason = check.check(data_update.data)
        if not passed:
            failed_checks.append(f"{check.name}: {reason}")

    if failed_checks:
        with engine.begin() as conn:
            quarantine_manager.add_quarantined_data_point(
                conn, dataset_name, data_update.data, data_update.signature, client.common_name, "; ".join(failed_checks)
            )
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content=schemas.DataPointAddResult(
                status="quarantined",
                reason=f"Data point update failed quality checks: {'; '.join(failed_checks)}",
                data=data_update.data
            ).model_dump()
        )

    try:
        with engine.begin() as conn:
            updated_point = data_manager.update_data_point(conn, dataset_name, point_id, data_update.data, data_update.signature, client.common_name)
            if not updated_point:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Data point with ID {point_id} not found.")
            return updated_point
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

@app.delete(
    "/datasets/{dataset_name}/data/{point_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(security.require_role("write_data"))])
def delete_data_point(dataset_name: str, point_id: int, client: security.ClientInfo = Depends(security.get_client_info)):
    """Deletes a data point."""
    with engine.begin() as conn:
        deleted = data_manager.delete_data_point(conn, dataset_name, point_id)
        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Data point with ID {point_id} not found in dataset '{dataset_name}'.",
            )
        



# Model Management Endpoints

@app.post("/models/{model_id}/{version}", status_code=status.HTTP_201_CREATED, tags=["Models"])
def add_new_model(
    # Default success status, but can return 202 for quarantined
    model_id: str,
    version: str,
    payload: schemas.ModelCreate,
    client: ClientInfo = Depends(require_role("write_model")),
):
    """
    Upload a new version of a model.
    The model data must be base64-encoded pickled bytes.
    The request body must be signed by the client's certificate.
    """

    # 1. Decode model bytes
    try:
        model_bytes = base64.b64decode(payload.model_data_b64)
    except (ValueError, TypeError) as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid base64 data: {e}")

    # 2. Verify signature against the raw bytes of the model
    if not security.verify_signature(
        data=signed_model_object(model_id, version, payload.model_data_b64),
        signature_b64=payload.signature,
        public_key=client.signing_keys
    ):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid signature for model data.")

    # 3. Validation and modular model checks
    is_valid, errors = validate_model_payload(
        model_bytes, 
        model_protector, 
        model_quality_checks
    )

    if not is_valid:
        error_msg = "; ".join(errors)
        with engine.begin() as db:
            quarantine_manager.add_quarantined_model(
                db, model_id, version, model_bytes, payload.signature, client.common_name, error_msg
            )
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content=schemas.ModelAddResult(
                status="quarantined",
                reason=f"Model failed quality checks: {error_msg}",
                model_id=model_id, version=version
            ).model_dump()
        )
    
    # 4. Add model to the database
    try:
        new_model_metadata = None
        with engine.begin() as db:
            model_manager.add_model( # The 'db' here is the connection from the 'with' statement
                db=db,
                model_id=model_id,
                version=version,
                model_data=model_bytes,
                signature=payload.signature,
                signer_id=client.common_name
            )
            # Fetch the metadata to get the creation timestamp
            new_model_metadata = model_manager.get_model_metadata(db, model_id, version)

        return schemas.ModelAddResult(status="added", message=f"Model '{model_id}' version '{version}' added successfully.", created_at=new_model_metadata.get("created_at"))
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Failed to add model: {e}")


@app.get("/models", tags=["Models"])
def get_all_models(
    _: ClientInfo = Depends(security.get_client_info), # Use _ as client is not used, but we still need auth
):
    """Lists all models and their available versions."""
    with engine.connect() as db:
        return model_manager.list_all_models(db)


@app.get("/models/{model_id}", tags=["Models"])
def get_model_versions(
    model_id: str,
    _: ClientInfo = Depends(security.get_client_info),
):
    """Lists all versions for a specific model."""
    with engine.connect() as db:
        versions = model_manager.list_model_versions(db, model_id)
        if versions is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Model '{model_id}' not found.")
        return versions


@app.get("/models/{model_id}/{version}", response_model=schemas.ModelDownload, tags=["Models"])
def download_model(
    model_id: str,
    version: str,
    client: ClientInfo = Depends(require_role("read_model")),
):
    """Downloads a specific model version, including its data and signature."""
    with engine.connect() as db:
        model_data = model_manager.get_model_for_download(db, model_id, version)
        if not model_data:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Model '{model_id}' version '{version}' not found.")
        # The server simply returns the data as stored, including the original
        # uploader's signature. The client is responsible for verification.
        return model_data


@app.delete("/models/{model_id}/{version}", status_code=status.HTTP_204_NO_CONTENT, tags=["Models"])
def remove_model(
    model_id: str,
    version: str,
    client: ClientInfo = Depends(require_role("write_model")),
):
    """Deletes a specific model version."""
    with engine.begin() as db:
        if not model_manager.delete_model(db, model_id, version):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Model '{model_id}' version '{version}' not found.")


# Quarantine Management Endpoints

@app.get("/quarantine/data", response_model=List[schemas.QuarantinedDataPointInfo], tags=["Quarantine"])
def get_quarantined_data_points(
    client: ClientInfo = Depends(require_role("manage_quarantine"))
):
    """Lists all quarantined data points (metadata only)."""
    with engine.connect() as db:
        return quarantine_manager.list_quarantined_data_points(db)

@app.get("/quarantine/models", response_model=List[schemas.QuarantinedModelInfo], tags=["Quarantine"])
def get_quarantined_models(
    client: ClientInfo = Depends(require_role("manage_quarantine"))
):
    """Lists all quarantined models (metadata only)."""
    with engine.connect() as db:
        return quarantine_manager.list_quarantined_models(db)

@app.get("/quarantine/data/{quarantine_id}", response_model=schemas.QuarantinedDataPointDetailResponse, tags=["Quarantine"])
def get_quarantined_data_point_details(
    quarantine_id: int,
    client: ClientInfo = Depends(require_role("manage_quarantine"))
):
    """Gets full details for a single quarantined data point."""
    with engine.connect() as db:
        details = quarantine_manager.get_quarantined_data_point_details(db, quarantine_id)
        if not details:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quarantined data point not found.")
        return details

@app.get("/quarantine/models/{quarantine_id}", response_model=schemas.QuarantinedModelDetailResponse, tags=["Quarantine"])
def get_quarantined_model_details(
    quarantine_id: int,
    client: ClientInfo = Depends(require_role("manage_quarantine"))
):
    """Gets details for a single quarantined model (does not include model data)."""
    with engine.connect() as db:
        details = quarantine_manager.get_quarantined_model_details(db, quarantine_id)
        if not details:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quarantined model not found.")
        return details

@app.post("/quarantine/data/{quarantine_id}/unquarantine", status_code=status.HTTP_200_OK, tags=["Quarantine"])
def unquarantine_data_point(
    quarantine_id: int,
    client: ClientInfo = Depends(require_role("manage_quarantine"))
):
    """Moves a quarantined data point to its target dataset."""
    try:
        with engine.begin() as db:
            success = quarantine_manager.unquarantine_data_point(db, quarantine_id)
            if not success:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quarantined data point not found.")
        return {"message": "Data point successfully unquarantined and added to dataset."}
    except ValueError as e:
        # e.g., dataset not found, or data doesn't match schema anymore
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Could not unquarantine data point: {e}")
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"An unexpected error occurred: {e}")

@app.post("/quarantine/models/{quarantine_id}/unquarantine", status_code=status.HTTP_200_OK, tags=["Quarantine"])
def unquarantine_model(
    quarantine_id: int,
    client: ClientInfo = Depends(require_role("manage_quarantine"))
):
    """Moves a quarantined model to the main model registry."""
    try:
        with engine.begin() as db:
            success = quarantine_manager.unquarantine_model(db, quarantine_id)
            if not success:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quarantined model not found.")
        return {"message": "Model successfully unquarantined and added to registry."}
    except ValueError as e:
        # e.g., model version already exists in the main table
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Could not unquarantine model: {e}")
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"An unexpected error occurred: {e}")

@app.delete("/quarantine/data/{quarantine_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["Quarantine"])
def delete_quarantined_data_point(
    quarantine_id: int,
    client: ClientInfo = Depends(require_role("manage_quarantine"))
):
    """Permanently deletes a quarantined data point."""
    with engine.begin() as db:
        if not quarantine_manager.delete_quarantined_data_point(db, quarantine_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quarantined data point not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)

@app.delete("/quarantine/models/{quarantine_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["Quarantine"])
def delete_quarantined_model(
    quarantine_id: int,
    client: ClientInfo = Depends(require_role("manage_quarantine"))
):
    """Permanently deletes a quarantined model."""
    with engine.begin() as db:
        if not quarantine_manager.delete_quarantined_model(db, quarantine_id):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Quarantined model not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
