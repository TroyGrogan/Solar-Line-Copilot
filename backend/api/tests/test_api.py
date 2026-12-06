from datetime import datetime, timezone

import pytest


def test_health_reports_the_line_clock_and_shift(client):
    h = client.get("/health").json()
    assert h["data"] == "live" and h["shift"] == 1
    assert datetime.fromisoformat(h["now"]) == datetime(2026, 12, 7, 11, 0, tzinfo=timezone.utc)  # 5 h after 06:00


def test_waiting_for_data(empty_client):
    assert empty_client.get("/health").json()["data"] == "waiting"
    assert empty_client.get("/oee").status_code == 404
    assert empty_client.get("/alerts").json() == []


def test_oee_is_the_product_of_its_factors(client):
    o = client.get("/oee", params={"shift": 1}).json()
    assert o["shift"] == 1 and o["window"] == {"start": "06:00", "end": "14:00"}
    assert o["oee"] == pytest.approx(o["availability"] * o["performance"] * o["quality"], abs=1e-3)
    assert 0.5 < o["oee"] < 0.95 and o["quality"] < 0.98  # the drift cost modules
    assert o["previous_shift_oee"] is None  # no data before 06:00
    # The jam is a stop at the stringer, not line downtime: the laminator's buffer covered part of it.
    assert o["downtime_min"] == 0 and o["availability"] == 1
    assert o["downtime"][0]["station"] == "STR-01" and o["downtime"][0]["reason"] == "Cell feed jam"
    assert o["downtime"][0]["minutes"] == pytest.approx(7, abs=0.3)  # seen on 10 s polls, shown to 0.1 min


def test_shift_without_data_is_404(client):
    assert client.get("/oee", params={"shift": 3}).status_code == 404
    assert client.get("/oee", params={"shift": 4}).status_code == 422
    assert client.get("/oee", params={"line": 2}).status_code == 404


def test_stations_in_line_order_with_shift_counts(client):
    s = client.get("/stations", params={"shift": 1}).json()
    assert [x["name"] for x in s] == ["Stringer", "Laminator", "IV tester"]
    rows = dict(client.conn.execute("SELECT station, count(*) FROM module_steps GROUP BY station").fetchall())
    assert all(x["cycles"] == rows[x["id"]] for x in s)
    lam = s[1]
    assert lam["band"] == [145.0, 150.0] and 145 < lam["metric"]["value"] < 152.5
    assert max(lam["trend"]) > 150 and len(lam["trend"]) <= 25
    assert "out of spec" in lam["note"]


def test_platen_trend(client):
    t = client.get("/stations/LAM-01/trend", params={"hours": 5}).json()
    assert t["band"] == [145.0, 150.0] and max(t["values"]) > 150 and t["to"] == "11:00"
    assert client.get("/stations/XYZ-01/trend").status_code == 404


def test_alerts_tell_the_drift_story_and_ack_persists(client):
    alerts = client.get("/alerts").json()
    rules = {a["title"] for a in alerts}
    assert {"Laminator platen out of spec", "Anomaly: laminator platen temperature",
            "Reject rate high at IV tester", "Stringer down: Cell feed jam"} <= rules
    spec = next(a for a in alerts if a["title"] == "Laminator platen out of spec")
    assert spec["severity"] == "crit" and not spec["active"] and "–" in spec["time"]

    crit = client.get("/alerts", params={"severity": "crit"}).json()
    assert crit and all(a["severity"] == "crit" for a in crit)
    assert client.post(f"/alerts/{spec['id']}/ack").json()["acknowledged"] is True
    assert spec["id"] in [a["id"] for a in client.get("/alerts", params={"acknowledged": True}).json()]
    assert client.post("/alerts/999999/ack").status_code == 404


def test_trace_of_a_module_laminated_hot(client):
    serial = client.conn.execute(
        """SELECT l.serial FROM module_steps l JOIN module_steps i ON i.serial = l.serial AND i.station = 'IVT-01'
           WHERE l.station = 'LAM-01' AND l.lam_peak_c > 151 ORDER BY l.completed_at LIMIT 1""").fetchone()[0]
    m = client.get(f"/modules/{serial.lower()}/trace").json()
    assert m["serial"] == serial and m["product"] == "SLC-400M" and m["work_order"].startswith("WO-")
    assert [s["tag"] for s in m["steps"]] == ["STR-01", "LAM-01", "IVT-01"]
    lam = m["steps"][1]
    assert lam["result"] in ("warn", "reject") and "above the 150 °C limit" in lam["note"]
    assert "alert from" in lam["note"]
    assert m["vs_nameplate"][0]["source"] == "400 W (0/+5 W)"
    assert client.get("/modules/SN-999999/trace").status_code == 404


