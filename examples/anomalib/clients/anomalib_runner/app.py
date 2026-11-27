"""
Anomalib Pipeline — Steps 2 and 3: Train + Inference

This runner always performs training first and inference second in the same run.
"""

import base64
import os
import sys
import tempfile
from pathlib import Path

SMILE_ROOT = Path(
    os.environ.get("SMILE_DEPLOY_DIR", str(Path(__file__).parent.parent.parent.parent))
)
sys.path.insert(0, str(SMILE_ROOT))

from client import SMILEClient
from examples.anomalib.utils.anomalib_model_wrapper import AnomalibModelWrapper
from examples.anomalib.utils.utils import materialize_dataset

try:
    from anomalib.data import Folder
    from anomalib.engine import Engine
    from anomalib.models import Patchcore
except ImportError as exc:
    raise ImportError(
        "anomalib is not installed in this environment. "
        "Add it via extra_requirements in deployment config."
    ) from exc

SERVICE_URL = os.environ["SERVICE_URL"]
IDENTITY = os.environ["SMILE_IDENTITY"]
CERTS_DIR = os.environ["SMILE_CERTS_DIR"]

DATASET_NAME = "anomalib_wallplug_images"
MODEL_ID = "patchcore_wallplug"
MODEL_VERSION = "v1.0.0"
DATA_DIR = Path(
    os.environ.get(
        "ANOMALIB_DATA_DIR", str(SMILE_ROOT / "examples" / "anomalib" / "example_data")
    )
)


def _train_model(client: SMILEClient) -> None:
    print("[anomalib_runner] Training stage")

    dataset_client = client.data.get(DATASET_NAME)

    if not dataset_client:
        raise RuntimeError(
            f"Dataset '{DATASET_NAME}' not found. Run 01_image_data_collection.py first."
        )

    with tempfile.TemporaryDirectory(prefix="smile_anomalib_") as tmp_dir:
        dataset_root = Path(tmp_dir) / "dataset"
        df = dataset_client.get_data(fetch_all=True, verify_signatures=True)
        normal_count = materialize_dataset(df, dataset_root)

        print(
            f"[anomalib_runner] Prepared dataset with {normal_count} normal training images"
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

        upload_result = client.models.add(
            model_id=MODEL_ID,
            version=MODEL_VERSION,
            model_object=model,
        )
        print(f"[anomalib_runner] Upload response: {upload_result}")

        if upload_result.get("status") == "quarantined":
            reason = upload_result.get("reason", "No reason provided by server.")
            raise RuntimeError(
                f"Model upload was quarantined by server checks: {reason}"
            )

    print(f"[anomalib_runner] Uploaded model '{MODEL_ID}:{MODEL_VERSION}'")


def _run_inference(client: SMILEClient) -> None:
    print("[anomalib_runner] Inference stage")

    model = client.models.get(model_id=MODEL_ID, version=MODEL_VERSION)
    if model is None:
        available_models = client.models.list()
        raise RuntimeError(
            f"Model '{MODEL_ID}:{MODEL_VERSION}' not found. "
            f"Currently available models: {available_models}"
        )

    candidates = [
        DATA_DIR / "anomalous" / "wallplug_anomalous_1.png",
        DATA_DIR / "normal" / "wallplug_normal_1.png",
    ]
    test_images = [path for path in candidates if path.exists()]

    for test_image in test_images:
        predictions = model.predict(str(test_image))

        prediction = predictions[0]
        pred_label = getattr(prediction, "pred_label", None).cpu()
        pred_score = getattr(prediction, "pred_score", None).cpu()
        pred_label = "anomalous" if pred_label else "normal"
        print(
            f"Inference result for image: {test_image.name} is label={pred_label}, score={pred_score}"
        )


def main() -> None:
    print(f"[anomalib_runner] Connecting to {SERVICE_URL} as '{IDENTITY}'...")
    print("[anomalib_runner] Stage order: train -> infer")

    with SMILEClient(
        identity_name=IDENTITY,
        crypto_dir=CERTS_DIR,
        base_url=SERVICE_URL,
    ) as client:
        print("[anomalib_runner] mTLS connection established")

        _train_model(client)
        _run_inference(client)

    print("[anomalib_runner] Done")


if __name__ == "__main__":
    main()
