from pathlib import Path
import base64


def materialize_dataset(dataset, target_root: Path) -> int:
    """
    Decode image_b64 from the dataset and create a simple folder dataset:
      target_root/
        normal/
        abnormal/

    Returns the number of normal images written.
    """
    # create temporary dataset on disk for anomalib training
    normal_dir = target_root / "normal"
    abnormal_dir = target_root / "abnormal"
    normal_dir.mkdir(parents=True, exist_ok=True)
    abnormal_dir.mkdir(parents=True, exist_ok=True)

    normal_count = 0

    for idx, row in enumerate(dataset.itertuples(index=False), start=1):
        label = str(row.label).strip().lower()
        image_bytes = base64.b64decode(str(row.image_b64), validate=True)

        # Keep labeling minimal: treat known "good" labels as normal, all others as abnormal.
        is_normal = label in {"normal", "good", "ok"}
        if is_normal:
            normal_count += 1
            output_path = normal_dir / f"img_{idx}.png"
        else:
            output_path = abnormal_dir / f"img_{idx}.png"
        output_path.write_bytes(image_bytes)

    return normal_count
