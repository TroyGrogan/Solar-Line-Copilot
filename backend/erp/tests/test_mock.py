from fastapi.testclient import TestClient

from erp.mock import BASE, create_app


def put(c, key, order, quantity):
    return c.put(f"{BASE}/workOrderCompletion/eid:{key}",
                 json={"createdFrom": {"id": order}, "quantity": quantity, "tranDate": "2026-12-07T06:00:00+00:00"})


def test_starts_with_released_orders(tmp_path):
    c = TestClient(create_app(tmp_path / "erp.json", seed=[5, 3]))
    items = c.get(f"{BASE}/workOrder").json()["items"]
    assert [(w["quantity"], w["status"]["id"], w["built"]) for w in items] == [(5, "released", 0), (3, "released", 0)]
    assert items[0]["tranId"].startswith("WO-") and items[0]["assemblyItem"]["refName"] == "SLC-400M"


def test_completion_upsert_never_double_counts(tmp_path):
    c = TestClient(create_app(tmp_path / "erp.json", seed=[5]))
    assert put(c, "WO-1.h06", "101", 2).status_code == 204
    assert put(c, "WO-1.h06", "101", 2).status_code == 204  # a retry
    assert c.get(f"{BASE}/workOrder/101").json()["built"] == 2
    put(c, "WO-1.h06", "101", 3)  # the hour's count grew: replaced, not added
    put(c, "WO-1.h07", "101", 1)
    wo = c.get(f"{BASE}/workOrder/101").json()
    assert (wo["built"], wo["status"]["id"]) == (4, "inProcess")


def test_a_built_order_makes_the_planner_release_the_next(tmp_path):
    c = TestClient(create_app(tmp_path / "erp.json", seed=[2]))
    put(c, "k", "101", 2)
    items = c.get(f"{BASE}/workOrder").json()["items"]
    assert [(w["id"], w["status"]["id"]) for w in items] == [("101", "built"), ("102", "released")]


def test_unknown_order_is_a_netsuite_style_404(tmp_path):
    c = TestClient(create_app(tmp_path / "erp.json"))
    r = put(c, "k", "999", 1)
    assert r.status_code == 404 and r.json()["detail"]["o:errorDetails"][0]["o:errorCode"] == "NONEXISTENT_ID"
    assert c.get(f"{BASE}/workOrder/999").status_code == 404
    assert put(c, "k", "101", -1).status_code == 422


def test_state_survives_a_restart(tmp_path):
    put(TestClient(create_app(tmp_path / "erp.json", seed=[5])), "k", "101", 4)
    again = TestClient(create_app(tmp_path / "erp.json", seed=[9, 9]))  # the seed only applies to a new file
    assert [(w["quantity"], w["built"]) for w in again.get(f"{BASE}/workOrder").json()["items"]] == [(5, 4)]
