#!/usr/bin/env python3
"""Made-up run folders in the layout Collect.ps1 writes, for the tests and for a
look at the page without a stick:

    python3 tests/sample.py data      # then ./server.py --open
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import inventory as inv

STATEMENT = ("Eu estou ciente de que algumas informações do meu sistema serão coletadas visando a "
             "melhora de serviços e organização de dados da Sensorweb")

PROGRAMS = {
    "office": [("Microsoft 365 Apps for business - pt-br", "16.0.17928.20156", "Microsoft Corporation"),
               ("Google Chrome", "131.0.6778.86", "Google LLC"),
               ("7-Zip 24.08 (x64)", "24.08", "Igor Pavlov"),
               ("Adobe Acrobat Reader (64-bit)", "24.004.20220", "Adobe")],
    "eng": [("AutoCAD 2024 - Português (Brasil)", "24.3.61.0", "Autodesk"),
            ("Google Chrome", "131.0.6778.86", "Google LLC"),
            ("Python 3.12.7 (64-bit)", "3.12.7150.0", "Python Software Foundation"),
            ("Visual Studio Code", "1.95.3", "Microsoft Corporation"),
            ("7-Zip 24.08 (x64)", "24.08", "Igor Pavlov")],
}


def write_csv(path, columns, rows):
    path.write_bytes(inv.csv_bytes(columns, rows))


def run(data, stamp, host, key, *, serial="", hw=None, programs=(), email="", accepted="yes", method="dialog",
        extra=None, other=None, warnings=()):
    utc = f"{stamp[0:4]}-{stamp[4:6]}-{stamp[6:8]}T{stamp[9:11]}:{stamp[11:13]}:{stamp[13:15]}Z"
    local = f"{stamp[0:4]}-{stamp[4:6]}-{stamp[6:8]} {int(stamp[9:11]) - 3:02d}:{stamp[11:13]}:{stamp[13:15]}"
    declined = accepted == "no"
    hardware = {k: "" for k in inv.HARDWARE_HEADERS}
    hardware.update({"hostname": host, "serial_number": serial, "last_log_change": local})
    hardware.update(hw or {})
    consent = {"accepted": accepted, "email": "" if declined else email, "consent_date": local, "method": method,
               "statement": "" if method == "skipped" else STATEMENT}
    meta = {"schema": 2, "tool_version": "1.0.0", "machine_key": key, "collected_utc": utc,
            "collected_local": f"{local} -03:00", "warnings": list(warnings), "consent": consent, "hardware": hardware}
    if declined:
        meta["declined"] = True
    else:
        meta.update({"collected_by": f"EMPRESA\\{hardware.get('user_id') or 'ti'}", "elevated": False,
                     "software_count": len(programs), "extra_hw": extra or {}, "other_info": other or {}})
    folder = Path(data) / "runs" / f"{stamp}_{host}_{'DECLINED' if declined else key}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    consent_row = {"asset_id": hardware["asset_id"], "serial_number": serial, "hostname": host,
                   "user_id": hardware["user_id"], **consent}
    write_csv(folder / "consent.csv", inv.CONSENT_COLUMNS, [consent_row])
    if declined:
        return folder
    rows = [{"asset_id": hardware["asset_id"], "hostname": host, "serial_number": serial, "name": n, "version": v,
             "publisher": p, "install_date": "2024-11-01", "architecture": "64-bit", "scope": "machine",
             "source": "registry", "install_location": "", "last_log_change": local} for n, v, p in programs]
    write_csv(folder / "software_detail.csv", inv.SOFTWARE_COLUMNS, rows)
    (folder / "run.log").write_text(f"{local} [INFO] assetscan 1.0.0 on {host}\n", encoding="utf-8")
    return folder


def write_sample(data):
    other = {"domain": "EMPRESA", "domain_joined": "yes", "secure_boot": "on", "tpm": "2.0, enabled",
             "os_edition": "Professional", "monitors": ["DEL U2419H", "LEN T24i-20"], "antivirus": ["Windows Defender"],
             "scanned_as_admin": "no"}
    run(data, "20261201T120000Z", "SW-ENG-01", "SN-PF3ABC12", serial="PF3ABC12",
        hw={"asset_id": "SW-0101", "department": "Engenharia", "location": "Sala 3", "type": "Notebook",
            "manufacturer": "LENOVO", "model": "ThinkPad E14 Gen 5 (21JK0083BR)", "os": "Windows 11 Pro 23H2 (22631)",
            "user_id": "ana.souza", "mac_addr_wifi": "A4:C3:F0:11:22:33", "mac_addr_eth": "",
            "key_type": "OEM:DM", "extra_hw_info": "CPU: Intel(R) Core(TM) i5-1335U (10C/12T) | RAM: 16 GB"},
        programs=PROGRAMS["eng"][:-1], email="ana.souza@empresa.com.br",
        extra={"cpu": "Intel(R) Core(TM) i5-1335U (10C/12T)", "ram": "16 GB (2 modules)", "disk": "512 GB NVMe",
               "gpu": "Intel(R) Iris(R) Xe Graphics", "board": "LENOVO 21JK0083BR", "bios": "R2DET40W (1.20) (2024-03-01)"},
        other=other)
    run(data, "20261215T133000Z", "SW-ENG-01", "SN-PF3ABC12", serial="PF3ABC12",
        hw={"type": "Notebook", "manufacturer": "LENOVO", "model": "ThinkPad E14 Gen 5 (21JK0083BR)",
            "os": "Windows 11 Pro 24H2 (26100)", "user_id": "ana.souza", "mac_addr_wifi": "A4:C3:F0:11:22:33",
            "key_type": "OEM:DM", "extra_hw_info": "CPU: Intel(R) Core(TM) i5-1335U (10C/12T) | RAM: 16 GB"},
        programs=[*PROGRAMS["eng"][:2], ("Python 3.13.1 (64-bit)", "3.13.1150.0", "Python Software Foundation"),
                  *PROGRAMS["eng"][3:]],
        email="ana.souza@empresa.com.br",
        extra={"cpu": "Intel(R) Core(TM) i5-1335U (10C/12T)", "ram": "16 GB (2 modules)", "disk": "512 GB NVMe",
               "gpu": "Intel(R) Iris(R) Xe Graphics", "board": "LENOVO 21JK0083BR", "bios": "R2DET40W (1.20) (2024-03-01)"},
        other=other, warnings=["Win32_Tpm: access denied (not elevated)"])
    run(data, "20261215T140500Z", "SW-ADM-07", "SN-BRJ4567XY", serial="BRJ4567XY",
        hw={"department": "Administrativo", "type": "Desktop", "manufacturer": "HP", "model": "HP ProDesk 400 G7 SFF",
            "os": "Windows 10 Pro 22H2 (19045)", "user_id": "carlos.lima", "mac_addr_eth": "9C:7B:EF:44:55:66",
            "key_type": "Retail"},
        programs=PROGRAMS["office"], email="carlos.lima@empresa.com.br",
        extra={"cpu": "Intel(R) Core(TM) i5-10500 (6C/12T)", "ram": "8 GB (1 module)", "disk": "256 GB SSD",
               "gpu": "Intel(R) UHD Graphics 630", "board": "HP 8767", "bios": "S07 Ver. 02.15.00 (2023-08-10)"},
        other={**other, "domain_joined": "no", "secure_boot": "off", "tpm": ""})
    run(data, "20261216T090000Z", "RECEPCAO", "HN-RECEPCAO", programs=PROGRAMS["office"][:2], accepted="skipped",
        method="skipped", hw={"type": "Desktop", "manufacturer": "Positivo", "model": "POS-EIH110CR",
                               "os": "Windows 10 Pro 22H2 (19045)", "user_id": "recepcao"},
        extra={"cpu": "Intel(R) Celeron(R) G3930 (2C/2T)", "ram": "4 GB"})
    run(data, "20261216T091500Z", "SW-DIR-02", "HN-SW-DIR-02", accepted="no")
    return Path(data)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: tests/sample.py DATA_DIR")
    print(write_sample(sys.argv[1]))
