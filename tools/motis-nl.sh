#!/bin/bash
# The Dutch MOTIS server (NL1-RegionsAndMotis.md 2.4). Usage: tools/motis-nl.sh fetch|import|serve|stop|status
#   fetch   download the pinned MOTIS binary, today's gtfs-nl.zip and (when older than 3 months) the Geofabrik NL extract
#   import  render config/motis-nl.yml (first_day = today) and run `motis import` under a memory watchdog
#   serve   start `motis server` in the background on port 8080 (data/motis-nl/server.pid)
#   stop    stop it
#   status  binary, feed (hash, validity), import, server
# Everything lives in the git-ignored data/motis-nl/. The import peaks at about 5.3 GB: run it alone (no model server).
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
D="$ROOT/data/motis-nl"
VERSION="v2.11.4"                                                                    # pinned (spike/motis/REPORT.md "Pins")
MOTIS_SHA256="b521bb29c961a3b994ff4dac663778ba64fee7b4cfaf3f2b20ff1d5e1d15e0dc"      # motis-linux-amd64.tar.bz2
MOTIS_URL="https://github.com/motis-project/motis/releases/download/$VERSION/motis-linux-amd64.tar.bz2"
GTFS_URL="https://gtfs.ovapi.nl/nl/gtfs-nl.zip"
OSM_URL="https://download.geofabrik.de/europe/netherlands-latest.osm.pbf"
UA="YourDayTrip-MVP/0.1 (private prototype; github.com/PFig420/yourdaytrip)"        # OVapi asks clients to identify themselves
NUM_DAYS="${NUM_DAYS:-45}"            # the feed covers about six weeks; changing it needs a fresh data folder (done below)
OSM_MAX_AGE_DAYS=90
MIN_AVAIL_KB=358400                   # the watchdog kills the import below 350 MiB available
mkdir -p "$D"

age_days() { echo $(( ( $(date +%s) - $(stat -c %Y "$1") ) / 86400 )); }

cmd_fetch() {
  if [ ! -x "$D/motis" ]; then
    curl -fL -A "$UA" -o "$D/motis.tar.bz2" "$MOTIS_URL" || exit 1
    echo "$MOTIS_SHA256  $D/motis.tar.bz2" | sha256sum -c - || { rm -f "$D/motis.tar.bz2"; exit 1; }
    tar -xjf "$D/motis.tar.bz2" -C "$D" motis 2>/dev/null || { (cd "$D" && tar -xjf motis.tar.bz2); }
    [ -x "$D/motis" ] || { echo "the archive holds no ./motis"; exit 1; }
  fi
  curl -fL -A "$UA" -o "$D/gtfs-nl.zip.new" "$GTFS_URL" || exit 1
  mv "$D/gtfs-nl.zip.new" "$D/gtfs-nl.zip"
  if [ ! -f "$D/netherlands.osm.pbf" ] || [ "$(age_days "$D/netherlands.osm.pbf")" -gt "$OSM_MAX_AGE_DAYS" ]; then
    curl -fL -A "$UA" -o "$D/netherlands.osm.pbf.new" "$OSM_URL" || exit 1
    mv "$D/netherlands.osm.pbf.new" "$D/netherlands.osm.pbf"
  fi
  cmd_status
}

