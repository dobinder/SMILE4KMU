from typing import List, Tuple, Optional
import logging
from service.checks.base import ModelQualityCheck
from shared.model_protection import ModelProtection

def validate_model_payload(
    model_bytes: bytes,
    protector: Optional[ModelProtection],
    checks: List[ModelQualityCheck]
) -> Tuple[bool, List[str]]:
    """
    Encapsulates the decision matrix for model validation.
    Returns (is_valid, list_of_error_messages).
    """
    
    # 1. No checks -> Instant pass
    if not checks:
        logging.info("No checks configured. Validation skipped.")
        return True, []

    # 2. Checks + Protector -> Secure Callback
    if protector:
        logging.info(f"Executing secure validation via {protector.__class__.__name__}")
        
        def run_all_checks(raw_bytes: bytes) -> Tuple[bool, str]:
            errors = []
            for check in checks:
                passed, reason = check.check(raw_bytes)
                if not passed:
                    errors.append(f"{check.name}: {reason}")
            return len(errors) == 0, "; ".join(errors)

        valid, error_msg = protector.run_secure_model_check(model_bytes, run_all_checks)
        return valid, [error_msg] if error_msg else []

    # 3. Checks + No Protector -> Standard Validation
    logging.info("Executing standard validation (Plaintext).")
    errors = []
    for check in checks:
        passed, reason = check.check(model_bytes)
        if not passed:
            errors.append(f"{check.name}: {reason}")
    
    return len(errors) == 0, errors