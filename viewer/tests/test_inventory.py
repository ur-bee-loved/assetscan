import csv
import io
import json
import re
import sys
from pathlib import Path

import pytest

VIEWER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(VIEWER))
sys.path.insert(0, str(VIEWER / "tests"))
import sample

import inventory as inv

LIB = (VIEWER.parent / "usb" / "assetscan" / "AssetScanLib.ps1").read_text(encoding="utf-8")


def ps_block(name):
    m = re.search(rf"^\$script:{name} = (\[ordered\]@\{{|@\()(.*?)^[}})]", LIB, re.DOTALL | re.MULTILINE)
    assert m, name
    return m.group(2)


def ps_map(name):
    return dict(re.findall(r"^\s*(\w+)\s*=\s*'([^']*)'", ps_block(name), re.MULTILINE))


def ps_list(name):
    m = re.search(rf"^\$script:{name} = @\((.*?)\)\s*$", LIB, re.DOTALL | re.MULTILINE)
    assert m, name
    return re.findall(r"'([^']*)'", m.group(1))


def test_columns_match_the_powershell_library():
    assert inv.HARDWARE_HEADERS == ps_map("HardwareHeaders")
    assert list(inv.HARDWARE_HEADERS) == list(ps_map("HardwareHeaders"))
    assert inv.SOFTWARE_HEADERS == ps_map("SoftwareHeaders")
    assert inv.SOFTWARE_COLUMNS == ps_list("SoftwareColumns")
    assert inv.CONSENT_COLUMNS == ps_list("ConsentColumns")
    assert inv.EXTRA_HW_COLUMNS == ps_list("ExtraHwColumns")
    assert inv.OTHER_INFO_COLUMNS == ps_list("OtherInfoColumns")
    assert list(inv.OPERATOR_FIELDS) == ps_list("OperatorFields")


def test_run_files_are_the_ones_save_run_files_writes():
    written = set(re.findall(r"Join-Path \$(?:RunDir|partialDir) '([\w.]+)'", LIB))
    assert written <= inv.RUN_FILES
    assert "run.log" in inv.RUN_FILES


@pytest.fixture
def data(tmp_path):
    return sample.write_sample(tmp_path / "data")


@pytest.fixture
def inventory(data):
    return inv.Inventory(data / "runs")


def test_merge_keeps_the_latest_run_and_carries_operator_fields(inventory):
    machines = {m["key"]: m for m in inventory.machines()}
    assert set(machines) == {"SN-PF3ABC12", "SN-BRJ4567XY", "HN-RECEPCAO"}
    eng = machines["SN-PF3ABC12"]
    assert eng["runs"] == 2
    assert eng["os"] == "Windows 11 Pro 24H2 (26100)"
    assert (eng["asset_id"], eng["department"], eng["location"]) == ("SW-0101", "Engenharia", "Sala 3")
    assert eng["programs"] == 5
    assert eng["warnings"] == 1


def test_declined_runs_are_consent_rows_only(inventory):
    assert "HN-SW-DIR-02" not in {m["key"] for m in inventory.machines()}
    rows = inventory.consents()
    assert len(rows) == 5
    declined = [r for r in rows if r["accepted"] == "no"]
    assert len(declined) == 1 and declined[0]["hostname"] == "SW-DIR-02" and not declined[0]["known"]
    assert inventory.status()["declined"] == 1


def test_consent_rows_take_the_merged_asset_id(inventory):
    eng = [r for r in inventory.consents() if r["key"] == "SN-PF3ABC12"]
    assert [r["asset_id"] for r in eng] == ["SW-0101", "SW-0101"]


def test_partial_and_unreadable_folders_are_skipped(data):
    (data / "runs" / "20261220T000000Z_X.partial").mkdir()
    (data / "runs" / "20261220T000000Z_X.partial" / "meta.json").write_text('{"machine_key": "SN-X"}')
    (data / "runs" / "20261221T000000Z_Y_SN-Y").mkdir()
    (data / "runs" / "20261221T000000Z_Y_SN-Y" / "meta.json").write_text("{not json")
    (data / "runs" / ".incoming-abc").mkdir()
    assert len(inv.load_runs(data / "runs")) == 5