cmd_import() {
  [ -x "$D/motis" ] && [ -f "$D/gtfs-nl.zip" ] && [ -f "$D/netherlands.osm.pbf" ] || { echo "run: $0 fetch"; exit 1; }
  pgrep -f "$D/motis server" >/dev/null && { echo "the server is running: $0 stop first"; exit 1; }
  # a changed num_days is not noticed by MOTIS: start from an empty data folder (spike note)
  if [ "$(cat "$D/.num_days" 2>/dev/null)" != "$NUM_DAYS" ]; then rm -rf "$D/data"; fi
  echo "$NUM_DAYS" > "$D/.num_days"
  sed -e "s/@FIRST_DAY@/$(date +%F)/" -e "s/@NUM_DAYS@/$NUM_DAYS/" "$ROOT/config/motis-nl.yml" > "$D/config.yml"
  cd "$D" || exit 1
  : > mem.log
  STOP=$(mktemp)
  ( while [ -f "$STOP" ]; do
      av=$(awk '/MemAvailable/{print $2}' /proc/meminfo)
      echo "$(date +%T) avail_kB=$av" >> mem.log
      if [ "$av" -lt "$MIN_AVAIL_KB" ]; then
        echo "WATCHDOG $(date +%T) MemAvailable ${av} kB: killing the import" >> import.log
        pkill -f "$D/motis import"; break
      fi
      sleep 2
    done ) &
  /usr/bin/time -v "$D/motis" import >> import.log 2>&1
  rc=$?
  rm -f "$STOP"; wait
  echo "== finished $(date +%T) exit $rc; lowest MemAvailable $(awk -F= "{print \$2}" mem.log | sort -n | head -1) kB" >> import.log
  tail -3 import.log
  exit $rc
}

cmd_serve() {
  [ -d "$D/data" ] || { echo "run: $0 import"; exit 1; }
  pgrep -f "$D/motis server" >/dev/null && { echo "already running"; exit 0; }
  cd "$D" || exit 1
  nohup "$D/motis" server > server.log 2>&1 &
  echo $! > server.pid
  for _ in $(seq 1 60); do
    curl -s -m 2 "http://127.0.0.1:8080/api/v1/map/initial" >/dev/null 2>&1 && { echo "up (pid $(cat server.pid))"; return 0; }
    sleep 1
  done
  echo "the server did not answer in 60 s; see $D/server.log"; exit 1
}

cmd_stop() { pkill -f "$D/motis server" && echo stopped || echo "not running"; rm -f "$D/server.pid"; }

cmd_status() {
  echo "motis:   $([ -x "$D/motis" ] && "$D/motis" --version 2>&1 | head -1 || echo missing)  (pinned $VERSION)"
  if [ -f "$D/gtfs-nl.zip" ]; then
    echo "feed:    $(sha256sum "$D/gtfs-nl.zip" | cut -c1-16)...  fetched $(date -r "$D/gtfs-nl.zip" +%F)  $(python3 - "$D/gtfs-nl.zip" <<'PY'
import sys, zipfile
z = zipfile.ZipFile(sys.argv[1])
if "feed_info.txt" in z.namelist():
    r = z.read("feed_info.txt").decode("utf-8", "ignore").splitlines()
    h, v = r[0].split(","), r[1].split(",")
    d = dict(zip(h, v))
    print("valid", d.get("feed_start_date"), "to", d.get("feed_end_date"), "version", d.get("feed_version"))
PY
)"
  else echo "feed:    missing"; fi
  echo "osm:     $([ -f "$D/netherlands.osm.pbf" ] && echo "fetched $(date -r "$D/netherlands.osm.pbf" +%F) ($(age_days "$D/netherlands.osm.pbf") days old)" || echo missing)"
  echo "import:  $([ -f "$D/data/timetable_metrics.json" ] && echo "done $(date -r "$D/data/tt.bin" +%F), num_days $(cat "$D/.num_days" 2>/dev/null), first_day $(grep -m1 first_day "$D/config.yml" 2>/dev/null | awk '{print $2}')" || echo "not done")"
  if curl -s -m 2 "http://127.0.0.1:8080/api/v1/map/initial" >/dev/null 2>&1; then echo "server:  up on :8080"; else echo "server:  down"; fi
}

case "${1:-}" in
  fetch) cmd_fetch ;; import) cmd_import ;; serve) cmd_serve ;; stop) cmd_stop ;; status) cmd_status ;;
  *) echo "usage: $0 fetch|import|serve|stop|status"; exit 2 ;;
esac
