"""
Cleaned_Event_Tracker_Pmalek.py
===============================

Builds an animated GIF for each February 2017 precipitation pulse (the 8
events in the thesis event table). Each GIF steps through the event in
time, modelled on combined_kove_pulse1.gif.

Frame layout
------------
Top row (maps):
    (a) KBBX lowest-sweep reflectivity (KDAX fallback)  - changes every scan step
    (b) MERRA-2 IVT contours over 250 hPa wind speed     - changes hourly
    (c) MERRA-2 850 hPa temperature + 10 m wind vectors   - changes hourly
    (d) MERRA-2 sea-level pressure                       - changes hourly
    (e) MERRA-2 850 hPa temperature advection            - changes hourly
Bottom row (tracking time series, Oroville Municipal Airport, KOVE):
    hourly precipitation bars labelled with the wind direction (N, NE, ...),
    surface temperature (red line) and dew point (blue line) on a second
    axis, and a RED VERTICAL BAR at the time of the radar scan shown in (a).

Because the radar updates every RADAR_STEP_MINUTES (default 15) while MERRA-2
is hourly, consecutive frames within an hour share the same MERRA-2 panels and
differ only in the radar panel and the position of the red bar.

Process
-------
1. KOVE time series: download the event's METAR reports for Oroville
   Municipal Airport from the Iowa Environmental Mesonet ASOS archive
       https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py  (station OVE)
   (free, no token, full history). Fields: p01m (1-hour precipitation, mm),
   tmpc, dwpc (temperature, dew point, C), drct (wind direction, deg). The
   routine HH:53 report of each hour is used and its 1-hour total assigned to
   hour HH (the same convention as the panel figures). Trace amounts, and a
   routine report with no precipitation group, are set to 0 mm. Results are
   cached as OUTPUT_DIR/Event<N>/KOVE_IEM_event<N>.csv.
   (The Synoptic API was used originally, but the available token's plan
   does not include 2017 history.)
2. Radar scans: list the Level II files for each hour on AWS S3 (anonymous),
   and keep the first scan in each RADAR_STEP_MINUTES interval.
3. For each scan: draw one frame (PNG) with the radar scan, the MERRA-2
   fields for the scan's UTC hour, and the time series with the red bar at
   the scan time. Existing frame PNGs are reused, so an interrupted run
   resumes where it stopped.
4. Join the frames into OUTPUT_DIR/Event<N>/combined_kove_pulse<N>.gif.

Map, MERRA-2 and radar helpers come from Cleaned_Figure_Production_PMalek.py
(same folder), so both scripts share data paths, colour scales and styling.

Usage
-----
    python Cleaned_Event_Tracker_Pmalek.py          # all 8 events
    python Cleaned_Event_Tracker_Pmalek.py 1 3      # only events 1 and 3
"""

import glob
import io
import os
import sys
import time

import Cleaned_Figure_Production_PMalek as cfp  # installs/checks packages

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import requests
from matplotlib.dates import DateFormatter, HourLocator
from matplotlib.gridspec import GridSpec
from PIL import Image

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
OUTPUT_DIR = os.path.join(cfp.SCRIPT_DIR, "event_tracker_gifs")
EVENTS = cfp.EVENTS                      # UTC, thesis event table

STATION = "KOVE"
IEM_STATION = "OVE"      # IEM uses the 3-letter FAA identifier
IEM_URL = "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py"
# IEM field -> column name used in this script
IEM_FIELDS = {"p01m": "precip_accum_one_hour", "tmpc": "air_temp",
              "dwpc": "dew_point_temperature", "drct": "wind_direction"}
VARS = list(IEM_FIELDS.values())
ROUTINE_MINUTE = 53      # KOVE routine (hourly) METARs are issued at HH:53

RADAR_STEP_MINUTES = 15  # one frame per radar scan in each 15-minute interval

