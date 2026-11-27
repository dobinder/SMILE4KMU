import pytest
from fastapi.testclient import TestClient
import base64
import pickle

from service import database, quarantine_manager
from shared.pqcrypto import signed_data_object
from service.tests.test_main import client, mock_client_info, test_private_key, generate_test_signature, override_security_dependency
from service.tests.test_model_manager import MockModel, create_signed_model


@pytest.fixture(scope="module", autouse=True)
def setup_quarantine_tables():
    """Ensure all required tables exist for the tests."""
    database.metadata.create_all(bind=database.engine)
    yield


@pytest.fixture(scope="function", autouse=True)
def manage_quarantine_role(mock_client_info):
    """Override security to grant quarantine management role."""
    if "manage_quarantine" not in mock_client_info.roles:
        mock_client_info.roles.append("manage_quarantine")
        yield
        mock_client_info.roles.remove("manage_quarantine")


@pytest.fixture(autouse=True)
def clear_quarantine_tables():
    """Clear quarantine tables before each test function."""
    with database.engine.begin() as conn:
        conn.execute(database.quarantined_data_points_table.delete())
        conn.execute(database.quarantined_models_table.delete())


def test_quarantine_data_point_lifecycle(client: TestClient, test_private_key):
    """
    Tests the full lifecycle of a quarantined data point:
    List (empty) -> Add (manually) -> List -> Get Details -> Unquarantine -> Verify
    """
    dataset_name = "test_quarantine_dataset"
    # Ensure the target dataset exists for unquarantining
    client.post("/datasets", json={"name": dataset_name, "columns": [{"name": "value", "dtype": "integer"}]})

    # 1. List quarantined data points (should be empty)
    response = client.get("/quarantine/data")
    assert response.status_code == 200
    assert response.json() == []

    # 2. Manually add a data point to quarantine for testing
    data = {"value": 123}
    signature = generate_test_signature(signed_data_object(dataset_name, data), test_private_key)
    with database.engine.begin() as conn:
        quarantine_manager.add_quarantined_data_point(
            conn, dataset_name, data, signature, "test_client", "Manual test entry"
        )

    # 3. List again, should have one item
    response = client.get("/quarantine/data")
    assert response.status_code == 200
    items = response.json()
    assert len(items) == 1
    assert items[0]["dataset_name"] == dataset_name
    assert items[0]["quarantine_reason"] == "Manual test entry"
    quarantine_id = items[0]["id"]

    # 4. Get details of the specific item
    response = client.get(f"/quarantine/data/{quarantine_id}")
    assert response.status_code == 200
    details = response.json()
    assert details["data"] == data
    assert details["signature"] == signature

    # 5. Unquarantine the item
    response = client.post(f"/quarantine/data/{quarantine_id}/unquarantine")
    assert response.status_code == 200
    assert "successfully unquarantined" in response.json()["message"]

    # 6. Verify it's gone from quarantine
    response = client.get("/quarantine/data")
    assert response.status_code == 200
    assert response.json() == []

    # 7. Verify it's in the main dataset
    response = client.get(f"/datasets/{dataset_name}/data")
    assert response.status_code == 200
    main_data = response.json()
    assert len(main_data) == 1
    assert main_data[0]["value"] == 123

    # Cleanup dataset
    client.delete(f"/datasets/{dataset_name}")


def test_quarantine_model_lifecycle(client: TestClient, test_private_key):
    """
    Tests the full lifecycle of a quarantined model:
    Add (manually) -> List -> Delete -> Verify
    """
    model_id = "quarantine-test-model"
    version = "v0.1"
    model_instance = MockModel(factor=99)
    model_bytes = pickle.dumps(model_instance)
    signed_payload = create_signed_model(model_instance, test_private_key, model_id, version)

    # 1. Manually add a model to quarantine for testing
    with database.engine.begin() as conn:
        quarantine_manager.add_quarantined_model(
            conn, model_id, version, model_bytes, signed_payload["signature"], "test_client", "Bad mock model"
        )

    # 2. List quarantined models, should have one
    response = client.get("/quarantine/models")
    assert response.status_code == 200
    items = response.json()
    assert len(items) == 1
    assert items[0]["model_id"] == model_id
    assert items[0]["version"] == version
    assert items[0]["signer_id"] == "test_client"
    quarantine_id = items[0]["id"]

    # 3. Get details (should not include model data)
    response = client.get(f"/quarantine/models/{quarantine_id}")
    assert response.status_code == 200
    details = response.json()
    assert details["model_id"] == model_id
    assert details["signer_id"] == "test_client"
    assert "model_data" not in details

    # 4. Delete the quarantined model
    response = client.delete(f"/quarantine/models/{quarantine_id}")
    assert response.status_code == 204

    # 5. Verify it's gone from quarantine
    response = client.get("/quarantine/models")
    assert response.status_code == 200
    assert response.json() == []

    response = client.get(f"/quarantine/models/{quarantine_id}")
    assert response.status_code == 404