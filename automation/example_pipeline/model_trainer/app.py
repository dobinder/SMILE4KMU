"""
Example Pipeline — Step 2: Model Training
Machine role: model_trainer_1  (roles: write_model, read_model, read_data)

Reads the iris dataset from the server, trains a LogisticRegression model,
and uploads it. Retries with backoff in case the data_writer hasn't finished yet.
"""
import os
import sys
import time
from pathlib import Path

SMILE_ROOT = Path(os.environ.get("SMILE_DEPLOY_DIR", str(Path(__file__).parent.parent.parent)))
sys.path.insert(0, str(SMILE_ROOT))

from sklearn.linear_model import LogisticRegression

from client import SMILEClient, APIError

SERVICE_URL = os.environ["SERVICE_URL"]
IDENTITY    = os.environ["SMILE_IDENTITY"]
CERTS_DIR   = os.environ["SMILE_CERTS_DIR"]
DATASET     = "iris_dataset"
MODEL_ID    = "iris_classifier"
MODEL_VER   = "v1.0.0"


def main():
    print(f"[model_trainer] Connecting to {SERVICE_URL} as '{IDENTITY}'...")

    with SMILEClient(
        identity_name=IDENTITY,
        crypto_dir=CERTS_DIR,
        base_url=SERVICE_URL,
    ) as client:

        print(f"[model_trainer] mTLS connection established")

        # --- Fetch dataset (retry up to 5 times if data_writer hasn't run yet) --
        df = None
        for attempt in range(1, 6):
            try:
                dataset_client = client.data.get(DATASET)
                df = dataset_client.get_data(fetch_all=True, verify_signatures=True)
                print(f"[model_trainer] Fetched {len(df)} rows from '{DATASET}'")
                break
            except APIError as e:
                if e.status_code == 404 and attempt < 5:
                    print(f"[model_trainer] Dataset not ready yet (attempt {attempt}/5) — retrying in 5 s...")
                    time.sleep(5)
                else:
                    raise

        # --- Train model --------------------------------------------------------
        X = df.drop("target", axis=1)
        y = df["target"]
        model = LogisticRegression(max_iter=200)
        model.fit(X, y)
        print(f"[model_trainer] Model trained (accuracy on training set: {model.score(X, y):.2%})")

        # --- Upload model -------------------------------------------------------
        upload_result = client.models.add(
            model_id=MODEL_ID,
            version=MODEL_VER,
            model_object=model,
        )
        if upload_result.get("status") == "quarantined":
            reason = upload_result.get("reason", "No reason provided by server.")
            raise RuntimeError(f"Model upload was quarantined by server checks: {reason}")
        print(f"[model_trainer] Model '{MODEL_ID}/{MODEL_VER}' uploaded")
        print(f"[model_trainer] Done")


if __name__ == "__main__":
    main()
