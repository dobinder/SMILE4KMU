import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from shared import pqcrypto  # noqa: E402


def sign_file(file_path: Path, key_dir: Path):
    """
    Signs a Python module with the code signing identity (hybrid ECDSA
    brainpoolP384r1 + ML-DSA-65) and writes the signature next to it as '.py.sig'.
    """
    if not file_path.exists():
        print(f"Error: File to sign not found at '{file_path}'")
        return

    key_path = key_dir / f"{pqcrypto.CODE_SIGNING_IDENTITY}.key"
    if not key_path.exists():
        print(f"Error: code signing key not found at '{key_path}'")
        return

    print(f"-> Signing '{file_path}'...")
    signer = pqcrypto.load_signer(key_path)
    obj = pqcrypto.module_signing_object(file_path.name, file_path.read_bytes())
    signature = pqcrypto.sign_object(signer, obj)

    sig_path = file_path.with_suffix(".py.sig")
    sig_path.write_text(signature)
    print(f"\t- Signature saved to '{sig_path}'")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Sign a Python module with the project's code signing key.")
    parser.add_argument("file", type=Path, help="The Python file to sign.")
    parser.add_argument("--key-dir", type=Path, default=Path(__file__).parent / "certs",
                        help="Directory containing code_signing.key and code_signing.pq.key.")
    args = parser.parse_args()

    sign_file(args.file, args.key_dir)