def test_meta_written_by_windows_powershell_is_read(tmp_path):
    # PS 5.1 writes BOM-less UTF-8; a BOM or CRLF must not matter either.
    run = tmp_path / "runs" / "20261201T000000Z_PC_SN-1"
    run.mkdir(parents=True)
    meta = {"machine_key": "SN-1", "collected_utc": "2026-12-01T00:00:00Z", "hardware": {"hostname": "PC"},
            "other_info": {"monitors": "DEL U2419H"}}
    (run / "meta.json").write_bytes(b"\xef\xbb\xbf" + json.dumps(meta, indent=4).replace("\n", "\r\n").encode())
    i = inv.Inventory(tmp_path / "runs")
    assert i.machines()[0]["hostname"] == "PC"
    assert i.machine("SN-1")["other_info"]["monitors"] == "DEL U2419H"
    assert i.machine("SN-1")["software"] == []


def test_software_summary_counts_machines_and_versions(inventory):
    chrome = next(s for s in inventory.software() if s["name"] == "Google Chrome")
    assert chrome["machines"] == 3
    assert chrome["versions"] == [{"version": "131.0.6778.86", "machines": 3}]
    assert inventory.software()[0]["name"] == "Google Chrome"


def test_changes_between_the_last_two_runs(inventory):
    changes = inventory.machine("SN-PF3ABC12")["changes"]
    assert changes["since"] == "2026-12-01T12:00:00Z"
    assert [a["name"] for a in changes["added"]] == ["7-Zip 24.08 (x64)", "Python 3.13.1 (64-bit)"]
    assert [r["name"] for r in changes["removed"]] == ["Python 3.12.7 (64-bit)"]
    assert inventory.machine("SN-BRJ4567XY")["changes"] is None
    assert inventory.machine("nope") is None


def test_inventory_rereads_when_a_run_arrives(data, inventory):
    assert inventory.status()["runs"] == 5
    sample.run(data, "20261222T100000Z", "NEW-PC", "SN-NEW", serial="NEW", programs=[("App", "1", "Pub")])
    assert inventory.status()["runs"] == 6
    assert "SN-NEW" in {m["key"] for m in inventory.machines()}


def parse(body, delimiter=","):
    assert body.startswith(b"\xef\xbb\xbf")
    text = body.decode("utf-8-sig")
    assert "\r\n" in text
    return list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))


@pytest.mark.parametrize("name", inv.EXPORTS)
def test_every_export_has_its_header(inventory, name):
    rows = parse(inventory.export(name))
    expected = {
        "hardware": list(inv.HARDWARE_HEADERS.values()), "hardware_history": list(inv.HARDWARE_HEADERS.values()),
        "software": list(inv.SOFTWARE_HEADERS.values()), "software_detail": inv.SOFTWARE_COLUMNS,
        "consent": inv.CONSENT_COLUMNS, "extra_hw_info": inv.EXTRA_HW_COLUMNS,
        "other_information": inv.OTHER_INFO_COLUMNS,
    }[name]
    assert rows[0] == expected


def test_hardware_export_is_the_sheet(inventory):
    rows = parse(inventory.export("hardware"))
    assert rows[0][16] == " location"
    assert len(rows) == 4
    eng = next(r for r in rows[1:] if r[13] == "SW-ENG-01")
    assert eng[0] == "SW-0101" and eng[16] == "Sala 3"
    assert len(parse(inventory.export("hardware_history"))) == 5


