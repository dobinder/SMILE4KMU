import unittest
import numpy as np
from sklearn.linear_model import LogisticRegression

# Assuming your project structure is correctly set up
from client import SMILEClient
from client.models import ProtectedModel

class TestSMILEFullStack(unittest.TestCase):
    def setUp(self):
        """
        Setup a real client. 
        Note: For a pure logic test, you might need to mock the 
        BaseClient._make_request to avoid needing a running server.
        """

        self.model_writer_client = SMILEClient(
            identity_name="model_writer_1",
            crypto_dir="./crypto_setup/certs",
            base_url="https://localhost:8000"
        )

        self.model_reader_client = SMILEClient(
            identity_name="model_reader_1",
            crypto_dir="./crypto_setup/certs",
            base_url="https://localhost:8000"
        )
        
        # Prepare a simple model and data
        self.model = LogisticRegression()
        self.X_train = np.array([[1], [2], [3], [4]])
        self.y_train = np.array([0, 0, 1, 1])
        self.model.fit(self.X_train, self.y_train)
        
        self.model_id = "e2e-secure-model"
        self.version = "1.0"

    def test_secure_model_lifecycle(self):
        # 1. ADD: The model should be encrypted and uploaded
        # In a real test, we'd mock the POST request. 
        # Here we verify the logic flows into the protector.
        print(f"\n[1] Uploading model: {self.model_id}")
        self.model_writer_client.models.add(self.model_id, self.version, self.model)

        # 2. GET: Retrieve the model
        # The 'get' should return a ProtectedModel wrapping encrypted bytes
        print(f"[2] Retrieving model: {self.model_id}")
        retrieved_model = self.model_reader_client.models.get(self.model_id, self.version)
        
        # self.assertIsInstance(retrieved_model, ProtectedModel)
        
        # 3. VERIFY AT-REST: Check that the internal data is encrypted (bytes)
        # Since self._protector is loaded, retrieved_model._model_object should be bytes
        if self.model_reader_client._protector:
            self.assertIsInstance(retrieved_model._model_object, bytes)
            print("[3] Verified: Model is stored as encrypted bytes in memory.")
        else:
            print("[3] Skip: No protector loaded, model is plaintext.")

        # 4. PREDICT: Trigger the JIT Decryption -> Execute -> Wipe cycle
        print("[4] Executing prediction...")
        test_input = np.array([[5]])
        prediction = retrieved_model.predict(test_input)
        
        # Verify the math still works
        self.assertEqual(prediction[0], 1)
        print(f"Result: Prediction successful! Input [[5]] -> Output {prediction}")

        # 5. POST-EXECUTION CHECK: Ensure it's still encrypted
        # The 'temp_model' inside run_secure should be gone.
        if self.model_reader_client._protector:
            self.assertIsInstance(retrieved_model._model_object, bytes)
            print("[5] Verified: Model returned to encrypted state after use.")

        print(f"[6] Delete model: {self.model_id}")
        self.model_writer_client.models.delete(self.model_id, self.version)

if __name__ == "__main__":
    # Ensure your crypto_dir exists before running or mock the BaseClient!
    unittest.main()