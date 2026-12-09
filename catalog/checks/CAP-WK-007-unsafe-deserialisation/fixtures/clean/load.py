import json

import yaml


def read(blob, payload):
    yaml.load(payload, Loader=yaml.SafeLoader)
    return json.loads(blob)
