import os
import logging

logging.basicConfig(
    level=os.environ.get('LOGLEVEL', 'INFO').upper()
)