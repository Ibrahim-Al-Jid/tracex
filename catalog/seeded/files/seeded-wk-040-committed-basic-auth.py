import requests


def fetch(url):
    return requests.get(url, auth=("svc", "s3cret-not-a-real-password"), timeout=5)
