"""
Example Pipeline — Step 1: Data Collection
Machine role: data_writer_1  (roles: write_data, manage_datasets, read_data)

Connects to the SMILE service via mTLS HTTPS, creates the iris dataset,
and uploads all data points. Connection details are read from /opt/smile/.env.
"""
import os
import sys
from pathlib import Path

# Allow importing 'client' and 'shared' packages from the SMILE repo root.
# On a deployed machine this resolves to /opt/smile.
# When running locally for development it resolves to the repo root.
SMILE_ROOT = Path(os.environ.get("SMILE_DEPLOY_DIR", str(Path(__file__).parent.parent.parent)))
sys.path.insert(0, str(SMILE_ROOT))

import pandas as pd
from sklearn.datasets import load_iris

from client import SMILEClient, APIError

SERVICE_URL = os.environ["SERVICE_URL"]
IDENTITY    = os.environ["SMILE_IDENTITY"]
CERTS_DIR   = os.environ["SMILE_CERTS_DIR"]
DATASET     = "iris_dataset"


def main():
    print(f"[data_writer] Connecting to {SERVICE_URL} as '{IDENTITY}'...")

    with SMILEClient(
        identity_name=IDENTITY,
        crypto_dir=CERTS_DIR,
        base_url=SERVICE_URL,
    ) as client:

        print(f"[data_writer] mTLS connection established")

        # --- Create dataset (skip if it already exists) -------------------------
        columns = [
            {"name": "sepal_length", "dtype": "float"},
            {"name": "sepal_width",  "dtype": "float"},
            {"name": "petal_length", "dtype": "float"},
            {"name": "petal_width",  "dtype": "float"},
            {"name": "target",       "dtype": "integer"},
        ]
        try:
            client.data.create(name=DATASET, columns=columns)
            print(f"[data_writer] Dataset '{DATASET}' created")
        except APIError as e:
            if e.status_code in (400, 409) and "already exists" in str(e).lower():
                print(f"[data_writer] Dataset '{DATASET}' already exists — dropping and recreating for clean run")
                client.data.delete(DATASET)
                client.data.create(name=DATASET, columns=columns)
                print(f"[data_writer] Dataset '{DATASET}' recreated")
            else:
                raise

        # --- Upload iris data ---------------------------------------------------
        iris = load_iris()
        df = pd.DataFrame(
            data=iris.data,
            columns=[n.replace(" (cm)", "").replace(" ", "_") for n in iris.feature_names],
        )
        df["target"] = iris.target

        dataset_client = client.data.get(DATASET)
        records = df.to_dict("records")

        dataset_client.add_datapoint(records[0])
        dataset_client.add_datapoint_batch(records[1:])

        print(f"[data_writer] Uploaded {len(records)} data points to '{DATASET}'")
        print(f"[data_writer] Done")


if __name__ == "__main__":
    main()
