from pathlib import Path


PROJECT_ROOT = Path(__file__).parent.parent
CRYPTO_DIR = PROJECT_ROOT / "crypto_setup"

#Client Identities
# A client with roles: 'manage_datasets', 'write_data'
DATA_WRITER_CLIENT = "data_writer_1"

# A client with roles: 'read_data', 'model-user'
DATA_READER_CLIENT = "data_reader_1"

# A client with roles: 'model-contributor'
MODEL_WRITER = "model_writer_1"

# A client with roles: 'model-trainer'
MODEL_TRAINER_CLIENT = "model_trainer_1"

# A client for inference with roles:
INFERENCE_RUNNER_CLIENT = "inference_runner_1"

MODEL_ADMIN_CLIENT = "model_admin_1"