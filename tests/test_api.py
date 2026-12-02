from fastapi.testclient import TestClient


def test_health_and_meta(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    meta = client.get("/meta").json()
    assert meta["vintages"] == [202501, 202502, 202503]
    assert meta["latest_vintage"] == 202503


def test_national_balance_at_the_latest_vintage(client: TestClient) -> None:
    body = client.get("/balance/national").json()
    assert body["vintage"] == 202503
    assert [m["balance"] for m in body["months"]] == [2, -1, 2]
    assert body["total"] == {"admissions": 6, "separations": 3, "balance": 3}


def test_national_balance_as_first_announced(client: TestClient) -> None:
    body = client.get("/balance/national", params={"start": 202501, "end": 202501, "vintage": 202501}).json()
    assert body["months"] == [{"month": 202501, "admissions": 3, "separations": 1, "balance": 2}]


def test_unknown_vintage_is_404(client: TestClient) -> None:
    r = client.get("/balance/national", params={"vintage": 202412})
    assert r.status_code == 404
    assert "see /meta" in r.json()["detail"]


def test_months_are_validated(client: TestClient) -> None:
    for bad in ("202513", "201912", "2025-01"):
        assert client.get("/balance/states", params={"month": bad}).status_code == 422


def test_states_and_sectors(client: TestClient) -> None:
    states = client.get("/balance/states", params={"month": 202501}).json()
    assert {s["code"]: s["balance"] for s in states} == {"33": 1, "35": 1}
    assert client.get("/balance/sectors", params={"month": 202503}).json()[0]["code"] == "C"
    assert client.get("/balance/states", params={"month": 202412}).status_code == 404


def test_tech_jobs_filters(client: TestClient) -> None:
    national = client.get("/tech-jobs").json()
    assert [(r["month"], r["family_code"], r["state_code"]) for r in national] == [
        (202501, "2124", None),
        (202502, "2124", None),
        (202503, "3171", None),
    ]
    rio = client.get("/tech-jobs", params={"state": "33", "family": "3171"}).json()
    assert [(r["month"], r["balance"], r["median_admission_wage"]) for r in rio] == [(202503, 2, 5000.0)]
    assert client.get("/tech-jobs", params={"state": "SP"}).status_code == 422


def test_occupation(client: TestClient) -> None:
    body = client.get("/occupations/212405").json()
    assert body["name"] == "Analista de Desenvolvimento de Sistemas"
    assert [m["month"] for m in body["months"]] == [202501, 202502]
    assert client.get("/occupations/654321").status_code == 404
    assert client.get("/occupations/abc").status_code == 422


def test_etag_allows_conditional_requests(client: TestClient) -> None:
    first = client.get("/balance/national")
    tag = first.headers["etag"]
    assert first.headers["cache-control"] == "public, max-age=3600"
    again = client.get("/balance/national", headers={"If-None-Match": tag})
    assert again.status_code == 304
    assert again.content == b""


def test_openapi_documents_every_route(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    assert set(paths) == {
        "/health",
        "/meta",
        "/balance/national",
        "/balance/states",
        "/balance/sectors",
        "/tech-jobs",
        "/occupations/{code}",
    }