def test_software_exports_use_the_merged_asset_id(inventory):
    detail = parse(inventory.export("software_detail"))
    eng = [r for r in detail[1:] if r[1] == "SW-ENG-01"]
    assert len(eng) == 5 and {r[0] for r in eng} == {"SW-0101"}
    sheet = parse(inventory.export("software", ";"), ";")
    assert sheet[0][0] == " asset_id"
    row = next(r for r in sheet[1:] if r[1] == "Visual Studio Code")
    assert row[0] == "SW-0101" and row[4] == "Engenharia"
    assert row[11].startswith("hostname: SW-ENG-01 | serial_number: PF3ABC12 | install_date: 2024-11-01")


def test_other_information_export_one_item_per_column(inventory):
    rows = parse(inventory.export("other_information"))
    header = rows[0]
    eng = dict(zip(header, next(r for r in rows[1:] if r[0] == "SN-PF3ABC12")))
    assert eng["monitors"] == "DEL U2419H; LEN T24i-20"
    assert eng["asset_id"] == "SW-0101" and eng["tpm"] == "2.0, enabled"


def test_export_quotes_every_field_like_powershell():
    body = inv.csv_bytes(["a", "b"], [{"a": 'say "hi"', "b": "x;y"}], ";").decode("utf-8-sig")
    assert body == '"a";"b"\r\n"say ""hi""";"x;y"\r\n'


def test_info_text_matches_convertto_infotext():
    assert inv.info_text(["a", "", None, " b\tc "]) == "a; b c"
    assert inv.info_text(True) == "True"
    assert inv.info_text(None) == ""


# ---------------------------------------------------------------- import

def meta(key="SN-1"):
    return json.dumps({"machine_key": key, "collected_utc": "2026-12-01T00:00:00Z", "hardware": {"hostname": "PC"}})


def test_store_run_writes_and_then_reports_exists(tmp_path):
    runs = tmp_path / "runs"
    files = {"meta.json": meta(), "software_detail.csv": '"name"\r\n"App"\r\n'}
    assert inv.store_run(runs, "20261201T000000Z_PC_SN-1", files) == "imported"
    assert (runs / "20261201T000000Z_PC_SN-1" / "software_detail.csv").read_bytes() == b'"name"\r\n"App"\r\n'
    assert inv.store_run(runs, "20261201T000000Z_PC_SN-1", files) == "exists"
    assert [p.name for p in runs.iterdir()] == ["20261201T000000Z_PC_SN-1"]


@pytest.mark.parametrize("name", ["../evil", "runs/x", ".hidden", "x.partial", "", "a" * 200, "a b", "x\\y", None, 5])
def test_store_run_refuses_bad_folder_names(tmp_path, name):
    with pytest.raises(inv.ImportError_):
        inv.store_run(tmp_path / "runs", name, {"meta.json": meta()})
    assert not (tmp_path / "evil").exists()


@pytest.mark.parametrize("files, message", [
    ({}, "meta.json is missing"),
    ({"meta.json": meta(), "../x.csv": ""}, "unexpected file"),
    ({"meta.json": meta(), "notes.txt": ""}, "unexpected file"),
    ({"meta.json": "{oops"}, "not valid JSON"),
    ({"meta.json": "[]"}, "no machine_key"),
    ({"meta.json": json.dumps({"machine_key": ""})}, "no machine_key"),
    ({"meta.json": meta(), "run.log": 5}, "must be text"),
    ({"meta.json": meta(), "details.json": "x" * (inv.MAX_FILE + 1)}, "larger than"),
    ("not a dict", "meta.json is missing"),
])
def test_store_run_refuses_bad_contents(tmp_path, files, message):
    with pytest.raises(inv.ImportError_, match=message):
        inv.store_run(tmp_path / "runs", "20261201T000000Z_PC_SN-1", files)
    assert not (tmp_path / "runs" / "20261201T000000Z_PC_SN-1").exists()


def test_store_run_refuses_a_run_over_the_total_limit(tmp_path):
    big = "x" * (inv.MAX_FILE - 10)
    files = {"meta.json": meta(), "details.json": big, "run.log": big, "software.csv": "x" * 20}
    with pytest.raises(inv.ImportError_, match="larger than"):
        inv.store_run(tmp_path / "runs", "20261201T000000Z_PC_SN-1", files)
