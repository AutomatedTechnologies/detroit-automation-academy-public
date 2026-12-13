#!/usr/bin/env python3
"""Estate API endpoint generator — Detroit Automation Academy.

Derives the additional static-JSON endpoints from the estate's own data:
live fetches (detroit-live-data origin + site) and the local repo copy's
static GTFS-derived files (routes-3d, peoplemover-3d). No invented data:
every field in every output is copied or computed from a named source,
and each output stamps generated_at + source generated_at values.

Outputs (intended served paths, all under the already-deployed live-data/
directory — OP-21 safe, no new top-level directory):
  live-data/index.json            discovery index
  live-data/status.json           status / health
  live-data/routes.json           unified route registry
  live-data/stops.json            unified stop registry
  live-data/vehicles-ddot.json    vehicles filtered by agency
  live-data/vehicles-smart.json
  live-data/vehicles-qline.json
  live-data/weather.json          Dee weather SNAPSHOT (NWS, sourced)
  live-data/publications.json     publications index from feed.xml/sitemap.xml

Regeneration: run alongside the existing feed publisher (transit files on
its ~5-minute cadence; weather.json hourly; publications.json on publish).
Until that wiring is approved, outputs of a single run are a dated
snapshot of the live sources at generated_at — weather.json and
publications.json declare "nature": "snapshot" in-file for that reason.

Usage: python3 generate_estate_api_endpoints.py --repo <repo copy> --out <staging dir>
"""
import argparse, collections, json, math, sys, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timezone

DATA = "https://automatedtechnologies.github.io/detroit-live-data/live-data"
SITE = "https://www.detroitautomationacademy.com"
UA = {"User-Agent": "DetroitAutomationAcademy-API-generator (detroitautomationacademy.com)"}

def fetch_json(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)

def fetch_text(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "replace")

def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")