def test_shift_report_is_built_from_the_data(client):
    r = client.post("/reports/shift", params={"shift": 1}).json()
    assert r["title"] == "Line 1 · 1st shift summary"
    happened = r["sections"][0]["body"]
    assert "Laminator platen out of spec" in happened and "Cell feed jam" in happened
    assert r["oee"]["good"] > 0


def test_documents_list_with_chunk_counts(library_client):
    docs = {d["id"]: d for d in library_client.get("/documents").json()}
    assert docs["slc-400m"]["chunks"] == 2 and docs["slc-400m"]["pages"] is None
    assert docs["rec"]["pages"] == 2


def test_document_specs_one_row_per_parameter(library_client):
    specs = {s["symbol"]: s for s in library_client.get("/documents/slc-400m").json()["specs"]}
    assert list(specs) == ["Pmax", "γ"]  # display order, not insert order
    assert (specs["γ"]["value"], specs["γ"]["unit"], specs["γ"]["source"]) == ("−0.34", "%/°C", "Temperature characteristics")
    isc = library_client.get("/documents/rec").json()["specs"][0]
    assert (isc["value"], isc["source"]) == ("8.88–9.11", "p.2 · 2 models")
    assert library_client.get("/documents/nope").status_code == 404


def test_document_search_finds_the_400w_temperature_coefficient(library_client):
    res = library_client.get("/documents/search", params={"q": "What's the temperature coefficient on our 400W panel?"}).json()
    top = res["results"][0]
    assert res["total_chunks"] == 4
    assert (top["doc_id"], top["section"], top["chunk"]) == ("slc-400m", "Temperature characteristics", 1)


def test_search_sees_a_reingest(library_client):
    assert library_client.get("/documents/search", params={"q": "laminator"}).json()["results"] == []
    library_client.conn.execute(
        "INSERT INTO documents (id, title, type, origin, file) VALUES ('sop', 'SOP-LAM-002 Laminator operation', 'sop', 'internal', 'x.md')")
    library_client.conn.execute("INSERT INTO doc_chunks VALUES ('sop', 0, NULL, '4.1 Platen temperature', 'Hold 145 to 150 °C.')")
    res = library_client.get("/documents/search", params={"q": "laminator"}).json()
    assert res["total_chunks"] == 5 and res["results"][0]["doc_id"] == "sop"


def test_ask_rejects_unknown_provider_and_effort(client):
    assert client.post("/ask", json={"question": "hi", "provider": "other"}).status_code == 422
    assert client.post("/ask", json={"question": "hi", "effort": "off"}).status_code == 422
    assert client.post("/ask", json={"question": ""}).status_code == 422


def test_erp_status_follows_the_sync(client):
    conn = client.conn
    try:
        assert client.get("/erp/status").json()["label"] == "Not synced"
        conn.execute("INSERT INTO erp_sync (system, attempted_at, synced_at) VALUES ('NetSuite-style mock', now(), now() - interval '40 s')")
        conn.execute("UPDATE work_orders SET quantity_built = 300")
        e = client.get("/erp/status").json()
        assert (e["state"], e["label"], e["last_sync"], e["error"]) == ("run", "Synced", "40 s ago", None)
        assert (e["work_order"], e["product"], e["ordered"], e["pushed_finished"]) == ("WO-2612-001", "SLC-400M", 1500, 300)
        assert e["finished"] == conn.execute(
            "SELECT count(*) FROM module_steps WHERE station = 'IVT-01' AND result = 'pass'").fetchone()[0] > 0

        conn.execute("UPDATE erp_sync SET error = 'Can''t reach the ERP (ConnectError)'")
        assert client.get("/erp/status").json()["state"] == "fault"
        conn.execute("UPDATE erp_sync SET error = NULL, attempted_at = now() - interval '10 min'")
        assert client.get("/erp/status").json()["label"] == "Sync stopped"
    finally:
        conn.execute("DELETE FROM erp_sync")
        conn.execute("UPDATE work_orders SET quantity_built = 0")


def test_erp_status_without_an_open_order(empty_client):
    e = empty_client.get("/erp/status").json()
    assert (e["state"], e["work_order"], e["last_sync"]) == ("idle", None, "never")
