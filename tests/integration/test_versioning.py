def test_only_versioned_addresses_exist(client):
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/auth/me").status_code == 404
    assert client.get("/health/live").status_code == 200
