import pytest
import os
from client import SMILEClient, APIError
from pathlib import Path
import yaml
from xprocess import ProcessStarter
import logging

PROJECT_ROOT = Path(__file__).parent.parent.parent
#DB_PATH = PROJECT_ROOT / "test.db"
#os.environ['DATABASE_URL'] = f'sqlite:///{DB_PATH}'
CRYPTO_DIR = PROJECT_ROOT / "crypto_setup"

# --- Load Client Names from Config ---
try:
    CONFIG_PATH = CRYPTO_DIR / "config.yaml"

    with open(CONFIG_PATH, "r") as f:
        crypto_config = yaml.safe_load(f)

    def find_client_by_roles(required_roles: set, clients: list) -> str:
        """Finds the first client that has AT LEAST the specified roles."""
        for client in clients:
            if required_roles.issubset(set(client.get("roles", []))):
                return client["name"]
        return None

    CLIENTS = crypto_config.get("clients", [])
    # A writer must be able to manage datasets and write data
    WRITER_CLIENT_NAME = "data_writer_1" #find_client_by_roles({"manage_datasets", "write_data"}, CLIENTS)
    # A reader must be able to read data
    READER_CLIENT_NAME = "data_reader_1" #find_client_by_roles({"read_data"}, CLIENTS)
    # Get server common name for cert paths
    SERVER_CN = crypto_config.get("server", {}).get("common_name", "localhost")

    if not WRITER_CLIENT_NAME or not READER_CLIENT_NAME:
        raise FileNotFoundError("Could not find clients with required roles in config.yaml")
except (FileNotFoundError, yaml.YAMLError) as e:
    pytest.fail(f"Failed to load client configuration from crypto_setup/config.yaml: {e}")


@pytest.fixture(scope="module")
def writer_client():
    """A SMILEClient with write and manage permissions."""
    logging.warning(f"--- Creating writer_client for client: {WRITER_CLIENT_NAME} ---")
    return SMILEClient(identity_name=WRITER_CLIENT_NAME, crypto_dir=str(CRYPTO_DIR / "certs"))


@pytest.fixture(scope="module")
def reader_client():
    """A SMILEClient with only read permissions."""
    logging.warning(f"--- Creating reader_client for client: {READER_CLIENT_NAME} ---")
    return SMILEClient(identity_name=READER_CLIENT_NAME, crypto_dir=str(CRYPTO_DIR / "certs"))


def test_authorization_e2e(writer_client: SMILEClient, reader_client: SMILEClient):
    """End-to-end test for role-based authorization."""
    dataset_name = "e2e_auth_test"

    delete_success = writer_client.data.delete(dataset_name)

    # 1. Reader tries to create a dataset (should fail)
    with pytest.raises(APIError) as excinfo:
        reader_client.data.create(name=dataset_name, columns=[{"name": "f1", "dtype": "integer"}])
    assert excinfo.value.status_code == 403

    # 2. Writer creates a dataset (should succeed)
    writer_client.data.create(
        name=dataset_name,
        columns=[{"name": "f1", "dtype": "integer"}]
    )

    # 3. Reader gets the dataset wrapper (should succeed)
    reader_dataset = reader_client.data.get(dataset_name)
    assert reader_dataset is not None

    # 4. Reader tries to add data (should fail)
    with pytest.raises(APIError) as excinfo:
        reader_dataset.add_datapoint({"f1": 1})
    assert excinfo.value.status_code == 403

    # 5. Writer gets the dataset wrapper and adds data (should succeed)
    writer_dataset = writer_client.data.get(dataset_name)
    writer_dataset.add_datapoint({"f1": 123})

    # 6. Writer tries to read data (should fail)
    # We had to add reading access to the writer, otherwise get_dataset won't 
    # work and we therefore cannot work with hte dataset
    #with pytest.raises(APIError) as excinfo:
    #    writer_dataset.get()
    #assert excinfo.value.status_code == 403

    # 7. Reader reads data (should succeed)
    df = reader_dataset.get_data()
    assert len(df) == 1
    assert df.iloc[0]["f1"] == 123

    # 7a. Reader reads data without verification (should also succeed)
    df_unverified = reader_dataset.get_data(verify_signatures=False)
    assert len(df_unverified) == 1
    assert "signer_id" not in df_unverified.columns # Metadata is not fetched

    # 8. Writer deletes the dataset (should succeed)
    assert writer_client.data.delete(dataset_name) is True


def test_get_data_metadata_options(writer_client: SMILEClient, reader_client: SMILEClient):
    """Tests the include_metadata flag with an authorized reader."""
    dataset_name = "metadata_test"

    _ = writer_client.data.delete(dataset_name)
    writer_client.data.create(name=dataset_name, columns=[{"name": "f1", "dtype": "integer"}])
    writer_dataset = writer_client.data.get(dataset_name)
    writer_dataset.add_datapoint({"f1": 1})

    reader_dataset = reader_client.data.get(dataset_name)

    # Test with metadata
    df_meta = reader_dataset.get_data(include_metadata=True)
    assert "id" in df_meta.columns
    assert "signer_id" in df_meta.columns

    # Test without metadata (default)
    df_no_meta = reader_dataset.get_data(include_metadata=False)
    assert "id" not in df_no_meta.columns
    assert "signer_id" not in df_no_meta.columns

    # Cleanup
    writer_client.data.delete(dataset_name)