def presence(records):
    c = collections.Counter()
    for r in records:
        c.update(r.keys())
    return {k: c[k] for k in sorted(c)}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--skip-weather", action="store_true",
                    help="keep the existing weather.json in --out (hourly weather guard)")
    args = ap.parse_args()
    import os
    os.makedirs(args.out, exist_ok=True)
    gen = now_iso()
    validation = {"generated_at": gen, "files": {}}

    def load_repo(p):
        with open(os.path.join(args.repo, p)) as f:
            return json.load(f)

    def write(name, obj):
        path = os.path.join(args.out, name)
        if name == "weather.json" and args.skip_weather and os.path.exists(path):
            validation["files"][name] = {"bytes": os.path.getsize(path), "parses": True, "kept": "skip-weather"}
            return obj
        with open(path, "w") as f:
            json.dump(obj, f, indent=1)
        validation["files"][name] = {"bytes": os.path.getsize(path), "parses": True}
        return obj

    # ---- live sources -------------------------------------------------
    # Remedy 2026-12-12: prefer the just-built local feed files in --out
    # over the data-origin mirror. The mirror refreshes on its own sparse
    # schedule, so fetching it made every split/status endpoint stale
    # (vehicles-ddot.json froze at 18:54Z while vehicles.json was fresh).
    def load_live(name):
        local = os.path.join(args.out, name)
        if os.path.exists(local):
            try:
                with open(local) as f:
                    return json.load(f)
            except Exception:
                pass
        return fetch_json(f"{DATA}/{name}")
    vehicles = load_live("vehicles.json")
    alerts = load_live("alerts.json")
    adherence = load_live("adherence.json")
    trip_updates = load_live("trip-updates.json")
    smart_tu = load_live("smart-trip-updates.json")
    try:
        route_meta = fetch_json(f"{SITE}/live-data/route-meta.json")
        route_meta_src = f"{SITE}/live-data/route-meta.json"
    except Exception:
        route_meta = load_repo("live-data/route-meta.json")
        route_meta_src = "repo copy live-data/route-meta.json"

    # ---- vehicles by agency -------------------------------------------
    by_agency = {}
    for ag in ("ddot", "smart", "qline"):
        subset = [v for v in vehicles["vehicles"] if v["agency"] == ag]
        by_agency[ag] = write(f"vehicles-{ag}.json", {
            "generated_at": vehicles["generated_at"],
            "source_file": f"{DATA}/vehicles.json",
            "nature": "live-mirror — regenerated with the feed publisher (~5 min cadence, 30-min heartbeat); this staged copy is the run snapshot",
            "agency": ag, "count": len(subset), "vehicles": subset,
            "field_presence": presence(subset)})

    # ---- status / health ----------------------------------------------
    src_status = {}
    for ag, s in vehicles["sources"].items():
        src_status[ag] = {"ok": s.get("ok"), "at": s.get("at"),
                          "vehicles": s.get("vehicles"), "unmatched": s.get("unmatched")}
    gen_dt = datetime.fromisoformat(vehicles["generated_at"].replace("Z", "+00:00"))
    age = int((datetime.now(timezone.utc) - gen_dt).total_seconds())
    status = write("status.json", {
        "generated_at": gen,
        "nature": "live-mirror — regenerated with the feed publisher; judge freshness by generated_at of each source, not fetch time",
        "overall_ok": all(s.get("ok") for s in vehicles["sources"].values()),
        "vehicles": {"generated_at": vehicles["generated_at"], "age_sec_at_generation": age,
                     "count": vehicles["count"],
                     "by_agency": dict(collections.Counter(v["agency"] for v in vehicles["vehicles"])),
                     "sources": src_status},
        "alerts": {"generated_at": alerts["generated_at"], "count": alerts["count"],
                   "sources": alerts["sources"]},
        "trip_updates": {"generated_at": trip_updates["generated_at"], "count": trip_updates["count"],
                         "sources": trip_updates["sources"]},
        "smart_trip_updates": {"generated_at": smart_tu["generated_at"], "count": smart_tu["count"],
                               "source": smart_tu["source"]},
        "adherence": {"generated_at": adherence["generated_at"],
                      "smart_trips": len(adherence["smart"]["trips"]),
                      "ddot_missed_stops": len(adherence["ddot"]["missed_stops"])}})

    # ---- routes ---------------------------------------------------------
    routes = []
    for ag in ("ddot", "smart"):
        for rid, r in sorted(route_meta[ag]["routes"].items()):
            routes.append({"agency": ag, "route_id": rid,
                           "route_short_name": r.get("short_name"),
                           "route_long_name": r.get("long_name"),
                           "feed_version": route_meta[ag].get("feed_version"),
                           "source": "route-meta.json"})
    q = load_repo("qline-3d.json")
    for r in q["routes"]:
        routes.append({"agency": "qline", "route_id": r["id"], "route_short_name": r["id"],
                       "route_long_name": r["name"], "color": r.get("color"),
                       "group": r.get("group"), "source": "qline-3d.json"})
    pm = load_repo("peoplemover-3d.json")
    routes.append({"agency": "peoplemover", "route_id": None,
                   "route_short_name": None, "route_long_name": "People Mover loop",
                   "note": "Source (peoplemover-3d.json) carries no route id; agency is '" + pm["agency"] + "'.",
                   "live": pm["live"], "source": "peoplemover-3d.json"})
    dark_keys = {(d["agency"], d["route_id"]) for d in vehicles.get("routes_dark", [])}
    for r in routes:
        if r["route_id"]:
            r["dark_at_generation"] = (r["agency"], r["route_id"]) in dark_keys
    routes_obj = write("routes.json", {
        "generated_at": gen,
        "nature": "registry — static GTFS-derived sources; regenerated when route-meta / routes-3d sources change. dark_at_generation mirrors routes_dark in vehicles.json at generation time",
        "sources": {"route_meta": route_meta_src, "qline": "qline-3d.json (repo copy)",
                    "peoplemover": "peoplemover-3d.json (repo copy)",
                    "routes_dark": f"{DATA}/vehicles.json @ {vehicles['generated_at']}"},
        "count": len(routes),
        "by_agency": dict(collections.Counter(r["agency"] for r in routes)),
        "routes_dark": vehicles.get("routes_dark", []),
        "routes": routes,
        "field_presence": presence(routes)})

    # ---- stops ----------------------------------------------------------
    def unproject(x, z, proj):
        m_lat = proj.get("mLat", 111320)
        m_lon = proj.get("mLon", 111320 * math.cos(math.radians(proj["lat0"])))
        return round(proj["lat0"] - z / m_lat, 6), round(proj["lon0"] + x / m_lon, 6)
    stops, namespaces = [], {}
    for ag, fname in (("ddot", "ddot-routes-3d.json"), ("smart", "smart-routes-3d.json"), ("qline", "qline-3d.json")):
        data = load_repo(fname)
        for st in data["stops"]:
            lat, lon = unproject(st["x"], st["z"], data["projection"])
            stops.append({"agency": ag, "stop_id": st["id"], "name": st.get("n"),
                          "lat": lat, "lon": lon, "x": st["x"], "z": st["z"],
                          "routes": st.get("r", []), "source": fname})
        namespaces[ag] = fname
    for st in pm["stations"]:
        lat, lon = unproject(st["x"], st["z"], pm["projection"])
        stops.append({"agency": "peoplemover", "stop_id": st["id"], "name": st["name"],
                      "lat": lat, "lon": lon, "x": st["x"], "z": st["z"],
                      "routes": [], "source": "peoplemover-3d.json"})
    agencies_by_id = collections.defaultdict(set)
    for s in stops:
        agencies_by_id[s["stop_id"]].add(s["agency"])
    cross_collisions = sum(1 for v in agencies_by_id.values() if len(v) > 1)
    stops_obj = write("stops.json", {
        "generated_at": gen,
        "nature": "registry — static GTFS-derived sources; regenerated when the routes-3d sources change",
        "count": len(stops),
        "by_agency": dict(collections.Counter(s["agency"] for s in stops)),
        "coordinate_method": "lat/lon derived from each source's own projection (lat = lat0 - z/mLat, lon = lon0 + x/mLon, mLat 111320, mLon 111320*cos(lat0)) — the same unprojection the estate's live-transit engine uses; source x/z carried alongside",
        "id_namespaces": namespaces,
        "id_warning": "Stop ids are source-system ids, keyed here by (agency, stop_id). Separately, trip-update and adherence files use GTFS stop ids that are a DIFFERENT namespace from the routes-3d ids for DDOT (board defect noted 2026-11-26) — do not join trip-update stop_id values to this registry without a mapping.",
        "cross_agency_raw_id_collisions": cross_collisions,
        "stops": stops,
        "field_presence": presence(stops)})

    # ---- weather (Dee) snapshot -----------------------------------------
    weather_note = []
    try:
        point = fetch_json("https://api.weather.gov/points/42.3314,-83.0458")
        props = point["properties"]
        forecast = fetch_json(props["forecast"])
        obs = fetch_json("https://api.weather.gov/stations/KDTW/observations/latest")
        walerts = fetch_json("https://api.weather.gov/alerts/active?zone=MIZ076")
        cur = forecast["properties"]["periods"][0]
        o = obs["properties"]
        def val(d): return d.get("value") if isinstance(d, dict) else None
        weather = {"generated_at": gen, "nature": "snapshot",
                   "snapshot_note": "Snapshot at generated_at; regenerated hourly by the estate feed-collect workflow. Do not treat as live between snapshots.",
                   "place": "Detroit, MI (point 42.3314,-83.0458)",
                   "sources": {"point": "https://api.weather.gov/points/42.3314,-83.0458",
                               "forecast": props["forecast"], "observation": "KDTW latest observation via api.weather.gov",
                               "alerts": "NWS active alerts, zone MIZ076 (Wayne County)",
                               "radar": "Dee uses the NWS NEXRAD frame drape in the Live Transit engine — a viewing layer, not redistributed here"},
                   "grid": {"office": props.get("gridId"), "gridX": props.get("gridX"), "gridY": props.get("gridY")},
                   "forecast_generated_at": forecast["properties"].get("generatedAt"),
                   "current_period": cur,
                   "periods": forecast["properties"]["periods"],
                   "observation": {"station": o.get("stationId"), "timestamp": o.get("timestamp"),
                                   "temperature_c": val(o.get("temperature")), "dewpoint_c": val(o.get("dewpoint")),
                                   "wind_direction_deg": val(o.get("windDirection")),
                                   "wind_speed_kmh": val(o.get("windSpeed")), "wind_gust_kmh": val(o.get("windGust")),
                                   "barometric_pressure_pa": val(o.get("barometricPressure")),
                                   "relative_humidity_pct": val(o.get("relativeHumidity")),
                                   "text_description": o.get("textDescription")},
                   "active_alerts_count": len(walerts.get("features", [])),
                   "active_alerts": [{"id": f["properties"].get("id"), "event": f["properties"].get("event"),
                                      "headline": f["properties"].get("headline"),
                                      "severity": f["properties"].get("severity"),
                                      "onset": f["properties"].get("onset"), "ends": f["properties"].get("ends")}
                                     for f in walerts.get("features", [])]}
    except Exception as e:
        weather = {"generated_at": gen, "nature": "snapshot",
                   "error": f"NWS fetch failed at build time: {e}",
                   "note": "Weather fields omitted rather than invented (per brief)."}
        weather_note.append(str(e))
    weather_obj = write("weather.json", weather)

    # ---- publications -----------------------------------------------------
    feed_xml = fetch_text(f"{SITE}/feed.xml")
    ns = {"content": "http://purl.org/rss/1.0/modules/content/"}
    root = ET.fromstring(feed_xml)
    items = []
    for it in root.iter("item"):
        def t(tag):
            e = it.find(tag)
            return e.text.strip() if e is not None and e.text else None
        items.append({"title": t("title"), "link": t("link"), "guid": t("guid"),
                      "pub_date": t("pubDate"), "category": t("category"),
                      "description": t("description")})
    sm = fetch_text(f"{SITE}/sitemap.xml")
    sm_root = ET.fromstring(sm)
    sm_ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    urls = [{"loc": u.findtext("s:loc", namespaces=sm_ns),
             "lastmod": u.findtext("s:lastmod", namespaces=sm_ns)} for u in sm_root.iter("{http://www.sitemaps.org/schemas/sitemap/0.9}url")]
    pubs = write("publications.json", {
        "generated_at": gen, "nature": "snapshot — regenerated from feed.xml/sitemap.xml when a new article publishes; this staged copy is the run snapshot",
        "sources": {"feed": f"{SITE}/feed.xml", "sitemap": f"{SITE}/sitemap.xml"},
        "feed_channel_last_build_date": root.findtext("./channel/lastBuildDate"),
        "count": len(items), "publications": items,
        "sitemap_count": len(urls), "sitemap_urls": urls,
        "field_presence": presence(items)})

    # ---- discovery index (last, so it can carry counts) -------------------
    def ep(name, path, source, refresh, fmt="JSON", auth="none"):
        return {"name": name, "url": f"{SITE}/{path}", "data_origin_url": (f"{DATA}/{path.split('/')[-1]}" if path.startswith("live-data/") else None),
                "format": fmt, "auth": auth, "refresh": refresh, "source_of_record": source}
    endpoints = [
        ep("Discovery index", "live-data/index.json", "this generator", "regenerated with the endpoint set"),
        ep("Status / health", "live-data/status.json", "vehicles/alerts/trip-updates sources", "~5 min with feed publisher"),
        ep("Vehicles (all agencies)", "live-data/vehicles.json", "estate feed publisher", "~5 min, 30-min heartbeat"),
        ep("Vehicles — DDOT", "live-data/vehicles-ddot.json", "vehicles.json filtered", "~5 min with feed publisher"),
        ep("Vehicles — SMART", "live-data/vehicles-smart.json", "vehicles.json filtered", "~5 min with feed publisher"),
        ep("Vehicles — QLINE", "live-data/vehicles-qline.json", "vehicles.json filtered", "~5 min with feed publisher"),
        ep("Alerts", "live-data/alerts.json", "estate feed publisher", "~5 min with feed publisher"),
        ep("Routes (unified registry)", "live-data/routes.json", "route-meta.json + qline-3d.json + peoplemover-3d.json", "on source change"),
        ep("Stops (unified registry)", "live-data/stops.json", "ddot/smart/qline routes-3d + peoplemover-3d stations", "on source change"),
        ep("Trip updates (unified)", "live-data/trip-updates.json", "estate feed publisher", "~5 min with feed publisher"),
        ep("Trip updates — SMART", "live-data/smart-trip-updates.json", "estate feed publisher", "~5 min with feed publisher"),
        ep("Adherence", "live-data/adherence.json", "estate feed publisher", "~5 min with feed publisher"),
        ep("Weather — Dee snapshot", "live-data/weather.json", "NWS api.weather.gov (DTX)", "snapshot — hourly via the feed-collect workflow"),
        ep("Publications index", "live-data/publications.json", "feed.xml + sitemap.xml", "snapshot — on publish"),
        {"name": "RSS feed", "url": f"{SITE}/feed.xml", "data_origin_url": None, "format": "RSS 2.0 XML",
         "auth": "none", "refresh": "on publish", "source_of_record": "estate publisher"},
        {"name": "Logged history dataset", "url": "https://github.com/smit4786/forge-line-transit-data",
         "data_origin_url": None, "format": "JSONL (forge-line.telemetry/v1)", "auth": "none",
         "refresh": "appended every 5 min", "source_of_record": "forge-line-transit-data repository"},
    ]
    write("index.json", {"generated_at": gen,
                         "base_url": SITE, "data_origin": "https://automatedtechnologies.github.io/detroit-live-data",
                         "note": "Static JSON on GitHub Pages. No key required. Files under live-data/ are served from both origins; use the copy with the later generated_at.",
                         "count": len(endpoints), "endpoints": endpoints})

    # reconcile
    validation["reconciliation"] = {
        "vehicles_total": vehicles["count"],
        "vehicles_by_agency_sum": sum(v["count"] for v in by_agency.values()),
        "routes_total": routes_obj["count"], "routes_by_agency": routes_obj["by_agency"],
        "stops_total": stops_obj["count"], "stops_by_agency": stops_obj["by_agency"],
        "publications": pubs["count"], "sitemap_urls": pubs["sitemap_count"],
        "weather_error": weather_note or None,
        "trip_updates_count": trip_updates["count"], "smart_trip_updates_count": smart_tu["count"],
        "adherence_smart_trips": len(adherence["smart"]["trips"])}
    with open(os.path.join(args.out, "_validation.json"), "w") as f:
        json.dump(validation, f, indent=1)
    print(json.dumps(validation, indent=1))

if __name__ == "__main__":
    main()
