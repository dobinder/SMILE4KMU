"""
Example: Anomalib Image Data Collection

This script demonstrates how to use the SMILEClient to:
1. Define a dataset schema for image payloads.
2. Encode an image file as base64.
3. Add a signed data point containing the base64 string and a label.
"""

import base64
import sys
from pathlib import Path

# allow importing the 'client' package from project root
PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT))

from client import SMILEClient
from examples.config import CRYPTO_DIR, DATA_WRITER_CLIENT


def main():
    print("--- Anomalib Example: Base64 Image + Labeled Data Point ---")

    writer_client = SMILEClient(
        identity_name=DATA_WRITER_CLIENT,
        crypto_dir=str(CRYPTO_DIR / "certs"),
    )

    dataset_name = "anomalib_wallplug_images"
    columns = [
        {"name": "image_b64", "dtype": "string"},
        {"name": "label", "dtype": "string"},
    ]

    # create dataset
    writer_client.data.create(name=dataset_name, columns=columns)
    dataset_client = writer_client.data.get(dataset_name)

    # Load images from examples/anomalib/example_data
    data_dir = Path(__file__).resolve().parent.parent / "example_data"
    supported_suffixes = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}

    image_paths = sorted(
        path
        for path in data_dir.rglob("*")
        if path.is_file() and path.suffix.lower() in supported_suffixes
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


if __name__ == "__main__":
    main()
