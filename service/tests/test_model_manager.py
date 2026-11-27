import os
import pickle
import base64

import pytest
from fastapi.testclient import TestClient

# Use the main test setup from test_main
from shared.loader import load_extensions
from shared.model_protection import ModelProtection
from shared.pqcrypto import signed_model_object
from test_main import client, mock_client_info, override_security_dependency, test_private_key, generate_test_signature

# Use absolute imports from the project root
from service import model_manager, database

class MockModel:
    """A simple mock model for testing serialization and execution."""

    def __init__(self, factor=2):
        self.factor = factor

    def multiply(self, x: int) -> int:
        return x * self.factor



# This fixture ensures the _models table is created in the test database
# It will run once for this test module.
@pytest.fixture(scope="module", autouse=True)
def setup_model_table():
    database.metadata.create_all(bind=database.engine)
    yield
    # The teardown (dropping tables/removing db file) is handled in test_main.py



def create_signed_model(model_instance, private_key, model_id, version):
    """Helper to pickle, encode, and sign a model instance."""
    model_bytes = pickle.dumps(model_instance)
    model_data_b64 = base64.b64encode(model_bytes).decode('utf-8')
    signature = generate_test_signature(signed_model_object(model_id, version, model_data_b64), private_key)
    return {"model_data_b64": model_data_b64, "signature": signature}


# We need to override the roles for the model tests
@pytest.fixture(scope="module", autouse=True)
def override_model_security_dependency(mock_client_info):
    """Override the security dependency for all tests in this module."""
    mock_client_info.roles.extend(["write_model", "read_model"])
    yield
    # Clean up by removing the added roles
    mock_client_info.roles.remove("write_model")
    mock_client_info.roles.remove("read_model")


def test_model_api_lifecycle(client: TestClient, test_private_key):
    """
    Tests the full lifecycle of a model via the API:
    Add -> List -> Download -> Delete
    """
    model_id = "api-test-model"
    version = "v1.0.0"
    model_instance = MockModel(factor=20)

    # Clean up before starting to ensure a clean slate
    client.delete(f"/models/{model_id}/{version}")

    # 1. Use the protector the SERVER actually has active (None when protection
    # is disabled or no protector is selected). Gating on this instead of what is
    # merely present on disk keeps the test in sync with the server's real
    # enforcement now that there is no default protector.
    import service.main
    protector = service.main.model_protector

    # --- SCENARIO A: The "Security Failure" (If protector exists) ---
    if protector:
        # Send a PLAIN model when the server expects a PROTECTED one
        plain_payload = create_signed_model(model_instance, test_private_key, model_id, version)
        response = client.post(f"/models/{model_id}/{version}", json=plain_payload)
        
        # The server should catch the b'\xfb' error (or similar) and quarantine it
        assert response.status_code == 202
        assert response.json()["status"] == "quarantined"
        assert "PickleScanCheck" in response.json()["reason"]
        print("Success: Server correctly quarantined an unprotected model.")

    # --- SCENARIO B: The "Happy Path" (Protected) ---
    # Manually protect the model using the same logic as the server
    model_bytes = pickle.dumps(model_instance)
    if protector:
        # We use the internal protector to ensure the key matches perfectly
        model_bytes = protector.protect_model(model_bytes)
    
    # Sign and Send
    model_data_b64 = base64.b64encode(model_bytes).decode('utf-8')
    signed_payload = {
        "model_data_b64": model_data_b64,
        "signature": generate_test_signature(signed_model_object(model_id, version, model_data_b64), test_private_key)
    }

    response = client.post(f"/models/{model_id}/{version}", json=signed_payload)
    
    # This should now be 201 Created
    assert response.status_code == 201
    assert response.json()["status"] == "added"
    assert "successfully" in response.json()["message"]

    # Try to add the same model again (should conflict)
    response = client.post(f"/models/{model_id}/{version}", json=signed_payload)
    assert response.status_code == 409

    # 2. List all models and verify it's there
    response = client.get("/models")
    assert response.status_code == 200
    all_models = response.json()
    assert any(m['model_id'] == model_id for m in all_models)

    # 3. List versions for the specific model
    response = client.get(f"/models/{model_id}")
    assert response.status_code == 200
    versions = response.json()
    assert len(versions) == 1
    assert versions[0]['version'] == version
    assert versions[0]['signer_id'] == "test_client" # From mock_client_info

    # 4. Download the model
    response = client.get(f"/models/{model_id}/{version}")
    assert response.status_code == 200
    downloaded_payload = response.json()
    assert downloaded_payload['model_id'] == model_id
    assert downloaded_payload['signer_id'] == "test_client"
    
    downloaded_bytes = base64.b64decode(downloaded_payload['model_data_b64'])
    # 5. Adaptive Verification
    if protector:
        # CASE: Protector is active
        # We expect the bytes to be PROTECTED (not directly unpicklable)
        with pytest.raises(pickle.UnpicklingError):
            pickle.loads(downloaded_bytes)
        
        # Now, use our local protector instance to "unseal" it for verification
        # This proves the round-trip (Protect -> Upload -> Download -> Unprotect) works
        decrypted_bytes = protector.protect_model(downloaded_bytes) # XOR is its own inverse
        local_model = pickle.loads(decrypted_bytes)
    else:
        # CASE: No Protector
        # Bytes should be a standard pickle
        local_model = pickle.loads(downloaded_bytes)

    # Final Functional Check (Works for both cases once decrypted)
    assert isinstance(local_model, MockModel)
    assert local_model.multiply(10) == 200

    # 6. Delete the model
    response = client.delete(f"/models/{model_id}/{version}")
    assert response.status_code == 204

    # Verify deletion
    response = client.get(f"/models/{model_id}/{version}")
    assert response.status_code == 404