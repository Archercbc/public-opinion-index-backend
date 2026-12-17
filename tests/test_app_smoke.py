"""
API smoke test：不連 MongoDB、不呼叫外部 API。

只確認 Flask app 能啟動、健康檢查正常、前端依賴的路由都有註冊。
MongoClient 已在 conftest.py 換成 mongomock（記憶體資料庫）。
"""
import pytest

from app import app as flask_app


@pytest.fixture
def client():
    flask_app.config["TESTING"] = True
    return flask_app.test_client()


def test_health(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.get_json() == {"status": "healthy"}


def test_index(client):
    res = client.get("/")
    assert res.status_code == 200
    assert "message" in res.get_json()


def test_unknown_route_returns_404(client):
    assert client.get("/api/__not_exist__").status_code == 404


# 前端 services 依賴的路由；改路徑時這裡會先失敗，提醒同步前端
EXPECTED_ROUTES = [
    "/api/legislators/",
    "/api/legislators/<identifier>",
    "/api/legislators/<identifier>/data",
    "/api/legislators/recall",
    "/api/politicians/",
    "/api/politicians/<identifier>",
    "/api/politicians/<identifier>/data",
    "/api/events/",
    "/api/events/<event_name>",
    "/api/events/<event_name>/timeline",
    "/api/events/<event_name>/data",
    "/api/election/analysis",
    "/api/visitor/record",
    "/api/visitor/stats",
    "/api/ai/chat",
    "/api/ai/explain-word",
]


@pytest.mark.parametrize("route", EXPECTED_ROUTES)
def test_route_registered(route):
    rules = {str(rule) for rule in flask_app.url_map.iter_rules()}
    assert route in rules
