"""
Anomalib Pipeline — Step 1: Image Data Collection
Machine role: camera_client_1 (roles: write_data, manage_datasets, read_data)

Creates the anomalib image dataset and uploads all local images with labels.
Connection details are read from /opt/smile/.env.
"""

import os
import sys
import base64
from pathlib import Path

SMILE_ROOT = Path(
    os.environ.get("SMILE_DEPLOY_DIR", str(Path(__file__).parent.parent.parent.parent))
)
sys.path.insert(0, str(SMILE_ROOT))

from client import SMILEClient, APIError

SERVICE_URL = os.environ["SERVICE_URL"]
IDENTITY = os.environ["SMILE_IDENTITY"]
CERTS_DIR = os.environ["SMILE_CERTS_DIR"]

DATASET_NAME = "anomalib_wallplug_images"
SUPPORTED_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}
DATA_DIR = Path(
    os.environ.get(
        "ANOMALIB_DATA_DIR", str(SMILE_ROOT / "examples" / "anomalib" / "example_data")
    )
)


def main() -> None:
    print(f"[camera_client] Connecting to {SERVICE_URL} as '{IDENTITY}'...")

    client = SMILEClient(
        identity_name=IDENTITY,
        crypto_dir=CERTS_DIR,
        base_url=SERVICE_URL,
    )

    print("[camera_client] mTLS connection established")

    columns = [
        {"name": "image_b64", "dtype": "string"},
        {"name": "label", "dtype": "string"},
    ]

    client.data.create(name=DATASET_NAME, columns=columns)
    dataset_client = client.data.get(DATASET_NAME)

    # Load images from examples/anomalib/example_data
    image_paths = sorted(
        path
        for path in DATA_DIR.rglob("*")
        if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES
    )

    # upload all images to the dataset
    uploaded_count = 0
    for image_path in image_paths:
        # Use the direct parent folder name as the label, e.g. "normal" or "anomalous".
        label = image_path.parent.name

        with open(image_path, "rb") as f:
            image_b64 = base64.b64encode(f.read()).decode("ascii")

        data_point = {
            "image_b64": image_b64,
            "label": label,
        }
        add_result = dataset_client.add_datapoint(data_point)

        uploaded_count += 1
        print(
            f"[{uploaded_count}/{len(image_paths)}] Uploaded '{image_path.name}' "
            f"(label={label})"
        )
        print("Datapoint result:", add_result)



    print(f"[camera_client] Completed upload of {len(image_paths)} images")
    print("[camera_client] Done")


if __name__ == "__main__":
    main()
