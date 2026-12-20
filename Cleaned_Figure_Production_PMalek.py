"""
Cleaned_Figure_Production_PMalek.py
===================================

Cleaned-up production of the multi-panel synoptic figures from
"Characterizing Rainfall Variability Within a Series of Storms Over Northern
California in February 2017" (P. Malek, Portland State University, 2025).

This script consolidates the panel-figure logic from Mesonet_API_script.py,
Nexrad_S3_Demo.py and combine_figures.py into one place. Those original
scripts are NOT modified or imported.

Figure layout (one figure per event)
------------------------------------
Columns : the 4 wettest hours at Oroville Municipal Airport (KOVE) during the
          event, in chronological order (UTC).
Rows    : (configurable with ROWS below; the thesis uses all five)
    radar   - KBBX lowest-sweep reflectivity, first volume scan in the hour
              (falls back to KDAX if KBBX has no scan)            panels a-d
    ivt     - MERRA-2 IVT contours over filled 250 hPa wind speed  panels e-h
    t850    - MERRA-2 850 hPa temperature + 10 m wind vectors      panels i-l
    slp     - MERRA-2 sea-level pressure                           panels m-p
    tadv850 - MERRA-2 850 hPa temperature advection                panels q-t
Panel letters run across rows (a, b, c, d on row 1, and so on). Colorbars
are drawn beside the last column only.

Process
-------
1. Choose the 4 panel hours for each event. By default the hours used in the
   thesis figures are hardcoded in PANEL_HOURS. If COMPUTE_WETTEST_HOURS is
   True, hourly KOVE precipitation (precip_accum_one_hour) is pulled from
   the Synoptic (MesoWest) API and the 4 wettest hours of each event window
   are chosen. The API token is read from the SYNOPTIC_TOKEN environment
   variable.
2. For each panel hour:
   a. Radar: list the NEXRAD Level II bucket on AWS S3 (unidata-nexrad-level2, anonymous
      access) for that hour. Read the first scan with MetPy Level2File and
      convert azimuth/range to lat/lon with pyproj Geod.
   b. MERRA-2: open the local daily files for that date and select the
      hourly time step (index = UTC hour; MERRA-2 tavg1 values are
      averages centred on HH:30).
         tavg1_2d_int_Nx : UFLXQV, VFLXQV        -> IVT
         tavg1_2d_slv_Nx : U250, V250            -> 250 hPa wind speed
                           T850, U10M, V10M      -> 850 hPa T + 10 m wind
                           SLP                   -> SLP (hPa)
                           T850, U850, V850      -> 850 hPa T advection
      Temperature advection = -V . grad(T850), computed with
      metpy.calc.advection and converted to degrees per hour.
3. Build the grid of map panels with Cartopy and save the figure as
   OUTPUT_DIR/Event<N>_panel_figure.png.

Data requirements
-----------------
* MERRA-2 daily files in MERRA_DIR, named as they come from GES DISC, e.g.
      MERRA2_400.tavg1_2d_int_Nx.20170207.SUB.nc
      MERRA2_400.tavg1_2d_slv_Nx.20170207.nc4   (or .SUB.nc)
  If the slv_Nx file for a date is missing, the rows that need it are left
  blank with a "missing" note, and the IVT row is drawn without the
  250 hPa wind background.
* Internet access for the NEXRAD S3 bucket (and the Synoptic API only if
  COMPUTE_WETTEST_HOURS is True).

Usage
-----
    python Cleaned_Figure_Production_PMalek.py            # all 8 events
    python Cleaned_Figure_Production_PMalek.py 2 5        # only events 2 and 5
"""

# ---------------------------------------------------------------------------
# Package check / install
# ---------------------------------------------------------------------------
import importlib
import subprocess
import sys

REQUIRED = {  # import name -> pip name
    "numpy": "numpy",
    "pandas": "pandas",
    "matplotlib": "matplotlib",
    "xarray": "xarray",
    "h5netcdf": "h5netcdf",
    "boto3": "boto3",
    "metpy": "metpy",
    "cartopy": "cartopy",
    "pyproj": "pyproj",
    "requests": "requests",
}
for _mod, _pip in REQUIRED.items():
    try:
        importlib.import_module(_mod)
    except ImportError:
        print(f"Installing {_pip} ...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", _pip])

