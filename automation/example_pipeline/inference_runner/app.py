"""
Example Pipeline — Step 3: Inference
Machine role: inference_runner_1  (roles: read_model)

Downloads the trained iris classifier from the server and runs predictions.
Also demonstrates the client-side input validation that blocks invalid shapes.
"""
import os
import sys
from pathlib import Path

SMILE_ROOT = Path(os.environ.get("SMILE_DEPLOY_DIR", str(Path(__file__).parent.parent.parent)))
sys.path.insert(0, str(SMILE_ROOT))

import numpy as np

from client import SMILEClient, APIError

SERVICE_URL = os.environ["SERVICE_URL"]
IDENTITY    = os.environ["SMILE_IDENTITY"]
CERTS_DIR   = os.environ["SMILE_CERTS_DIR"]
MODEL_ID    = "iris_classifier"
MODEL_VER   = "v1.0.0"


def main():
    print(f"[inference_runner] Connecting to {SERVICE_URL} as '{IDENTITY}'...")

    with SMILEClient(
        identity_name=IDENTITY,
        crypto_dir=CERTS_DIR,
        base_url=SERVICE_URL,
    ) as client:

        print(f"[inference_runner] mTLS connection established")

        model = client.models.get(model_id=MODEL_ID, version=MODEL_VER)
        print(f"[inference_runner] Model '{MODEL_ID}/{MODEL_VER}' downloaded and verified")

        # --- Run predictions ------------------------------------------------
        test_samples = np.array([
            [5.1, 3.5, 1.4, 0.2],   # → Setosa
            [6.0, 2.7, 5.1, 1.6],   # → Versicolor
            [6.3, 3.3, 6.0, 2.5],   # → Virginica
        ])
        classes = ["Setosa", "Versicolor", "Virginica"]

        predictions = model.predict(test_samples)
        print(f"[inference_runner] Predictions:")
        for sample, pred in zip(test_samples, predictions):
            print(f"  {sample.tolist()} → class {pred} ({classes[pred]})")

        # --- Verify client-side validation blocks wrong input shape ---------
        print(f"[inference_runner] Testing input validation (1D array — should be rejected)...")
        try:
            model.predict(np.array([5.1, 3.5, 1.4, 0.2]))
            print(f"  WARNING: expected rejection but got no error")
        except ValueError as e:
            print(f"  Blocked as expected: {e}")

    print(f"[inference_runner] Done")


if __name__ == "__main__":
    main()
