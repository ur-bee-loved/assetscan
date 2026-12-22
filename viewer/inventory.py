"""Reads the run folders that assetscan writes on the USB stick and builds the
same views Export.ps1 builds: one row per machine (its latest run, with
asset_id, department and location carried forward from older runs), the
software of each machine's latest run, and every consent answer.

Standard library only. The column lists below mirror AssetScanLib.ps1;
tests/test_inventory.py fails when the two differ.
"""

import csv
import io
import json
import os
import re
import secrets
import shutil
import threading
from pathlib import Path

HARDWARE_HEADERS = {
    "asset_id": "asset_id",
    "serial_number": "serial_number",
    "mac_addr_wifi": "mac_addr_wifi",
    "mac_addr_eth": "mac_addr_eth",
    "mac_addr_extra": "mac_addr_extra",
    "type": "type",
    "user_id": "user_id",
    "department": "department",
    "model": "model",
    "manufacturer": "manufacturer",
    "os": "os",
    "extra_hw_info": "extra_hw_info",
    "key_type": "key_type",
    "hostname": "hostname",
    "acquired_in": "acquired_in",
    "receipt_number": "receipt_number",
    "location": " location",
    "status": "status",
    "approved_to_connect": "approved_to_connect",
    "last_log_change": "last_log_change",
}

SOFTWARE_HEADERS = {
    "asset_id": " asset_id",
    "title": "title",
    "publisher": "publisher",
    "version": "version",
    "department": "department",
    "usage": "usage",
    "url": "url",
    "is_paid": "is_paid",
    "licenses": "licenses",
    "internal_support_status": "internal_support_status",
    "last_log_change": "last_log_change",
    "other_information": "other_information",
}

SOFTWARE_COLUMNS = [
    "asset_id", "hostname", "serial_number", "name", "version", "publisher",
    "install_date", "architecture", "scope", "source", "install_location", "last_log_change",
]

CONSENT_COLUMNS = [
    "asset_id", "serial_number", "hostname", "user_id", "email", "accepted", "consent_date", "method", "statement",
]

EXTRA_HW_COLUMNS = [
    "machine_key", "asset_id", "hostname", "serial_number", "last_log_change", "cpu", "ram", "disk", "gpu", "board", "bios",
]

OTHER_INFO_COLUMNS = [
    "machine_key", "asset_id", "hostname", "serial_number", "last_log_change",
    "domain", "domain_joined", "dns_hostname", "system_family", "system_sku", "uuid",
    "chassis_serial", "board_serial", "bios_asset_tag", "bios_vendor", "secure_boot", "tpm",
    "os_edition", "os_language", "os_install_date", "last_boot", "registered_owner", "organization",
    "time_zone", "license_status", "firmware_product_key", "memory_modules", "disks", "volumes",
    "network_adapters", "ip_config", "gpu_drivers", "monitors", "battery", "antivirus", "printers",
    "scanned_by", "scanned_as_admin",
]

OPERATOR_FIELDS = ("asset_id", "department", "location")

# Files a run folder may hold; anything else in an upload is refused.
RUN_FILES = frozenset({
    "meta.json", "details.json", "run.log", "consent.csv", "hardware.csv", "extra_hw_info.csv",
    "other_information.csv", "software_detail.csv", "software.csv",
})
RUN_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,159}")
MAX_FILE = 4 * 1024 * 1024
MAX_RUN = 8 * 1024 * 1024

EXPORTS = ("hardware", "software", "software_detail", "consent", "extra_hw_info", "other_information", "hardware_history")


class ImportError_(ValueError):
    """An uploaded run that cannot be stored; the message says why."""


def clean(value):
    """The text of a value, as ConvertTo-CleanText makes it: control characters and runs of
    spaces become one space."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "True" if value else "False"
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f]", " ", str(value))).strip()


def info_text(value):
    """One value as text; lists are joined with "; " and their empty items left out
    (ConvertTo-InfoText)."""
    if isinstance(value, (list, tuple)):
        return "; ".join(t for t in (clean(x) for x in value) if t)
    return clean(value)


def prop(obj, name):
    return obj.get(name) if isinstance(obj, dict) else None


def as_text(obj, name):
    value = prop(obj, name)
    if value is None:
        return ""
    if isinstance(value, bool):
        return "True" if value else "False"
    return str(value)


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None


def read_csv(path):
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    except (OSError, UnicodeDecodeError, csv.Error):
        return []


def csv_bytes(columns, rows, delimiter=","):
    """CSV as Write-CsvFile writes it: UTF-8 with BOM, every field quoted, CRLF."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter=delimiter, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([row.get(c, "") for c in columns])
    return ("\ufeff" + out.getvalue()).encode("utf-8")


# ---------------------------------------------------------------- runs