import glob
import io
import os
import string

import boto3
import cartopy.crs as ccrs
import cartopy.feature as cfeature
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import metpy.calc as mpcalc
import numpy as np
import pandas as pd
import requests
import xarray as xr
from botocore import UNSIGNED
from botocore.client import Config
from matplotlib.cm import ScalarMappable
from matplotlib.colors import BoundaryNorm
from matplotlib.gridspec import GridSpec
from metpy.io import Level2File
from metpy.plots import ctables
from metpy.units import units
from pyproj import Geod

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
MERRA_DIR = r"C:\Users\Parker\Documents\Oroville\MERRAII_Data"
OUTPUT_DIR = os.path.join(SCRIPT_DIR, "panel_figures")

MERRA_INT_GLOB = "MERRA2_*.tavg1_2d_int_Nx.{date}*.nc*"
MERRA_SLV_GLOB = "MERRA2_*.tavg1_2d_slv_Nx.{date}*.nc*"

RADAR_SITES = ["KBBX", "KDAX"]          # primary, fallback
# NOAA's original bucket (noaa-nexrad-level2) now denies anonymous access;
# the same Level II archive is served from Unidata's bucket.
NEXRAD_BUCKET = "unidata-nexrad-level2"

KOVE_LAT, KOVE_LON = 39.4878, -121.6222  # Oroville Municipal Airport
KBBX_LAT, KBBX_LON = 39.4961, -121.6317  # map centre (overwritten by radar file)

# Map extents as (radar centre +/- degrees), matching the thesis figures
RADAR_HALF_WIDTH = 4.0
REGIONAL_HALF_WIDTH = 12.0
# lon_min, lon_max, lat_min, lat_max. Square (61.5 deg x 61.5 deg) so the IVT
# panel is the same size as the other square panels without distorting the
# map. Same centre as the thesis domain (-170.25..-105.75, 15.5..65.5),
# covering all of its latitudes and all but 1.5 deg of longitude on each side.
IVT_EXTENT = [-168.75, -107.25, 13.0, 74.5]

# Rows to draw, top to bottom. Remove one (e.g. "tadv850") for a 4 x 4 figure.
ROWS = ["radar", "ivt", "t850", "slp", "tadv850"]

# Events (UTC), as in the thesis event table / Mesonet_API_script.py
EVENTS = {
    1: ("2017-02-02 11:00", "2017-02-04 14:00"),
    2: ("2017-02-06 00:00", "2017-02-06 08:00"),
    3: ("2017-02-06 22:00", "2017-02-07 15:00"),
    4: ("2017-02-08 07:00", "2017-02-08 22:00"),
    5: ("2017-02-09 08:00", "2017-02-10 00:00"),
    6: ("2017-02-16 06:00", "2017-02-16 13:00"),
    7: ("2017-02-17 05:00", "2017-02-18 18:00"),
    8: ("2017-02-19 06:00", "2017-02-21 04:00"),
}

# Panel hours (UTC) used in the thesis figures (4 wettest KOVE hours/event)
PANEL_HOURS = {
    1: ["2017-02-02 12:00", "2017-02-02 14:00", "2017-02-03 07:00", "2017-02-03 12:00"],
    2: ["2017-02-06 02:00", "2017-02-06 03:00", "2017-02-06 06:00", "2017-02-06 07:00"],
    3: ["2017-02-07 03:00", "2017-02-07 07:00", "2017-02-07 08:00", "2017-02-07 10:00"],
    4: ["2017-02-08 14:00", "2017-02-08 16:00", "2017-02-08 17:00", "2017-02-08 20:00"],
    5: ["2017-02-09 15:00", "2017-02-09 18:00", "2017-02-09 19:00", "2017-02-09 22:00"],
    6: ["2017-02-16 06:00", "2017-02-16 11:00", "2017-02-16 12:00", "2017-02-16 13:00"],
    7: ["2017-02-17 15:00", "2017-02-17 17:00", "2017-02-17 18:00", "2017-02-17 21:00"],
    8: ["2017-02-19 23:00", "2017-02-20 11:00", "2017-02-20 21:00", "2017-02-20 23:00"],
}

# Recompute panel hours from KOVE observations instead of PANEL_HOURS
COMPUTE_WETTEST_HOURS = False
SYNOPTIC_URL = "https://api.synopticdata.com/v2/stations/timeseries"
N_PANELS = 4

