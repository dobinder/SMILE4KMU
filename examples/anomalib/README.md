
# Example Implementation with anomalib


## To run the automation with anomalib start the setup with the adapted config.yaml for anomalib

```
cd automation

# Start docker container
./setup.sh --config ../examples/anomalib/config.yaml --all

# Run pipeline
bash ../examples/anomalib/run_pipeline.sh 

# Stop docker container
./teardown.sh --config ../examples/anomalib/config.yaml
```
