# Anomalib Model wrapper with function predict to predict a single image
class AnomalibModelWrapper:
    def __init__(self, model):
        self.model = model

    def predict(self, image_path):
        """
        Predicts the anomaly score and label for a single image.

        Args:
            image_path (str): Path to the image file.

        Returns:
            dict: A dictionary containing the predicted label and anomaly score.
        """
        from anomalib.data import PredictDataset
        from anomalib.engine import Engine

        dataset = PredictDataset(path=image_path)
        engine = Engine()
        return engine.predict(
            model=self.model,
            dataset=dataset,
            return_predictions=True,
        )