# Plot styling (levels / colormaps from Nexrad_S3_Demo.py)
STYLE = {
    "ivt":     dict(levels=np.arange(250, 1701, 100), cmap="gnuplot2_r",
                    label="IVT (kg m$^{-1}$ s$^{-1}$)", title="IVT"),
    "wind250": dict(levels=np.arange(0, 111, 10), cmap="gray_r",
                    label="250 hPa Winds (m/s)"),
    "t850":    dict(levels=np.arange(-30, 37.5, 2.5), cmap="turbo",
                    label="Degrees C", title="850 hPa Temperature"),
    "slp":     dict(levels=np.arange(975, 1051, 4), cmap="rainbow",
                    label="hPa", title="SLP"),
    "tadv850": dict(levels=np.arange(-10, 10.1, 1.5), cmap="coolwarm",
                    label="Degrees/hr", title="850 hPa\nTemperature Advection"),
}
PANEL_SIZE = 6          # inches per map panel
# Space under the IVT row for its horizontal colorbar (x panel height).
IVT_GAP_RATIO = 0.20
LETTER_SIZE = 30
TITLE_SIZE = 22
DPI = 200


# ---------------------------------------------------------------------------
# Panel-hour selection
# ---------------------------------------------------------------------------
def kove_hourly_precip(start, end):
    """Hourly KOVE precip (mm) from the Synoptic API, indexed by UTC hour."""
    token = os.environ.get("SYNOPTIC_TOKEN")
    if not token:
        raise RuntimeError("Set the SYNOPTIC_TOKEN environment variable to "
                           "use COMPUTE_WETTEST_HOURS.")
    params = {
        "token": token, "stid": "KOVE", "vars": "precip_accum_one_hour",
        "start": start.strftime("%Y%m%d%H%M"), "end": end.strftime("%Y%m%d%H%M"),
        "obtimezone": "UTC", "units": "metric",
    }
    r = requests.get(SYNOPTIC_URL, params=params, timeout=60)
    r.raise_for_status()
    obs = r.json()["STATION"][0]["OBSERVATIONS"]
    key = next(k for k in obs if k.startswith("precip_accum_one_hour"))
    s = pd.Series(obs[key], index=pd.to_datetime(obs["date_time"]), dtype=float)
    s.index = s.index.tz_localize(None)
    # Hourly precip is reported at :53 (METAR); assign it to the hour it ends in
    return s.groupby(s.index.floor("h")).max()


def panel_hours_for(event):
    if not COMPUTE_WETTEST_HOURS:
        return [pd.Timestamp(t) for t in PANEL_HOURS[event]]
    start, end = (pd.Timestamp(t) for t in EVENTS[event])
    precip = kove_hourly_precip(start, end)
    top = precip.loc[start:end].nlargest(N_PANELS).index
    return sorted(top)


# ---------------------------------------------------------------------------
# NEXRAD
# ---------------------------------------------------------------------------
_s3 = None


def s3_bucket():
    global _s3
    if _s3 is None:
        s3 = boto3.resource("s3", config=Config(signature_version=UNSIGNED,
                                                user_agent_extra="Resource"))
        _s3 = s3.Bucket(NEXRAD_BUCKET)
    return _s3


def first_scan_in_hour(when):
    """Return (site, s3 object) for the first volume scan in the UTC hour."""
    for site in RADAR_SITES:
        prefix = when.strftime(f"%Y/%m/%d/{site}/{site}%Y%m%d_%H")
        keys = sorted(o.key for o in s3_bucket().objects.filter(Prefix=prefix)
                      if not o.key.endswith("_MDM"))
        if keys:
            return site, s3_bucket().Object(keys[0])
    return None, None


def load_reflectivity(when):
    """Lowest-sweep reflectivity on a lat/lon grid, or None if unavailable."""
    site, obj = first_scan_in_hour(when)
    if obj is None:
        return None
    return read_scan(site, obj)


