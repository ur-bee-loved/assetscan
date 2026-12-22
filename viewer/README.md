# assetscan viewer

A web page of what the USB sticks collected: every machine, its programs and
its consent answers, organized and searchable, plus the same CSV files
`Export.ps1` writes, built from every stick at once. It runs on the Pi hub next
to portmap and netaudit, at `http://<pi>/assetscan/`, in the SPRAWL design
system. Python 3.10+, standard library only; no build step.

```sh
cd viewer
./server.py --open                              # the data/ folder here, http://localhost:8767/
./server.py -d /media/$USER/STICK/assetscan-data   # read a stick directly, no import
python3 tests/sample.py data                    # made-up machines, to look at the page first
```

## Getting the data in

The viewer keeps its own copy of the run folders in `data/runs/`, in the same
layout as `assetscan-data/runs/` on the stick. A run folder is never changed
or deleted by the page, and importing the same stick twice adds only the new
runs (a run folder's name is unique: UTC time, host and machine key).

| from | how |
|---|---|
| the page | **Import / export** tab, **Choose folder**, pick the stick's `assetscan-data` folder (or its `runs` folder). The browser asks once whether to upload the folder. The page reads only run folders that have a `meta.json`, skips `.partial` folders (a scan still being written, or one that was cut off) and every other file, asks the server which runs it already has, and sends only the new ones. |
| a shell | `rsync -r /media/$USER/STICK/assetscan-data/runs/ <pi>:assetscan/viewer/data/runs/` (or `scp -r`). The page sees them on its next load. |

The page needs a computer with the stick plugged in and a browser; it does
not have to be the Pi. Folder upload (`webkitdirectory`) works in current
Chrome, Edge and Firefox.

The server checks every uploaded run before writing it: the folder name must
look like one assetscan makes, only the files assetscan writes are accepted
(`meta.json`, `details.json`, `run.log` and its CSVs), each at most 4 MiB and
8 MiB per run, and `meta.json` must be JSON with a `machine_key`. It is written
in a hidden folder and renamed, so a half-written run is never shown.

## What the page shows

| tab | what |
|---|---|
| **Machines** | One row per machine, from its latest scan (the same merge as `Export.ps1`: `asset_id`, `department` and `location` are carried forward from an older scan when the latest left them blank). Bars by type, Windows version, manufacturer and department; clicking one filters the table. The search matches host, asset, serial, user, e-mail, MACs, model, OS and CPU, ignoring case and accents. Columns sort by clicking their header. |
| a machine | The 20 columns of the hardware sheet (the ones assetscan never reads, such as `acquired_in`, are marked as filled in the sheet), its components (`extra_hw`), every `other_information` item, its programs with a search, **what changed in its programs since the scan before** (added, removed, new version), every scan and every consent answer of that machine, and the warnings of its latest scan. |
| **Software** | Every program of every machine's latest scan, with how many machines have it and in which versions. Clicking a program lists those machines. |
| **Consent** | Every answer, declined scans and scans without the window (`QUICK.cmd`, `method=skipped`) included, filterable by answer. |
| **Import / export** | The import above, and the CSV downloads. |

The address keeps the view, its search and filters (`#view=software&q=chrome`,
`#machine=SN-PF3ABC12`), so a view can be bookmarked or sent to a colleague.
The language follows the browser, and the **Português / English** button
switches it; the choice is shared with the hub and portmap.

### State words

Each state has a SPRAWL signal and a glyph, so it reads without color too:

| consent | word | glyph |
|---|---|---|
| `yes` | accepted | ● acid |
| `no` | declined | ✕ alarm |
| `skipped` | no window | ◇ uv |
| missing | unknown | ○ static |

In the changes list, `+` (acid) is a program added, `−` (alarm) removed and
`~` (voltage) a new version. Bars and meters use one hue (ice) only, with the
count written next to them.

## Exports

`api/export/<name>.csv` (the **Export** panel), comma or semicolon. They are
built the way `Update-MasterFiles` builds them on the stick: UTF-8 with BOM,
every field quoted, CRLF, the sheets' own headers (`" location"`,
`" asset_id"` with the leading space).

| file | rows |
|---|---|
| `hardware.csv` | one per machine, latest scan |
| `software.csv` | the software sheet, one per program per machine, `other_information` filled as on the stick |
| `software_detail.csv` | one per program per machine, with host, serial, install date, architecture, scope and source |
| `consent.csv` | every answer, with the machine's merged `asset_id` |
| `extra_hw_info.csv` | one per machine: CPU, RAM, disk, GPU, board, BIOS |
| `other_information.csv` | one per machine, one column per item |
| `hardware_history.csv` | one per scan |

The column lists are in `inventory.py` and mirror `AssetScanLib.ps1`; a test
reads the PowerShell file and fails when the two differ, so a column added on
the stick side has to be added here too.

## On the Pi hub

```sh
cd ~ && git clone https://github.com/ur-bee-loved/assetscan.git
sudo ~/assetscan/viewer/deploy/install.sh
```

The installer installs `deploy/assetscan-viewer.service` with your user and
the checkout's folder filled in, creates `viewer/data/runs/`, and starts it on
`127.0.0.1:8767`. The hub's nginx publishes it at `/assetscan/`; the
`location` block and the hub card live in the portmap repository
(`deploy/nginx/hub.conf`, `hub/projects.json`), like netaudit's.

- **Sandbox:** it runs as the owner of the checkout, can write only to
  `viewer/data/`, and the files it writes there are readable by that user only.
- **Who can connect:** only nginx on the Pi itself (`IPAddressAllow=localhost`).
- After a `git pull`: `sudo systemctl restart assetscan-viewer`.
- Log: `journalctl -u assetscan-viewer -f`. Remove: `sudo viewer/deploy/install.sh --uninstall` (keeps `data/`).
- Deleting a run (a test scan, for example): remove its folder from
  `viewer/data/runs/`; the page drops it on the next load.

## Privacy and access

There is no login, as with portmap and netaudit: anyone who can open the hub
can see every machine, user name, e-mail address and consent answer, and can
upload run folders. The consent text tells people their data serves Sensorweb's
services; who on the LAN may read it is a decision for you (and possibly for
whoever handles LGPD at the company; this was not researched here). If it must be
restricted, nginx can ask for a password on this path alone:

```nginx
location /assetscan/ {
    auth_basic "assetscan";
    auth_basic_user_file /etc/nginx/assetscan.htpasswd;
    ...
}
```

(`sudo apt install apache2-utils` then `sudo htpasswd -c /etc/nginx/assetscan.htpasswd <name>`).
Basic authentication over plain `http://` sends the password readable on the
network; it keeps casual visitors out, not an attacker on the LAN.

## Layout

```
viewer/
  server.py            HTTP server: the API, the exports, the import
  inventory.py         reads and merges the run folders, writes the CSVs (no HTTP)
  web/index.html       the page
  web/css/             sprawl-tokens.css (copied from portmap), viewer.css
  web/js/viewer.js     the views
  web/js/model.js      functions without DOM access (tested with node --test)
  web/js/strings.js    English and Portuguese text
  deploy/              assetscan-viewer.service and install.sh
  tests/               pytest, and sample.py (made-up run folders)
  data/runs/           the imported run folders (git-ignored)
```

## Tests

```sh
cd viewer
python3 -m pytest -q tests
node --test web/tests/*.test.mjs
```