class Run:
    __slots__ = ("collected_utc", "declined", "key", "meta", "name", "path")

    def __init__(self, name, path, meta):
        self.name = name
        self.path = path
        self.meta = meta
        self.key = str(meta["machine_key"])
        self.collected_utc = as_text(meta, "collected_utc")
        self.declined = bool(prop(meta, "declined"))

    @property
    def hardware(self):
        hw = prop(self.meta, "hardware")
        return hw if isinstance(hw, dict) else {}

    def software(self):
        return read_csv(self.path / "software_detail.csv")


def is_run_name(name):
    return bool(RUN_NAME.fullmatch(name)) and not name.endswith(".partial")


def load_runs(runs_dir):
    """Every finished run folder with a readable meta.json, oldest first. Folders still
    being written (.partial) and the server's own temporary folders are skipped."""
    runs = []
    try:
        entries = sorted(os.scandir(runs_dir), key=lambda e: e.name)
    except OSError:
        return runs
    for entry in entries:
        if not entry.is_dir() or not is_run_name(entry.name):
            continue
        meta = read_json(Path(entry.path) / "meta.json")
        if not isinstance(meta, dict) or not prop(meta, "machine_key"):
            continue
        runs.append(Run(entry.name, Path(entry.path), meta))
    runs.sort(key=lambda r: (r.collected_utc, r.name))
    return runs


def merge(runs):
    """One entry per machine_key over the collected (not declined) runs, as Merge-Runs:
    the latest run's hardware, with asset_id, department and location taken from the
    newest older run that has them when the latest leaves them blank."""
    groups = {}
    for run in runs:
        if not run.declined:
            groups.setdefault(run.key, []).append(run)
    machines = []
    for key, group in groups.items():
        latest = group[-1]
        hw = {k: as_text(latest.hardware, k) for k in HARDWARE_HEADERS}
        for field in OPERATOR_FIELDS:
            if hw[field]:
                continue
            for older in reversed(group[:-1]):
                value = as_text(older.hardware, field)
                if value:
                    hw[field] = value
                    break
        machines.append({"key": key, "hardware": hw, "runs": group, "latest": latest})
    machines.sort(key=lambda m: (m["hardware"]["hostname"].lower(), m["key"]))
    return machines


# ---------------------------------------------------------------- rows

def software_sheet_row(detail, hw):
    """ConvertTo-SoftwareSheetRecord: one row of the asset_manager_v3 software sheet."""
    row = {h: "" for h in SOFTWARE_HEADERS.values()}
    row[SOFTWARE_HEADERS["asset_id"]] = hw.get("asset_id", "")
    row["title"] = detail.get("name", "")
    row["publisher"] = detail.get("publisher", "")
    row["version"] = detail.get("version", "")
    row["department"] = hw.get("department", "")
    row["last_log_change"] = detail.get("last_log_change", "")
    extra = []
    for k in ("hostname", "serial_number", "install_date", "architecture", "scope", "source", "install_location"):
        text = info_text(detail.get(k)).replace("|", "/")
        if text:
            extra.append(f"{k}: {text}")
    other = " | ".join(extra)
    row["other_information"] = other if len(other) <= 30000 else other[:29997] + "..."
    return row


def consent_row(run, asset_id=None):
    consent = prop(run.meta, "consent")
    if not isinstance(consent, dict):
        return None
    hw = run.hardware
    row = {
        "asset_id": as_text(hw, "asset_id") if asset_id is None else asset_id,
        "serial_number": as_text(hw, "serial_number"),
        "hostname": as_text(hw, "hostname"),
        "user_id": as_text(hw, "user_id"),
    }
    for k in ("email", "accepted", "consent_date", "method", "statement"):
        row[k] = as_text(consent, k)
    return row


def linked(run, hw, section, columns):
    """A row of extra_hw_info.csv or other_information.csv, built from meta.json."""
    info = prop(run.meta, section)
    if not isinstance(info, dict):
        return None
    row = {"machine_key": run.key, "asset_id": hw.get("asset_id", ""), "hostname": hw.get("hostname", ""),
           "serial_number": hw.get("serial_number", ""), "last_log_change": hw.get("last_log_change", "")}
    for c in columns:
        if c not in row:
            row[c] = info_text(info.get(c))
    return row


def software_changes(machine):
    """Programs added, removed and changed between the latest run and the one before it."""
    runs = machine["runs"]
    if len(runs) < 2:
        return None

    def versions(run):
        out = {}
        for r in run.software():
            out.setdefault(r.get("name", ""), set()).add(r.get("version", ""))
        return out

    new, old = versions(runs[-1]), versions(runs[-2])
    changed = sorted(n for n in new.keys() & old.keys() if new[n] != old[n])
    return {
        "since": runs[-2].collected_utc,
        "added": [{"name": n, "version": ", ".join(sorted(new[n]))} for n in sorted(new.keys() - old.keys())],
        "removed": [{"name": n, "version": ", ".join(sorted(old[n]))} for n in sorted(old.keys() - new.keys())],
        "changed": [{"name": n, "from": ", ".join(sorted(old[n])), "to": ", ".join(sorted(new[n]))} for n in changed],
    }


