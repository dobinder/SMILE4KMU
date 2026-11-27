"""
This script connects directly to the SQLite database file used by the server
to show what the data looks like at rest. It demonstrates that signatures
and signer identities are stored alongside the data, providing a permanent
audit trail.
"""
import sys
from pathlib import Path
import argparse

import sqlite3
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))
from service.config import get_database_path
PROJECT_ROOT = Path(__file__).parent.parent

db_path = get_database_path()

def main():
    parser = argparse.ArgumentParser(
        description="Inspect the SQLite database contents",
    )

    parser.add_argument(
        '--db',
        type=str,
        default='data/test.db',
        help='Path to database file (default: data/ml_data.db)'
    )
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = PROJECT_ROOT / db_path

    if not db_path.exists():
        print(f"Database file not found at '{db_path}'. Database path can be set using --db argument")
        return

    print(f"--- Inspecting Database: {db_path} ---")
    pd.set_option('display.max_rows', 10)
    pd.set_option('display.max_columns', 10)
    pd.set_option('display.width', 120)

    conn = sqlite3.connect(db_path)

    try:
        # 1. Show the master datasets table
        print("\n[1] Master Datasets Table (_datasets)")
        df_datasets = pd.read_sql_query("SELECT * FROM _datasets", conn)
        print(df_datasets)

        # 2. Show the first 5 rows of the Iris dataset table
        dataset_name = "iris_dataset_example"
        print(f"\n[2] Data Table: '{dataset_name}' (first 5 rows)")
        df_iris = pd.read_sql_query(f"SELECT id, sepal_length, sepal_width, signer_id, signature FROM {dataset_name} LIMIT 5", conn)
        # Truncate signature for display
        df_iris['signature'] = df_iris['signature'].str[:30] + '...'
        print(df_iris)

        # 3. Show the models table
        print("\n[3] Models Table (_models)")
        df_models = pd.read_sql_query("SELECT model_id, version, signer_id, created_at FROM _models", conn)
        print(df_models)

    finally:
        conn.close()

if __name__ == "__main__":
    main()