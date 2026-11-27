"""
Example 2: Model Training

This script demonstrates how to:
1. Use a 'reader' client to securely fetch a dataset.
2. Train a simple scikit-learn model on the data.
3. Use a 'contributor' client to serialize, sign, and upload the trained model.

"""
import sys
from pathlib import Path
# allow importing the 'client' package
sys.path.insert(0, str(Path(__file__).parent.parent))

from sklearn.linear_model import LogisticRegression

from client import SMILEClient
from config import CRYPTO_DIR, DATA_WRITER_CLIENT, MODEL_TRAINER_CLIENT


def main():
    print("\n--- Example 2: Model Training ---")

    reader_client = SMILEClient(
        identity_name=DATA_WRITER_CLIENT, 
        crypto_dir=str(CRYPTO_DIR / "certs")
    )

    model_writer_client = SMILEClient(
        identity_name=MODEL_TRAINER_CLIENT, 
        crypto_dir=str(CRYPTO_DIR / "certs")
    )

    dataset_name = "iris_dataset_example"
    dataset_client = reader_client.data.get(dataset_name)
    df = dataset_client.get_data(
        fetch_all=True, 
        verify_signatures=True
    )

    model = LogisticRegression(max_iter=200)
    model.fit(
        df.drop("target", axis=1),
        df["target"]
    )

    model_writer_client.models.add(
        model_id="iris_classifier", 
        version="v1.0.0", 
        model_object=model
    )

if __name__ == "__main__":
    main()