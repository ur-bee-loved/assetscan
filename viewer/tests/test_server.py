import http.client
import json
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

VIEWER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(VIEWER))
sys.path.insert(0, str(VIEWER / "tests"))
import sample

import server as srv


@pytest.fixture
def data(tmp_path):
    return sample.write_sample(tmp_path / "data")


@pytest.fixture
def base(data):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.make_handler(data, srv.WEB_DIR, quiet=True))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def request(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request(method, path, body=body, headers=headers or {})
    res = conn.getresponse()
    payload = res.read()
    conn.close()
    return res, payload


def get_json(port, path):
    res, payload = request(port, "GET", path)
    return res.status, json.loads(payload)


def post_import(port, payload, **headers):
    body = json.dumps(payload).encode()
    return request(port, "POST", "/api/import", body,
                   {"Content-Type": "application/json", "Host": "pi.lan", **headers})


def test_status_and_lists(base):
    status, body = get_json(base, "/api/status")
    assert status == 200 and body["machines"] == 3 and body["runs"] == 5 and body["declined"] == 1
    assert len(get_json(base, "/api/machines")[1]["machines"]) == 3
    assert get_json(base, "/api/software")[1]["software"][0]["name"] == "Google Chrome"
    assert len(get_json(base, "/api/consents")[1]["consents"]) == 5
    assert len(get_json(base, "/api/runs")[1]["runs"]) == 5


def test_one_machine(base):
    status, body = get_json(base, "/api/machine?key=SN-PF3ABC12")
    assert status == 200 and body["hardware"]["asset_id"] == "SW-0101" and len(body["runs"]) == 2
    status, body = get_json(base, "/api/machine?key=SN-NOPE")
    assert status == 404 and "error" in body


def test_csv_export_is_a_download(base):
    res, body = request(base, "GET", "/api/export/hardware.csv?delimiter=semicolon")
    assert res.status == 200
    assert res.getheader("Content-Type") == "text/csv; charset=utf-8"
    assert res.getheader("Content-Disposition") == 'attachment; filename="hardware.csv"'
    assert body.startswith(b'\xef\xbb\xbf"asset_id";"serial_number"')
    assert request(base, "GET", "/api/export/passwords.csv")[0].status == 404
    assert request(base, "GET", "/api/export/hardware.csv?delimiter=tab")[0].status == 400


def test_static_files_and_headers(base):
    res, body = request(base, "GET", "/")
    assert res.status == 200 and b"assetscan" in body
    assert "default-src 'none'" in res.getheader("Content-Security-Policy")
    assert res.getheader("X-Content-Type-Options") == "nosniff"
    res, _ = request(base, "GET", "/js/viewer.js")
    assert res.getheader("Content-Type").startswith("text/javascript")
    for path in ("/../server.py", "/%2e%2e/server.py", "/js/../../inventory.py", "/api/nothing"):
        assert request(base, "GET", path)[0].status == 404, path


def test_only_import_accepts_a_post(base):
    assert request(base, "PUT", "/api/import", b"{}")[0].status == 405
    assert request(base, "DELETE", "/api/machine")[0].status == 405
    assert request(base, "POST", "/api/status", b"{}", {"Content-Type": "application/json"})[0].status == 405


def test_import_stores_a_run_once(base, data):
    payload = {"run": "20261222T100000Z_NEW_SN-NEW",
               "files": {"meta.json": json.dumps({"machine_key": "SN-NEW", "collected_utc": "2026-12-22T10:00:00Z",
                                                  "hardware": {"hostname": "NEW"}})}}
    res, body = post_import(base, payload)
    assert res.status == 201 and json.loads(body)["result"] == "imported"
    res, body = post_import(base, payload)
    assert res.status == 200 and json.loads(body)["result"] == "exists"
    assert (data / "runs" / "20261222T100000Z_NEW_SN-NEW" / "meta.json").is_file()
    assert get_json(base, "/api/status")[1]["machines"] == 4


def test_import_refusals(base, data):
    good = {"run": "20261222T100000Z_NEW_SN-NEW", "files": {"meta.json": '{"machine_key": "SN-NEW"}'}}
    assert post_import(base, good, **{"Sec-Fetch-Site": "cross-site"})[0].status == 403
    assert post_import(base, good, Origin="http://evil.example")[0].status == 403
    assert post_import(base, good, Origin="http://pi.lan:8080")[0].status == 201
    res, _ = request(base, "POST", "/api/import", b"run=x", {"Content-Type": "application/x-www-form-urlencoded"})
    assert res.status == 415
    assert request(base, "POST", "/api/import", b"{oops", {"Content-Type": "application/json"})[0].status == 400
    assert request(base, "POST", "/api/import", b"[]", {"Content-Type": "application/json"})[0].status == 400
    res, body = post_import(base, {"run": "../../etc", "files": {"meta.json": '{"machine_key": "x"}'}})
    assert res.status == 422 and "not a run folder name" in json.loads(body)["error"]
    res = request(base, "POST", "/api/import", b"{}",
                  {"Content-Type": "application/json", "Content-Length": str(srv.MAX_POST + 1)})[0]
    assert res.status == 413


def test_help_and_version(capsys):
    with pytest.raises(SystemExit) as exc:
        srv.main(["--version"])
    assert exc.value.code == 0 and srv.VERSION in capsys.readouterr().out
    with pytest.raises(SystemExit) as exc:
        srv.main(["--h"])
    assert exc.value.code == 0 and "AS_DATA" in capsys.readouterr().out