FIG_SIZE = (34, 13)      # inches; fixed so every frame has the same size
FRAME_DPI = 100
GIF_WIDTH = 2000         # pixels; frames are downscaled for the GIF
FRAME_MS = 250           # display time per frame
FONT = 22


# ---------------------------------------------------------------------------
# KOVE time series (Iowa Environmental Mesonet ASOS archive)
# ---------------------------------------------------------------------------
def fetch_iem(start, end):
    """All KOVE METARs (routine + special) between two UTC times."""
    stop = end + pd.Timedelta(days=1)
    params = [("station", IEM_STATION)] + [("data", f) for f in IEM_FIELDS] + [
        ("year1", start.year), ("month1", start.month), ("day1", start.day),
        ("year2", stop.year), ("month2", stop.month), ("day2", stop.day),
        ("tz", "Etc/UTC"), ("format", "onlycomma"), ("latlon", "no"),
        ("missing", "M"), ("trace", "T"), ("report_type", "3"), ("report_type", "4"),
    ]
    for attempt in range(1, 7):
        r = requests.get(IEM_URL, params=params, timeout=120)
        if r.status_code not in (429, 503):
            break
        wait = 10 * attempt   # IEM rate-limits back-to-back requests
        print(f"  IEM busy (HTTP {r.status_code}); retrying in {wait} s")
        time.sleep(wait)
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text), na_values=["M"])
    if df.empty:
        sys.exit(f"IEM returned no {STATION} reports for {start:%Y-%m-%d} to {end:%Y-%m-%d}.")
    df["valid"] = pd.to_datetime(df["valid"])
    df["p01m"] = df["p01m"].replace("T", 0.0)   # trace -> 0 mm
    return df.set_index("valid")[list(IEM_FIELDS)].astype(float).rename(columns=IEM_FIELDS)


def kove_series(event):
    """Hourly KOVE observations for the event (cached CSV).

    Uses the routine HH:53 report for each hour; its 1-hour precipitation
    total is assigned to hour HH (same convention as the panel figures).
    """
    start, end = (pd.Timestamp(t) for t in EVENTS[event])
    cache = os.path.join(OUTPUT_DIR, f"Event{event}", f"KOVE_IEM_event{event}.csv")
    if os.path.exists(cache):
        return pd.read_csv(cache, index_col=0, parse_dates=True)

    obs = fetch_iem(start, end)
    routine = obs[obs.index.minute == ROUTINE_MINUTE]
    routine = routine[~routine.index.duplicated(keep="last")]
    routine.index = routine.index.floor("h")
    hours = pd.date_range(start, end, freq="h")
    df = routine.reindex(hours)
    # A routine report with no precipitation group means none was measured
    reported = df[["air_temp", "dew_point_temperature", "wind_direction"]].notna().any(axis=1)
    df.loc[reported & df["precip_accum_one_hour"].isna(), "precip_accum_one_hour"] = 0.0
    print(f"  {STATION}: {int(reported.sum())}/{len(hours)} hours with reports, "
          f"{df['precip_accum_one_hour'].sum():.1f} mm total")
    os.makedirs(os.path.dirname(cache), exist_ok=True)
    df.to_csv(cache)
    return df


# ---------------------------------------------------------------------------
# Radar scan list
# ---------------------------------------------------------------------------
def event_scans(event):
    """[(scan_time, site, s3 key)] - first scan in each RADAR_STEP interval."""
    start, end = (pd.Timestamp(t) for t in EVENTS[event])
    scans = []
    for hour in pd.date_range(start, end, freq="h"):
        for site in cfp.RADAR_SITES:
            prefix = hour.strftime(f"%Y/%m/%d/{site}/{site}%Y%m%d_%H")
            keys = sorted(o.key for o in cfp.s3_bucket().objects.filter(Prefix=prefix)
                          if not o.key.endswith("_MDM"))
            if keys:
                for k in keys:
                    t = pd.Timestamp(k.split("/")[-1][4:19].replace("_", " "))
                    scans.append((t, site, k))
                break
    picked, seen = [], set()
    for t, site, k in scans:
        slot = t.floor(f"{RADAR_STEP_MINUTES}min")
        if slot not in seen:
            seen.add(slot)
            picked.append((t, site, k))
    return picked


