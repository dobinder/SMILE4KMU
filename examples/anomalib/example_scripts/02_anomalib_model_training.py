"""
Example: Anomalib PatchCore Model Training

This script demonstrates how to:
1. Use a 'reader' client to fetch a base64 image dataset and verify signatures.
2. Materialize the images locally into a minimal folder structure for anomalib.
3. Train a PatchCore model.
4. Use a 'contributor' client to upload the trained model back to the server.

Note:
- This example expects the dataset created by 01_image_data_collection.py.
- Install anomalib separately if needed.
"""

import sys
import tempfile
from pathlib import Path

# allow importing the 'client' package from project root
PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT))

from client import SMILEClient
from examples.config import CRYPTO_DIR, MODEL_TRAINER_CLIENT
from examples.anomalib.utils.anomalib_model_wrapper import AnomalibModelWrapper
from examples.anomalib.utils.utils import materialize_dataset

try:
    from anomalib.data import Folder
    from anomalib.engine import Engine
    from anomalib.models import Patchcore
except ImportError as exc:
    raise ImportError(
        "anomalib is not installed. Install it first, e.g. 'pip install anomalib'."
    ) from exc


DATASET_NAME = "anomalib_wallplug_images"
MODEL_ID = "patchcore_wallplug"
MODEL_VERSION = "v1.0.0"


def main():
    print("\n--- Anomalib Example 2: PatchCore Model Training ---")

    model_trainer_client = SMILEClient(
        identity_name=MODEL_TRAINER_CLIENT,
        crypto_dir=str(CRYPTO_DIR / "certs"),
    )

    dataset_client = model_trainer_client.data.get(DATASET_NAME)
    if not dataset_client:
        raise RuntimeError(
            f"Dataset '{DATASET_NAME}' not found. Run 01_image_data_collection.py first."
        )

    with tempfile.TemporaryDirectory(prefix="smile_anomalib_") as tmp_dir:
        dataset_root = Path(tmp_dir) / "dataset"
        df = dataset_client.get_data(fetch_all=True, verify_signatures=True)
        normal_count = materialize_dataset(df, dataset_root)

        print(
            f"Verified and prepared dataset with {normal_count} normal training images."
        )

        datamodule = Folder(
            name="smile_wallplug",
            root=str(dataset_root),
            normal_dir="normal",
            abnormal_dir="abnormal",
            test_split_ratio=0.25,
            train_batch_size=8,
            eval_batch_size=8,
            num_workers=0,
            val_split_mode="same_as_test",
        )

        model = Patchcore()
        engine = Engine(default_root_dir=str(Path(tmp_dir) / "runs"))
        engine.fit(model=model, datamodule=datamodule)

        # Wrap the trained model in a simple wrapper to allow for single-image predictions.
        model = AnomalibModelWrapper(model)

        upload_result = model_trainer_client.models.add(
            model_id=MODEL_ID,
            version=MODEL_VERSION,
            model_object=model,
        )
        print(f"Upload response: {upload_result}")

        if upload_result.get("status") == "quarantined":
            reason = upload_result.get("reason", "No reason provided by server.")
            raise RuntimeError(
                "Model upload was quarantined by server checks. " f"Reason: {reason}"
            )

    print(f"Uploaded trained model '{MODEL_ID}:{MODEL_VERSION}'")


if __name__ == "__main__":
    main()
