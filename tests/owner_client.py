from fastapi.testclient import TestClient
from src.api import app


def workspace_client():
    return TestClient(app, headers={"Authorization": "Bearer unit-test-owner"})