def read_scan(site, obj):
    """Read one Level II S3 object into a lat/lon reflectivity dict."""
    f = Level2File(io.BytesIO(obj.get()["Body"].read()))
    sweep = f.sweeps[0]
    az = np.array([ray[0].az_angle for ray in sweep])
    hdr = sweep[0][4][b"REF"][0]
    rng = np.arange(hdr.num_gates) * hdr.gate_width + hdr.first_gate   # km
    ref = np.ma.masked_invalid(np.array([ray[4][b"REF"][1] for ray in sweep]))
    rlat, rlon = sweep[0][1].lat, sweep[0][1].lon

    az2d, rng2d = np.meshgrid(az, rng * 1000.0, indexing="ij")
    lon, lat, _ = Geod(ellps="clrk66").fwd(np.full(az2d.shape, rlon),
                                           np.full(az2d.shape, rlat), az2d, rng2d)
    scan_time = pd.Timestamp(obj.key.split("/")[-1][4:19].replace("_", " "))
    return dict(site=site, time=scan_time, lat=lat, lon=lon, ref=ref,
                rlat=rlat, rlon=rlon)


# ---------------------------------------------------------------------------
# MERRA-2
# ---------------------------------------------------------------------------
_merra_cache = {}


def open_merra(pattern, when):
    """Open the daily MERRA-2 file matching pattern for this date (cached)."""
    key = (pattern, when.date())
    if key not in _merra_cache:
        files = glob.glob(os.path.join(MERRA_DIR, pattern.format(date=when.strftime("%Y%m%d"))))
        _merra_cache[key] = (xr.open_dataset(files[0], engine="h5netcdf")
                             if files else None)
    return _merra_cache[key]


def merra_fields(when):
    """All MERRA-2 2-D fields needed for one panel hour."""
    sub = dict(lat=slice(10, 75), lon=slice(-180, -100))
    out = {}

    ds = open_merra(MERRA_INT_GLOB, when)
    if ds is not None:
        d = ds.isel(time=when.hour).sel(**sub)
        out["lon"], out["lat"] = d["lon"].values, d["lat"].values
        out["ivt"] = np.hypot(d["UFLXQV"].values, d["VFLXQV"].values)

    ds = open_merra(MERRA_SLV_GLOB, when)
    if ds is not None:
        d = ds.isel(time=when.hour).sel(**sub)
        lon, lat = d["lon"].values, d["lat"].values
        out["slv_lon"], out["slv_lat"] = lon, lat
        out["wind250"] = np.hypot(d["U250"].values, d["V250"].values)
        out["t850"] = d["T850"].values - 273.15
        out["u10"], out["v10"] = d["U10M"].values, d["V10M"].values
        out["slp"] = d["SLP"].values / 100.0
        dx, dy = mpcalc.lat_lon_grid_deltas(lon, lat)
        adv = mpcalc.advection(d["T850"].values * units.K,
                               u=d["U850"].values * units("m/s"),
                               v=d["V850"].values * units("m/s"),
                               dx=dx, dy=dy)
        out["tadv850"] = adv.to("K/hour").magnitude
    return out


# ---------------------------------------------------------------------------
# Plotting
# ---------------------------------------------------------------------------
PROJ = ccrs.PlateCarree()


def base_map(ax, extent):
    ax.set_extent(extent, crs=PROJ)
    ax.add_feature(cfeature.LAND, facecolor="0.9")
    ax.add_feature(cfeature.OCEAN, facecolor="white")
    ax.coastlines(resolution="50m", linewidth=1)
    ax.add_feature(cfeature.BORDERS, linestyle=":", zorder=3)
    ax.add_feature(cfeature.STATES, linestyle=":", zorder=3)
    ax.gridlines(crs=PROJ, color="gray", linewidth=0.3, linestyle="--")
    ax.plot(KOVE_LON, KOVE_LAT, "o", color="red", markersize=10,
            transform=PROJ, zorder=5)


def label_box(ax, text):
    ax.text(0.5, 0.97, text, transform=ax.transAxes, ha="center", va="top",
            fontsize=TITLE_SIZE, zorder=6,
            bbox=dict(facecolor="white", edgecolor="black"))


def missing(ax, text):
    ax.text(0.5, 0.5, text, transform=ax.transAxes, ha="center", va="center",
            fontsize=TITLE_SIZE, color="0.3",
            bbox=dict(facecolor="white", edgecolor="0.5"))


