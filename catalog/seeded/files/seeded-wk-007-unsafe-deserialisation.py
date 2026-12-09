import pickle

import yaml


def read(blob, payload):
    yaml.load(payload)
    return pickle.loads(blob)
