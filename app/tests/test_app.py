from app import create_app


def test_health_and_api_status():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    client = app.test_client()

    res = client.get("/health")
    assert res.status_code == 200
    assert res.get_json()["status"] == "ok"

    api_res = client.get("/api/v1/status")
    assert api_res.status_code == 200
    assert api_res.get_json()["hostels_count"] >= 1


def test_iot_and_ocr_endpoints():
    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    client = app.test_client()

    ocr = client.post("/api/v1/ocr/cnic", json={"ocr_text": "Name: Ali Raza CNIC: 35202-1234567-1"})
    assert ocr.status_code == 200
    assert ocr.get_json()["cnic_number"] == "35202-1234567-1"

    iot = client.post("/api/v1/iot/telemetry", json={"hostel_id": 1, "sensor_type": "smoke_fire", "location": "Hallway"})
    assert iot.status_code == 201
    assert iot.get_json()["alert_logged"] is True