"""
Example 3: Inference

This script demonstrates how to:
1. Use a 'user' client to download a specific, signed model from the server.
2. The client automatically verifies the model's signature to ensure it's authentic.
3. Use the deserialized model to make predictions on new data.

"""
import sys
from pathlib import Path
# allow importing the 'client' package
sys.path.insert(0, str(Path(__file__).parent.parent))

import numpy as np

from client import SMILEClient
from config import CRYPTO_DIR, INFERENCE_RUNNER_CLIENT


def main():
    print("\n--- Example 3: Inference ---")

    # Use the client as a context manager to ensure start/stop hooks are called
    with SMILEClient(
            identity_name=INFERENCE_RUNNER_CLIENT,
            crypto_dir=str(CRYPTO_DIR / "certs")
    ) as user_client:

        model = user_client.models.get(
            model_id="iris_classifier",
            version="v1.0.0"
        )

        test_data = np.array([[5.1, 3.5, 1.4, 0.2]])
        prediction = model.predict(test_data)
        print(f"   - Prediction for {test_data}: class {prediction[0]} (0=Setosa, 1=Versicolor, 2=Virginica)")

        # Example of a failing check
        print("\n   - Now trying to predict with invalid data (1D array)...")
        try:
            model.predict(np.array([5.1, 3.5, 1.4, 0.2]))
        except ValueError as e:
            print(f"   - As expected, the call was blocked: {e}")

if __name__ == "__main__":
    main()