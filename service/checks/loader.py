import importlib
import pkgutil
import logging
from typing import List, Type, TypeVar
from pathlib import Path

from service.checks.base import QualityCheck
from service.security import get_code_signing_keys, verify_file_signature

T = TypeVar('T', bound=QualityCheck)

class ModuleVerificationError(Exception):
    """Custom exception for failures in module signature verification."""
    pass


def load_checks_from_directory(package_name: str, base_class: Type[T]) -> List[T]:
    """
    Loads, verifies, and instantiates all classes inheriting from `base_class`
    within a given package.

    For each Python module found, this function will:
    1. Look for a corresponding '.py.sig' file.
    2. Verify the hybrid signature of the Python file against the code signing identity
       (certified by the CA, see crypto_setup/sign_module.py).
    3. If verification succeeds, import the module and load the check class(es).

    If verification fails or a signature is missing for any module, this function
    will raise a ModuleVerificationError to prevent the application from starting
    in an unverified state.

    Args:
        package_name: The full package name (e.g., "checks.data_checks").
        base_class: The base class to filter by (e.g., DataQualityCheck, ModelQualityCheck).

    Returns:
        A list of instantiated and verified check objects.
    
    Raises:
        ModuleVerificationError: If the CA public key is not loaded, or if any
                                 module fails signature verification.
    """
    signing_keys = get_code_signing_keys()
    if not signing_keys:
        raise ModuleVerificationError("Cannot load checks: code signing certificate is not available or not trusted. Ensure CA_CERT_PATH is set correctly and code_signing.pem / ca.pq.pub lie next to the CA certificate.")

    checks = []
    try:
        package = importlib.import_module(package_name)
    except ImportError:
        logging.warning(f"Could not import package '{package_name}'. No checks will be loaded from here.")
        return []

    for importer, name, is_pkg in pkgutil.walk_packages(package.__path__, package.__name__ + '.'):
        if not is_pkg:
            try:
                # Find the path to the module file
                spec = importer.find_spec(name)
                if not spec or not spec.origin:
                    logging.warning(f"Could not find file location for module '{name}'. Skipping.")
                    continue

                module_path = Path(spec.origin)
                sig_path = module_path.with_suffix(".py.sig")

                if not sig_path.exists():
                    raise ModuleVerificationError(f"Signature file not found for '{module_path}'. Unsigned modules are not allowed.")

                # Read file content and signature
                module_content = module_path.read_bytes()
                signature_b64 = sig_path.read_text().strip()

                # Verify signature
                if not verify_file_signature(module_path.name, module_content, signature_b64, signing_keys):
                    raise ModuleVerificationError(f"INVALID SIGNATURE for module '{name}'. The file may be tampered with.")

                # If signature is valid, import and load the check
                module = importlib.import_module(name)
                for attr_name in dir(module):
                    attr = getattr(module, attr_name)
                    if (isinstance(attr, type) and
                        issubclass(attr, base_class) and
                        attr is not base_class): # Exclude the base class itself
                        logging.info(f"Verified and loaded check: {attr.__name__} from {name}")
                        checks.append(attr()) # Instantiate the check
            except Exception as e:
                # Re-raise ModuleVerificationError, or wrap other exceptions for clarity
                if isinstance(e, ModuleVerificationError):
                    raise
                raise ModuleVerificationError(f"Failed to load check from module '{name}': {e}") from e
    return checks
