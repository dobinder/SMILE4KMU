import os
import pytest
from pathlib import Path
import json
from fastapi.testclient import TestClient
from cryptography import x509
from cryptography.hazmat.primitives import serialization, hashes
from cryptography.x509.oid import NameOID
import datetime
import base64
from shared import pqcrypto
from shared.pqcrypto import PeerKeys, signed_data_object

from sklearn.datasets import load_iris
import pandas as pd

# Set environment variables for testing (before app import)
PROJECT_ROOT = Path(__file__).parent.parent.parent
os.environ['DATABASE_URL'] = f'sqlite:///{PROJECT_ROOT}/data/test.db'
os.environ['CA_CERT_PATH'] = 'crypto_setup/certs/ca.pem'

from service.main import app
from service.database import engine, metadata
from service.security import get_client_info, ClientInfo, require_role


@pytest.fixture(scope="session")
def test_private_key():
    """A hybrid signing identity (brainpoolP384r1 + ML-DSA-65) for all service tests."""
    return pqcrypto.HybridSigner(
        classic_key=pqcrypto.generate_classic_key(),
        pq=pqcrypto.generate_pq_keypair(pqcrypto.PQ_ALG_LEAF),
    )


def generate_test_signature(obj: dict, signer) -> str:
    """Helper to generate a valid hybrid signature for a signed object (see shared.pqcrypto)."""
    return pqcrypto.sign_object(signer, obj)


@pytest.fixture(scope="session")
def mock_client_info(test_private_key):
    """Creates a mock ClientInfo object for a client with all permissions."""
    # We need a dummy certificate object that has a public_key method.
    # We can create a self-signed one for this purpose.
    subject = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "test_client"),
        x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, "manage_datasets"),
        x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, "write_data"),
        x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, "read_data"),
        x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, "write_model"),
    ])
    cert = x509.CertificateBuilder().subject_name(
        subject
    ).issuer_name(
        subject  # self-signed
    ).public_key(
        test_private_key.classic_key.public_key()
    ).serial_number(
        x509.random_serial_number()
    ).not_valid_before(
        # Use a timezone-aware datetime object
        datetime.datetime.now(datetime.timezone.utc)
    ).not_valid_after(
        datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=1)
    ).sign(test_private_key.classic_key, hashes.SHA384())

    signing_keys = PeerKeys(
        classic_public=test_private_key.classic_key.public_key(),
        pq_alg=test_private_key.pq.alg,
        pq_public=test_private_key.pq.public,
    )
    return ClientInfo(common_name="test_client", roles=["manage_datasets", "write_data", "read_data", "write_model"],
                      certificate=cert, signing_keys=signing_keys)


@pytest.fixture(scope="module", autouse=True)
def override_security_dependency(mock_client_info):
    """Override the security dependency for all tests in this module."""
    app.dependency_overrides[get_client_info] = lambda: mock_client_info
    yield
    app.dependency_overrides = {}

@pytest.fixture(scope="module")
def client():
    metadata.create_all(bind=engine)
    with TestClient(app) as c:
        yield c
    # Clean up the test database after all tests in the module are done 
    # os.remove("./test.db")


@pytest.fixture(scope="module")
def iris_data():
    iris = load_iris()
    df = pd.DataFrame(data=iris.data, columns=[name.replace(' (cm)', '').replace(' ', '_') for name in iris.feature_names])
    return df.to_dict(orient='records')


def test_full_lifecycle(client: TestClient, iris_data: list, test_private_key):
    dataset_name = "iris_test_dataset"

    # 1. Create Dataset
    print("Step 1: Creating dataset...")
    response = client.post(
        "/datasets",
        json={
            "name": dataset_name,
            "columns": [
                {"name": "sepal_length", "dtype": "float"},
                {"name": "sepal_width", "dtype": "float"},
                {"name": "petal_length", "dtype": "float"},
                {"name": "petal_width", "dtype": "float"},
            ],
        },
    )

    print("Response: ", response.text)
    assert response.status_code == 201
    assert response.json() == {"message": f"Dataset '{dataset_name}' created successfully."}

    # 2. Get Dataset Details
    print("Step 2: Getting dataset details...")
    response = client.get(f"/datasets/{dataset_name}")
    assert response.status_code == 200
    assert response.json()["name"] == dataset_name
    assert len(response.json()["columns"]) == 4

    # 3. Add Data Batch
    print("Step 3: Adding data in a batch...")
    batch_payload = {
        "items": [
            {"data": row, "signature": generate_test_signature(signed_data_object(dataset_name, row), test_private_key)} for row in iris_data[:10]
        ]
    }
    response = client.post(f"/datasets/{dataset_name}/data/batch", json=batch_payload)
    assert response.status_code == 201
    response_json = response.json()
    assert response_json["added_count"] == 10
    assert response_json["quarantined_count"] == 0
    assert response_json["quarantined_details"] == []
    assert "successfully" in response_json["message"]

    # 4. List Data Points
    print("Step 4: Listing data points...")
    # Request with metadata to verify IDs
    response = client.get(f"/datasets/{dataset_name}/data?limit=5&include_metadata=true")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 5
    assert "id" in data[0]
    assert data[0]["sepal_length"] == 5.1

    # 5. Get a Single Data Point
    print("Step 5: Getting a single data point...")
    point_id_to_test = 3
    response = client.get(f"/datasets/{dataset_name}/data/{point_id_to_test}")
    assert response.status_code == 200
    point = response.json()
    assert point["id"] == point_id_to_test
    assert point["sepal_length"] == iris_data[point_id_to_test - 1]["sepal_length"]

    # 6. Update a Data Point
    print("Step 6: Updating a data point...")
    updated_data = {"sepal_length": 9.9, "sepal_width": 9.9, "petal_length": 9.9, "petal_width": 9.9}
    updated_signature = generate_test_signature(signed_data_object(dataset_name, updated_data), test_private_key)
    response = client.put(
        f"/datasets/{dataset_name}/data/{point_id_to_test}",
        json={"data": updated_data, "signature": updated_signature},
    )
    assert response.status_code == 200
    updated_point = response.json()
    assert updated_point["id"] == point_id_to_test
    assert updated_point["sepal_length"] == 9.9
    assert updated_point["signature"] == updated_signature

    # 7. Delete a Data Point
    print("Step 7: Deleting a data point...")
    response = client.delete(f"/datasets/{dataset_name}/data/{point_id_to_test}")
    assert response.status_code == 204

    # Verify deletion
    response = client.get(f"/datasets/{dataset_name}/data/{point_id_to_test}")
    assert response.status_code == 404

    # 8. List all datasets
    print("Step 8: Listing all datasets...")
    response = client.get("/datasets")
    assert response.status_code == 200
    assert any(d['name'] == dataset_name for d in response.json())

    # 9. Delete Dataset
    print("Step 9: Deleting the entire dataset...")
    response = client.delete(f"/datasets/{dataset_name}")
    assert response.status_code == 204

    # Verify dataset deletion
    response = client.get(f"/datasets/{dataset_name}")
    assert response.status_code == 404
