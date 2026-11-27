import logging
from typing import Dict, Any, Tuple
from ..base import DataQualityCheck

class ExampleOutlierCheck(DataQualityCheck):

    @property
    def name(self) -> str:
        return "ExampleOutlierCheck"
    
    def start(self):
        """Logs a message when the service starts."""
        logging.info(f"[{self.name}] Starting up the data check.")

    def stop(self):
        """Logs a message when the service stops."""
        logging.info(f"[{self.name}] Stopping the data check.")


    def check(self, data_point: Dict[str, Any]) -> Tuple[bool, str]:
        # Test data check for outlier detection.

        # if "feature_x" in data_point:
        #    value = data_point["feature_x"]
        #    if not isinstance(value, (int, float)):
        #        return False, f"Feature 'feature_x' is not a number (got {type(value).__name__})."
        #    if value < 0 or value > 100:
        #        return False, f"Feature 'feature_x' ({value}) is outside expected range [0, 100]."
        return True, "Data point passed outlier check."