# ---------------------------------------------------------------- inventory

class Inventory:
    """The runs folder, read again only when its contents change."""

    def __init__(self, runs_dir):
        self.runs_dir = Path(runs_dir)
        self._lock = threading.Lock()
        self._stamp = None
        self._state = None

    def _signature(self):
        try:
            entries = os.scandir(self.runs_dir)
        except OSError:
            return ()
        sig = []
        with entries:
            for e in entries:
                if e.is_dir() and is_run_name(e.name):
                    try:
                        sig.append((e.name, os.stat(Path(e.path) / "meta.json").st_mtime_ns))
                    except OSError:
                        sig.append((e.name, 0))
        return tuple(sorted(sig))

    def state(self):
        sig = self._signature()
        with self._lock:
            if self._state is None or sig != self._stamp:
                self._state = self._build()
                self._stamp = sig
            return self._state

    def _build(self):
        runs = load_runs(self.runs_dir)
        machines = merge(runs)
        by_key = {m["key"]: m for m in machines}
        software = {}
        for m in machines:
            rows = m["latest"].software()
            m["software"] = rows
            for r in rows:
                name = r.get("name", "")
                if not name:
                    continue
                entry = software.setdefault(name.lower(), {"name": name, "publishers": set(), "versions": {}, "machines": set()})
                if r.get("publisher"):
                    entry["publishers"].add(r["publisher"])
                entry["versions"].setdefault(r.get("version", ""), set()).add(m["key"])
                entry["machines"].add(m["key"])
        return {"runs": runs, "machines": machines, "by_key": by_key, "software": software}

    # ---- views sent to the page

    def run_names(self):
        """Every run folder name here, so the page uploads only the new ones."""
        return [n for n, _ in self._signature()]

    def status(self):
        s = self.state()
        consents = [r for r in (consent_row(run) for run in s["runs"]) if r]
        return {
            "machines": len(s["machines"]),
            "runs": len(s["runs"]),
            "declined": sum(1 for r in s["runs"] if r.declined),
            "programs": len(s["software"]),
            "installs": sum(len(m["software"]) for m in s["machines"]),
            "consents": len(consents),
            "last_run": s["runs"][-1].collected_utc if s["runs"] else "",
        }

    def machines(self):
        out = []
        for m in self.state()["machines"]:
            latest = m["latest"]
            consent = prop(latest.meta, "consent") or {}
            extra = prop(latest.meta, "extra_hw") or {}
            out.append({
                "key": m["key"],
                **{k: m["hardware"][k] for k in HARDWARE_HEADERS},
                "cpu": info_text(prop(extra, "cpu")),
                "ram": info_text(prop(extra, "ram")),
                "collected_utc": latest.collected_utc,
                "runs": len(m["runs"]),
                "programs": len(m["software"]),
                "warnings": len(prop(latest.meta, "warnings") or []),
                "consent": as_text(consent, "accepted"),
                "email": as_text(consent, "email"),
            })
        return out

    def machine(self, key):
        s = self.state()
        m = s["by_key"].get(key)
        if m is None:
            return None
        latest = m["latest"]
        meta = latest.meta
        warnings = prop(meta, "warnings")
        consents = [r for r in (consent_row(run, m["hardware"]["asset_id"]) for run in s["runs"] if run.key == key) if r]
        return {
            "key": key,
            "hardware": m["hardware"],
            "extra_hw": {k: info_text(v) for k, v in (prop(meta, "extra_hw") or {}).items()},
            "other_info": {k: info_text(v) for k, v in (prop(meta, "other_info") or {}).items()},
            "collected_utc": latest.collected_utc,
            "collected_local": as_text(meta, "collected_local"),
            "collected_by": as_text(meta, "collected_by"),
            "tool_version": as_text(meta, "tool_version"),
            "elevated": prop(meta, "elevated"),
            "warnings": [info_text(w) for w in warnings] if isinstance(warnings, list) else [],
            "runs": [{"name": r.name, "collected_utc": r.collected_utc, "programs": prop(r.meta, "software_count"),
                      "user_id": as_text(r.hardware, "user_id")} for r in reversed(m["runs"])],
            "consents": consents,
            "software": m["software"],
            "changes": software_changes(m),
        }

    def software(self):
        s = self.state()
        out = []
        for entry in s["software"].values():
            out.append({
                "name": entry["name"],
                "publisher": "; ".join(sorted(entry["publishers"])),
                "versions": [{"version": v, "machines": len(keys)} for v, keys in
                             sorted(entry["versions"].items(), key=lambda kv: (-len(kv[1]), kv[0]))],
                "machines": len(entry["machines"]),
                "keys": sorted(entry["machines"]),
            })
        out.sort(key=lambda e: (-e["machines"], e["name"].lower()))
        return out

    def consents(self):
        s = self.state()
        asset = {m["key"]: m["hardware"]["asset_id"] for m in s["machines"]}
        rows = []
        for run in s["runs"]:
            row = consent_row(run, asset.get(run.key))
            if row:
                rows.append({**row, "key": run.key, "known": run.key in asset, "run": run.name,
                             "collected_utc": run.collected_utc})
        return rows

    # ---- CSV files, as Export.ps1 writes them

    def export(self, name, delimiter=","):
        s = self.state()
        machines = s["machines"]
        if name == "hardware":
            rows = [{HARDWARE_HEADERS[k]: m["hardware"][k] for k in HARDWARE_HEADERS} for m in machines]
            return csv_bytes(list(HARDWARE_HEADERS.values()), rows, delimiter)
        if name == "hardware_history":
            rows = [{HARDWARE_HEADERS[k]: as_text(r.hardware, k) for k in HARDWARE_HEADERS} for r in s["runs"] if not r.declined]
            return csv_bytes(list(HARDWARE_HEADERS.values()), rows, delimiter)
        if name in ("software", "software_detail"):
            detail, sheet = [], []
            for m in machines:
                for r in m["software"]:
                    r = {**r, "asset_id": m["hardware"]["asset_id"]}
                    detail.append(r)
                    sheet.append(software_sheet_row(r, m["hardware"]))
            if name == "software":
                return csv_bytes(list(SOFTWARE_HEADERS.values()), sheet, delimiter)
            return csv_bytes(SOFTWARE_COLUMNS, detail, delimiter)
        if name == "consent":
            return csv_bytes(CONSENT_COLUMNS, self.consents(), delimiter)
        if name in ("extra_hw_info", "other_information"):
            section, columns = (("extra_hw", EXTRA_HW_COLUMNS) if name == "extra_hw_info"
                                else ("other_info", OTHER_INFO_COLUMNS))
            rows = [r for r in (linked(m["latest"], m["hardware"], section, columns) for m in machines) if r]
            return csv_bytes(columns, rows, delimiter)
        raise KeyError(name)


