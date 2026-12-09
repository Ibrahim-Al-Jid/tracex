import os

import requests


def fetch(url):
    return requests.get(url, auth=("svc", os.environ["SERVICE_PASSWORD"]), timeout=5)