def regional_extent(centre):
    lat, lon = centre
    return [lon - REGIONAL_HALF_WIDTH, lon + REGIONAL_HALF_WIDTH,
            lat - REGIONAL_HALF_WIDTH, lat + REGIONAL_HALF_WIDTH]


# Fixed colour scales. Every field is coloured with, and every colorbar is
# built from, these norms - never from the data - so colours and colorbars
# are identical in every panel and every GIF frame. (Matplotlib's line
# contours otherwise drop levels outside the data range, which changed the
# IVT colours and colorbar from hour to hour.)
EXTEND = {"ivt": "max", "wind250": "max", "t850": "both", "slp": "both", "tadv850": "both"}


def scale(key):
    """(norm, cmap) for a STYLE key or 'radar'."""
    if key == "radar":
        norm, cmap = ctables.registry.get_with_steps("NWSReflectivity", 5, 5)
        return norm, cmap
    cmap = plt.get_cmap(STYLE[key]["cmap"])
    return BoundaryNorm(STYLE[key]["levels"], cmap.N, extend=EXTEND[key]), cmap


def fixed_mappable(key):
    norm, cmap = scale(key)
    return ScalarMappable(norm=norm, cmap=cmap)


def draw_radar(ax, radar, centre, when):
    lat, lon = centre
    base_map(ax, [lon - RADAR_HALF_WIDTH, lon + RADAR_HALF_WIDTH,
                  lat - RADAR_HALF_WIDTH, lat + RADAR_HALF_WIDTH])
    if radar is None:
        ax.set_title(when.strftime("%Y-%m-%d %H:%M"), fontsize=TITLE_SIZE, fontweight="bold")
        missing(ax, "No radar scan")
        return False
    norm, cmap = scale("radar")
    ax.pcolormesh(radar["lon"], radar["lat"], radar["ref"], cmap=cmap,
                  norm=norm, transform=PROJ, shading="auto", zorder=4)
    title = radar["time"].strftime("%Y-%m-%d %H:%M")
    if radar["site"] != RADAR_SITES[0]:
        title += f" ({radar['site']})"
    ax.set_title(title, fontsize=TITLE_SIZE, fontweight="bold")
    return True


def draw_ivt(ax, fld):
    """Returns (has_wind250, has_ivt)."""
    base_map(ax, IVT_EXTENT)
    label_box(ax, STYLE["ivt"]["title"])
    if "wind250" in fld:
        norm, cmap = scale("wind250")
        ax.contourf(fld["slv_lon"], fld["slv_lat"], fld["wind250"],
                    levels=STYLE["wind250"]["levels"], norm=norm, cmap=cmap,
                    extend=EXTEND["wind250"], transform=PROJ)
    if "ivt" in fld:
        norm, cmap = scale("ivt")
        ax.contour(fld["lon"], fld["lat"], fld["ivt"], levels=STYLE["ivt"]["levels"],
                   norm=norm, cmap=cmap, linewidths=2, transform=PROJ, zorder=4)
    else:
        missing(ax, "IVT file missing")
    return "wind250" in fld, "ivt" in fld


def draw_filled(ax, fld, key, extent, vectors=False):
    """Returns True if the field was drawn."""
    s = STYLE[key]
    base_map(ax, extent)
    label_box(ax, s["title"])
    if key not in fld:
        missing(ax, "slv_Nx file missing")
        return False
    norm, cmap = scale(key)
    ax.contourf(fld["slv_lon"], fld["slv_lat"], fld[key], levels=s["levels"],
                norm=norm, cmap=cmap, extend=EXTEND[key], transform=PROJ, alpha=0.9)
    if vectors:
        ax.quiver(fld["slv_lon"], fld["slv_lat"], fld["u10"], fld["v10"],
                  transform=PROJ, regrid_shape=20, zorder=4)
    return True


