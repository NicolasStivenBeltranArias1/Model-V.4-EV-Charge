from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)


def test_documentacion_disponible():
  response = client.get("/docs")
  assert response.status_code == 200


def test_openapi_json():
  response = client.get("/openapi.json")
  assert response.status_code == 200