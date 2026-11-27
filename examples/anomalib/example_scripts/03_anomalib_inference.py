"""
Example: Anomalib Inference (Single Image)

This script demonstrates how to:
1. Use a 'reader' client to download a specific, signed PatchCore model.
2. Use one anomalous image for inference.
3. Print the anomaly prediction result.

Note:
- This example expects the model uploaded by 02_anomalib_model_training.py.
"""

import sys
from pathlib import Path

# allow importing the 'client' package from project root
PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT))

from client import SMILEClient
from examples.config import CRYPTO_DIR, INFERENCE_RUNNER_CLIENT

try:
    import anomalib  # noqa: F401  # Ensure dependency is installed for protected inference.
except ImportError as exc:
    raise ImportError(
        "anomalib is not installed. Install it first, e.g. 'pip install anomalib'."
    ) from exc


MODEL_ID = "patchcore_wallplug"
MODEL_VERSION = "v1.0.0"

# Comment out to check if training was successful and the model is available for inference.
TEST_IMAGE = Path(__file__).parent.parent / "example_data" / "anomalous" / "wallplug_anomalous_1.png"
# TEST_IMAGE = Path(__file__).parent.parent / "example_data" / "normal" / "wallplug_normal_1.png"


def main():
    print("\n--- Anomalib Example 3: Inference ---")

    with SMILEClient(
        identity_name=INFERENCE_RUNNER_CLIENT,
        crypto_dir=str(CRYPTO_DIR / "certs"),
    ) as user_client:

        model = user_client.models.get(model_id=MODEL_ID, version=MODEL_VERSION)
        if model is None:
            available_models = user_client.models.list()
            raise RuntimeError(
                f"Model '{MODEL_ID}:{MODEL_VERSION}' not found. "
                "Run 02_anomalib_model_training.py first and check whether the upload was quarantined. "
                f"Currently available models: {available_models}"
            )

        predictions = model.predict(str(TEST_IMAGE))

        prediction = predictions[0]
        pred_label = getattr(prediction, "pred_label", None).cpu()
        pred_score = getattr(prediction, "pred_score", None).cpu()
        pred_label = "anomalous" if pred_label else "normal"
        print(
            f"Inference result for image: {TEST_IMAGE.name} is label={pred_label}, score={pred_score}"
        )


if __name__ == "__main__":
    main()