def add_colorbar(fig, ax, key, label, horizontal=False):
    """Colorbar for STYLE key (or 'radar') from its fixed scale, not the data."""
    # Inset axes are positioned in the map's own axes coordinates, so the bar
    # follows the drawn (aspect-locked) map rather than its GridSpec slot.
    if horizontal:
        cax = ax.inset_axes([0.0, -0.09, 1.0, 0.045])
    else:
        cax = ax.inset_axes([1.03, 0.0, 0.05, 1.0])
    cb = fig.colorbar(fixed_mappable(key), cax=cax,
                      orientation="horizontal" if horizontal else "vertical")
    if key == "ivt":
        # IVT is drawn as contour lines: show lines on a white bar
        norm, cmap = scale(key)
        levels = STYLE[key]["levels"]
        cb.solids.set_alpha(0)
        cax.set_facecolor("white")
        cb.add_lines(levels, [cmap(norm(v)) for v in levels], [3] * len(levels))
    cb.set_label(label, fontsize=TITLE_SIZE * 0.8)
    cb.ax.tick_params(labelsize=TITLE_SIZE * 0.6)


def make_event_figure(event, hours):
    ncol = len(hours)
    # Grid rows: map rows, plus a thin spacer under the IVT row that holds
    # its horizontal colorbar (unless IVT is the bottom row).
    grid_rows = []
    for row in ROWS:
        grid_rows.append(row)
        if row == "ivt" and row != ROWS[-1] and IVT_GAP_RATIO > 0:
            grid_rows.append("_gap")
    ratios = [IVT_GAP_RATIO if g == "_gap" else 1.0 for g in grid_rows]
    fig = plt.figure(figsize=(PANEL_SIZE * ncol + 2, PANEL_SIZE * sum(ratios)))
    gs = GridSpec(len(grid_rows), ncol, figure=fig, height_ratios=ratios,
                  left=0.02, right=0.90, top=0.97, bottom=0.04,
                  wspace=0.05, hspace=0.12)
    grid_index = {row: i for i, row in enumerate(grid_rows) if row != "_gap"}
    letters = iter(string.ascii_lowercase)
    fields = [merra_fields(h) for h in hours]
    radars = [load_reflectivity(h) if "radar" in ROWS else None for h in hours]
    centre_r = next((r for r in radars if r is not None), None)
    centre = (centre_r["rlat"], centre_r["rlon"]) if centre_r else (KBBX_LAT, KBBX_LON)

    for row in ROWS:
        for c, when in enumerate(hours):
            ax = fig.add_subplot(gs[grid_index[row], c], projection=PROJ)
            fld = fields[c]
            last = c == ncol - 1
            # Colorbars come from fixed scales, so they are drawn whether or
            # not the panel has data.
            if row == "radar":
                draw_radar(ax, radars[c], centre, when)
                if last:
                    add_colorbar(fig, ax, "radar", "Reflectivity (dBZ)")
            elif row == "ivt":
                draw_ivt(ax, fld)
                if last:
                    add_colorbar(fig, ax, "wind250", STYLE["wind250"]["label"])
                    add_colorbar(fig, ax, "ivt", STYLE["ivt"]["label"], horizontal=True)
            else:
                draw_filled(ax, fld, row, regional_extent(centre),
                            vectors=(row == "t850"))
                if last:
                    add_colorbar(fig, ax, row, STYLE[row]["label"])
            ax.text(0.03, 0.04, f"({next(letters)})", transform=ax.transAxes,
                    fontsize=LETTER_SIZE, fontweight="bold", zorder=7,
                    bbox=dict(facecolor="white", edgecolor="none", alpha=0.7))

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    out = os.path.join(OUTPUT_DIR, f"Event{event}_panel_figure.png")
    fig.savefig(out, dpi=DPI, bbox_inches="tight")
    plt.close(fig)
    return out


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main(selected=None):
    if any(r not in {"radar", "ivt", "t850", "slp", "tadv850"} for r in ROWS):
        raise ValueError(f"Unknown entry in ROWS: {ROWS}")
    if not glob.glob(os.path.join(MERRA_DIR, MERRA_SLV_GLOB.format(date="201702"))):
        print("WARNING: no tavg1_2d_slv_Nx files found in", MERRA_DIR,
              "- the 250 hPa wind, 850 hPa T, SLP and T-advection panels will "
              "be blank. Download M2T1NXSLV (U250, V250, SLP, T850, U850, V850, "
              "U10M, V10M) for Feb 2017 from GES DISC.")
    for event in selected or EVENTS:
        hours = panel_hours_for(event)
        print(f"Event {event}: " + ", ".join(h.strftime("%m-%d %HZ") for h in hours))
        print("  saved", make_event_figure(event, hours))


if __name__ == "__main__":
    main([int(a) for a in sys.argv[1:]] or None)
