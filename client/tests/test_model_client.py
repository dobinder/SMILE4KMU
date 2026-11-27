import pytest
from pathlib import Path
import yaml
import logging

# Import fixtures and client from other test files and the app itself
from client.tests.test_client import CRYPTO_DIR
from client import SMILEClient, APIError

class MockModel:
    """A simple mock model for testing serialization and execution."""

    def __init__(self, factor=2):
        self.factor = factor

    def multiply(self, x: int) -> int:
        return x * self.factor

# --- Load Client Names from Config ---
try:
    CONFIG_PATH = CRYPTO_DIR / "config.yaml"
    with open(CONFIG_PATH, "r") as f:
        crypto_config = yaml.safe_load(f)

    CONTRIBUTOR_CLIENT_NAME = "model_writer_1"
    ADMIN_CLIENT_NAME = "model_writer_1"
    USER_CLIENT_NAME = "data_reader_1" # This client has 'read_model' role
    SERVER_CN = crypto_config.get("server", {}).get("common_name", "localhost")

except (FileNotFoundError, yaml.YAMLError) as e:
    pytest.fail(f"Failed to load client configuration from crypto_setup/config.yaml: {e}")


@pytest.fixture(scope="module")
def contributor_client():
    """A client with model contribution permissions."""
    return SMILEClient(identity_name=CONTRIBUTOR_CLIENT_NAME, crypto_dir=str(CRYPTO_DIR / "certs"))

@pytest.fixture(scope="module")
def user_client():
    """A client with model usage permissions."""
    return SMILEClient(identity_name=USER_CLIENT_NAME, crypto_dir=str(CRYPTO_DIR / "certs"))

@pytest.fixture(scope="module")
def admin_client():
    """A client with model admin permissions."""
    return SMILEClient(identity_name=ADMIN_CLIENT_NAME, crypto_dir=str(CRYPTO_DIR / "certs"))

def test_model_lifecycle_e2e(contributor_client: SMILEClient, user_client: SMILEClient, admin_client: SMILEClient):
    """End-to-end test for the model management lifecycle."""
    model_id = "e2e-test-model"
    version = "v1.0"
    model_instance = MockModel(factor=50)

    # Ensure model doesn't exist before starting
    admin_client.models.delete(model_id, version)

    # 1. User (who lacks 'write_model' role) tries to add a model (should fail)
    with pytest.raises(APIError) as excinfo:
        user_client.models.add(model_id, version, model_instance)
    assert excinfo.value.status_code == 403

    # 2. Contributor adds a model (should succeed)
    result = contributor_client.models.add(model_id, version, model_instance)
    assert result["message"] == f"Model '{model_id}' version '{version}' added successfully."

    # 3. List all models and verify it's there
    all_models = user_client.models.list()
    found_model = next((m for m in all_models if m['model_id'] == model_id), None)
    assert found_model is not None
    assert found_model['versions'][0]['version'] == version

    # 4. Download and deserialize the model
    local_model = user_client.models.get(model_id, version)
    # deactivated; due to model protection we can't compare the object directly
    # test case is covered in e2e model test instead
    # assert isinstance(local_model._model_object, MockModel)

    # 5. Call a function on the local model object
    call_result = local_model.multiply(10)
    assert call_result == 500  # 10 * 50

    # 6. Admin deletes the model (should succeed)
    assert admin_client.models.delete(model_id, version) is True

    # 7. Verify deletion
    assert user_client.models.get(model_id, version) is None