# ---------------------------------------------------------------- import

def check_run(name, files):
    """Refuses an uploaded run unless its folder name, file names, sizes and meta.json are
    what assetscan writes. Returns the files as bytes."""
    if not isinstance(name, str) or not is_run_name(name):
        raise ImportError_(f"not a run folder name: {str(name)[:80]!r}")
    if not isinstance(files, dict) or "meta.json" not in files:
        raise ImportError_(f"{name}: meta.json is missing")
    out, total = {}, 0
    for fname, content in files.items():
        if fname not in RUN_FILES:
            raise ImportError_(f"{name}: unexpected file {str(fname)[:80]!r}")
        if not isinstance(content, str):
            raise ImportError_(f"{name}/{fname}: the content must be text")
        data = content.encode("utf-8")
        if len(data) > MAX_FILE:
            raise ImportError_(f"{name}/{fname}: larger than {MAX_FILE // (1024 * 1024)} MiB")
        total += len(data)
        out[fname] = data
    if total > MAX_RUN:
        raise ImportError_(f"{name}: larger than {MAX_RUN // (1024 * 1024)} MiB")
    try:
        meta = json.loads(out["meta.json"].decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ImportError_(f"{name}: meta.json is not valid JSON") from None
    if not isinstance(meta, dict) or not isinstance(meta.get("machine_key"), str) or not meta["machine_key"]:
        raise ImportError_(f"{name}: meta.json has no machine_key")
    return out


def store_run(runs_dir, name, files):
    """Writes one run folder. "exists" when a folder with that name is already there (the
    same run imported again); the files are written in a hidden folder first and renamed,
    so the inventory never sees half a run."""
    data = check_run(name, files)
    runs_dir = Path(runs_dir)
    runs_dir.mkdir(parents=True, exist_ok=True)
    final = runs_dir / name
    if final.exists():
        return "exists"
    tmp = runs_dir / f".incoming-{secrets.token_hex(6)}"
    tmp.mkdir()
    try:
        for fname, content in data.items():
            (tmp / fname).write_bytes(content)
        try:
            os.rename(tmp, final)
        except OSError:
            if final.exists():
                return "exists"
            raise
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
    return "imported"