# ---------------------------------------------------------------------------
# Time-series panel
# ---------------------------------------------------------------------------
def wind_text(deg):
    if not np.isfinite(deg):
        return ""
    names = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
    return names[int(((deg + 22.5) % 360) // 45)]


def draw_timeseries(ax, df, start, end, now):
    precip = df["precip_accum_one_hour"]
    bars = ax.bar(df.index, precip.fillna(0), width=pd.Timedelta(minutes=50),
                  align="edge", color="tab:blue", label="Hourly precipitation")
    for bar, deg, p in zip(bars, df["wind_direction"], precip):
        if np.isfinite(p):
            ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height(), wind_text(deg),
                    ha="center", va="bottom", fontsize=FONT * 0.8, fontweight="bold")
    ymax = np.nanmax(precip.values) if precip.notna().any() else 0
    ax.set_ylim(0, max(ymax * 1.35, 4.5))   # headroom for wind labels + legend
    ax.set_xlim(start, end + pd.Timedelta(hours=1))
    ax.set_ylabel("Precipitation (mm)", fontsize=FONT)
    ax.set_xlabel("Hour (UTC)", fontsize=FONT)
    ax.xaxis.set_major_locator(HourLocator(byhour=range(0, 24, 3)))
    ax.xaxis.set_major_formatter(DateFormatter("%m-%d\n%H:%M"))
    ax.tick_params(labelsize=FONT * 0.8)
    ax.grid(alpha=0.5)

    tx = ax.twinx()
    obs_t = df.index + pd.Timedelta(minutes=53)
    tx.plot(obs_t, df["air_temp"], color="red", linewidth=4, label="Surface Temperature")
    tx.plot(obs_t, df["dew_point_temperature"], color="blue", linewidth=4,
            label="Dew Point Temperature")
    tx.set_ylabel("Temperature ($^\\circ$C)", fontsize=FONT)
    tx.tick_params(labelsize=FONT * 0.8)
    tx.legend(loc="upper right", fontsize=FONT * 0.7)

    ax.axvline(now, color="red", linewidth=5, zorder=10)   # tracking bar
    ax.set_title(f"{STATION} (Oroville Municipal Airport) - "
                 f"{now:%Y-%m-%d %H:%M} UTC", fontsize=FONT, fontweight="bold")


# ---------------------------------------------------------------------------
# Frame
# ---------------------------------------------------------------------------
def draw_frame(path, radar, fld, centre, df, start, end, scan_time):
    fig = plt.figure(figsize=FIG_SIZE)
    gs = GridSpec(2, 5, figure=fig, height_ratios=[1, 0.75], left=0.03, right=0.95,
                  top=0.95, bottom=0.08, wspace=0.45, hspace=0.45)  # room for the IVT colorbar
    axes = [fig.add_subplot(gs[0, i], projection=cfp.PROJ) for i in range(5)]

    # Colorbars are built from fixed scales (not the frame's data), so they
    # are identical in every frame of the GIF.
    cfp.draw_radar(axes[0], radar, centre, scan_time)
    cfp.add_colorbar(fig, axes[0], "radar", "Reflectivity (dBZ)")

    cfp.draw_ivt(axes[1], fld)
    cfp.add_colorbar(fig, axes[1], "wind250", cfp.STYLE["wind250"]["label"])
    cfp.add_colorbar(fig, axes[1], "ivt", cfp.STYLE["ivt"]["label"], horizontal=True)

    for ax, key in zip(axes[2:], ["t850", "slp", "tadv850"]):
        cfp.draw_filled(ax, fld, key, cfp.regional_extent(centre), vectors=(key == "t850"))
        cfp.add_colorbar(fig, ax, key, cfp.STYLE[key]["label"])

    for ax, letter in zip(axes, "abcde"):
        ax.text(0.03, 0.04, f"({letter})", transform=ax.transAxes, fontsize=FONT,
                fontweight="bold", zorder=7,
                bbox=dict(facecolor="white", edgecolor="none", alpha=0.7))

    draw_timeseries(fig.add_subplot(gs[1, :]), df, start, end, scan_time)
    fig.savefig(path, dpi=FRAME_DPI)   # no bbox_inches: keep frame size constant
    plt.close(fig)


PALETTE_SAMPLES = 12   # frames sampled to build the GIF's shared colour palette


def build_gif(frames, out):
    """Join frames into a GIF using ONE palette for every frame.

    GIF frames are limited to 256 colours. Choosing a separate palette per
    frame makes the same colour (e.g. a colorbar step) round to slightly
    different colours from frame to frame, so the colorbars appear to shift.
    A shared palette, built from frames sampled across the event, keeps
    every colour identical in every frame.
    """
    def load(p):
        im = Image.open(p).convert("RGB")
        return im.resize((GIF_WIDTH, round(im.height * GIF_WIDTH / im.width)), Image.LANCZOS)

    picks = np.unique(np.linspace(0, len(frames) - 1, min(PALETTE_SAMPLES, len(frames)))
                      .round().astype(int))
    samples = [load(frames[i]) for i in picks]
    mosaic = Image.new("RGB", (GIF_WIDTH, sum(s.height for s in samples)))
    y = 0
    for s in samples:
        mosaic.paste(s, (0, y))
        y += s.height
    palette = mosaic.quantize(colors=256, method=Image.Quantize.MEDIANCUT)

    images = [load(p).quantize(palette=palette, dither=Image.Dither.NONE) for p in frames]
    images[0].save(out, save_all=True, append_images=images[1:],
                   duration=FRAME_MS, loop=0, optimize=False)


def run_event(event):
    start, end = (pd.Timestamp(t) for t in EVENTS[event])
    event_dir = os.path.join(OUTPUT_DIR, f"Event{event}")
    frame_dir = os.path.join(event_dir, "frames")
    os.makedirs(frame_dir, exist_ok=True)

    df = kove_series(event)
    scans = event_scans(event)
    if not scans:
        print(f"Event {event}: no radar scans found, skipping")
        return
    print(f"Event {event}: {len(scans)} frames, {start:%m-%d %H}Z to {end:%m-%d %H}Z")

    centre = (cfp.KBBX_LAT, cfp.KBBX_LON)
    frames = []
    for i, (t, site, key) in enumerate(scans, 1):
        path = os.path.join(frame_dir, f"frame_{t:%Y%m%d_%H%M%S}.png")
        frames.append(path)
        if os.path.exists(path):
            continue
        radar = cfp.read_scan(site, cfp.s3_bucket().Object(key))
        centre = (radar["rlat"], radar["rlon"]) if site == cfp.RADAR_SITES[0] else centre
        fld = cfp.merra_fields(t.floor("h"))
        draw_frame(path, radar, fld, centre, df, start, end, t)
        print(f"  [{i}/{len(scans)}] {t:%Y-%m-%d %H:%M} {site}")

    out = os.path.join(event_dir, f"combined_kove_pulse{event}.gif")
    build_gif(frames, out)
    print("  saved", out)


def main(selected=None):
    if not glob.glob(os.path.join(cfp.MERRA_DIR, cfp.MERRA_SLV_GLOB.format(date="201702"))):
        print("WARNING: no tavg1_2d_slv_Nx files in", cfp.MERRA_DIR, "- panels (c)-(e) "
              "and the 250 hPa winds will be blank (run Download_MERRA2_slv_Feb2017.py).")
    for event in selected or EVENTS:
        run_event(event)


if __name__ == "__main__":
    main([int(a) for a in sys.argv[1:]] or None)
