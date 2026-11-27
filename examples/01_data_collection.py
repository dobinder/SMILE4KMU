"""
Example 1: Data Collection

This script demonstrates how to use the SMILEClient to:
1. Define a new dataset schema.
2. Create the dataset on the server.
3. Add a single, signed data point.
4. Add a batch of signed data points.

Note that the following change in crypto_setup/config.yaml prior to executing crypto_setup/genereate_certs.py is required to make local examples work:
server:
  common_name: localhost
For automation scenarios, this change has to reverted.
Also, the environment variables SMILE_PROTECTOR=WibuModelProtection, SMILE_ENABLED_MODEL_CHECKS="PickleScanCheck",
SMILE_ENABLED_DATA_CHECKS="ExampleOutlierCheck" have to be set. (more checks can be added and included.)
"""
import sys
from pathlib import Path
# allow importing the 'client' package
sys.path.insert(0, str(Path(__file__).parent.parent))

import pandas as pd
from sklearn.datasets import load_iris

from client import SMILEClient, APIError
from config import CRYPTO_DIR, DATA_WRITER_CLIENT


def main():
    print("--- Example 1: Data Collection ---")

    writer_client = SMILEClient(
        identity_name=DATA_WRITER_CLIENT, 
        crypto_dir=str(CRYPTO_DIR / "certs")
    )

    iris = load_iris()
    iris_df = pd.DataFrame(data=iris.data, columns=[name.replace(' (cm)', '').replace(' ', '_') for name in iris.feature_names])
    iris_df['target'] = iris.target
    
    dataset_name = "iris_dataset_example"
    columns = [
        {"name": "sepal_length", "dtype": "float"},
        {"name": "sepal_width", "dtype": "float"},
        {"name": "petal_length", "dtype": "float"},
        {"name": "petal_width", "dtype": "float"},
        {"name": "target", "dtype": "integer"},
    ]
    writer_client.data.create(name=dataset_name, columns=columns)
    dataset_client = writer_client.data.get(dataset_name)
    
    records = iris_df.to_dict('records')
    dataset_client.add_datapoint(records[0])
    dataset_client.add_datapoint_batch(records[1:])



if __name__ == "__main__":
    main()