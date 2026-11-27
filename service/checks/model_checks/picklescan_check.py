import logging
import io
import pickletools
from typing import Tuple
from ..base import ModelQualityCheck

# Import the necessary components from picklescan
from picklescan.scanner import scan_bytes

class PickleScanCheck(ModelQualityCheck):

    @property
    def name(self) -> str:
        return "PickleScanCheck"

    def start(self):
        logging.info(f"[{self.name}] Starting up the model check.")

    def stop(self):
        logging.info(f"[{self.name}] Stopping the model check.")

    @staticmethod
    def _recognise_format(model_bytes: bytes) -> Tuple[bool, str]:
        """(recognised, reason). ZIP magic covers torch.save-style archives;
        anything else must parse as a pickle opcode stream."""
        if model_bytes[:4] == b"PK\x03\x04":
            return True, ""
        try:
            list(pickletools.genops(model_bytes))
        except Exception as parse_error:
            return False, str(parse_error)
        return True, ""

    def check(self, model_bytes: bytes) -> Tuple[bool, str]:
        try:
            # Fail fast when the bytes are neither a pickle stream nor a ZIP
            # archive. This catches protector/plaintext mismatches, and stops
            # unrecognised payloads from passing a scan that found nothing to
            # look at.
            recognised, parse_error = self._recognise_format(model_bytes)
            if not recognised:
                return False, f"Scanner encountered an error parsing the model file: {parse_error}"

            # 1. Wrap bytes in a file-like object
            stream = io.BytesIO(model_bytes)

            # 2. Run the scan.
            # scan_bytes dispatches on content, so it also unpacks ZIP-based
            # formats such as torch.save output. scan_pickle_bytes does not,
            # and reports a clean pass for them having scanned nothing.
            # 'model.pkl' is a placeholder name for reporting
            result = scan_bytes(stream, "model.pkl")

            # 3. Evaluate results
            if result.issues_count > 0:
                # Extract dangerous globals for a descriptive error message
                dangerous_globals = [
                    f"{g.module}.{g.name}" 
                    for g in result.globals 
                    if g.safety.value in ["dangerous", "suspicious"]
                ]
                error_msg = f"Potential security risk detected. Found: {', '.join(dangerous_globals)}"
                logging.warning(f"[{self.name}] {error_msg}")
                return False, error_msg

            if result.scan_err:
                return False, "Scanner encountered an error parsing the model file."

            return True, "Model check passed: No malicious pickle opcodes detected."

        except Exception as e:
            logging.error(f"[{self.name}] Scan failed due to exception: {str(e)}")
            return False, f"Internal scanning error: {str(e)}"