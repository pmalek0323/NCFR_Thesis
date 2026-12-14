"""
===============================================================================
CDEC_data_pull.py
===============================================================================
Purpose
-------
Download February 2017 hourly precipitation data from the California Data
Exchange Center (CDEC) for all 28 precipitation stations shown on the
study-area map of the Feather River / Oroville Dam watershed, then plot the
eight February 2017 precipitation events (including the NCFR events studied
in this thesis) at each site.

Stations (all stations on the study-area map)
---------------------------------------------
    North Fork Feather (yellow):  CHS, WWD, PVL, HMB, RTL, BUP, BKL, FOR, BRS
    East Branch / Indian (orange): KTL, ANT, CSH, QYR, QCY
    Middle Fork Feather (blue):   GRZ, DAV, FRD, PLP, SVL, FBS
    South Fork / Yuba (green):    LAP, GOL, PKC, SBY, CAM, ALY, DRC, LSP
    Stations with no February 2017 precipitation data on CDEC are reported
    and skipped.

Process
-------
1. Package check: pandas, requests and matplotlib are installed with pip
   if they are missing.
2. Data request: each station is requested through the CDEC CSV data
   servlet, using CDEC's URL query format:
       https://cdec.water.ca.gov/dynamicapp/req/CSVDataServlet?
           Stations=<ID>&SensorNums=<sensor>&dur_code=<H|E>&
           Start=YYYY-MM-DD&End=YYYY-MM-DD
   Sensor 2 (PRECIPITATION, ACCUMULATED, inches) is tried first, then
   sensor 16 (PRECIPITATION, TIPPING BUCKET, inches). Hourly (H) data is
   tried first, then event (E) data, which is resampled to hourly.
   The request runs from 31 Jan to 1 Mar, so the first hour of February
   can be differenced against the previous reading.
3. Processing: the accumulated precipitation (inches) is converted to hourly
   increments by differencing. Negative values (gauge resets or drains) and
   unrealistic spikes are set to 0 or NaN, and the result is converted to mm.
4. Output (all under C:\\Users\\Parker\\Documents\\Oroville\\CDEC):
       <AREA>/<SITE>/                        AREA is one of North_Fork_Feather,
                                             East_Branch_Indian_Creek,
                                             Middle_Fork_Feather,
                                             South_Fork_Feather_Yuba
           <SITE>_Feb2017_raw.csv            raw CDEC download
           <SITE>_Feb2017_hourly_precip.csv  processed hourly precip (mm)
           <SITE>_Feb2017_full_month.png     full-month time series with
                                             the 8 events shaded
           <SITE>_Event1_....png ... <SITE>_Event8_....png
                                             hourly precipitation time series
                                             for each of the 8 events
           <SITE>_Feb2017_event_grid.png     all 8 events in one 4x2 grid
                                             (same y-axis range in every
                                             panel for comparison)
       CDEC_Feb2017_event_summary.csv        per-site/per-event totals

Event definitions (from the thesis event table, format mm-dd-hh, 2017)
----------------------------------------------------------------------
    1: 02-02-11 to 02-04-14      5: 02-09-08 to 02-10-00
    2: 02-06-00 to 02-06-08      6: 02-16-06 to 02-16-13
    3: 02-06-22 to 02-07-15      7: 02-17-05 to 02-18-18
    4: 02-08-07 to 02-08-22      8: 02-19-06 to 02-21-04

Notes
-----
* CDEC timestamps are Pacific Standard Time (PST). The event times are
  assumed to be PST as well.
* A timestamp marks the end of the hour, so the value at 02-02-11 is the
  precipitation that fell between 10:00 and 11:00.
===============================================================================

"""

import importlib
import subprocess
import sys

# -----------------------------------------------------------------------------
# 1. Ensure required packages are installed
# -----------------------------------------------------------------------------
REQUIRED_PACKAGES = {"pandas": "pandas", "requests": "requests",
                     "matplotlib": "matplotlib"}

for module_name, pip_name in REQUIRED_PACKAGES.items():
    try:
        importlib.import_module(module_name)
    except ImportError:
        print(f"Installing missing package: {pip_name}")
        subprocess.check_call([sys.executable, "-m", "pip", "install", pip_name])

import io
import os
import time

import matplotlib
matplotlib.use("Agg")  # write figures to file without a display
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd
import requests

# -----------------------------------------------------------------------------
# 2. Configuration
# -----------------------------------------------------------------------------
OUTPUT_DIR = r"C:\Users\Parker\Documents\Oroville\CDEC"

# All 28 stations shown on the study-area map. Names are for plot titles only;
# the CDEC station ID is what drives the data request. Blank names have not been
# checked against CDEC, so plots for those stations are titled with the ID only.
STATIONS = {
    # North Fork Feather (yellow on map)
    "CHS": "Chester",
    "WWD": "Westwood",
    "PVL": "",
    "HMB": "",
    "RTL": "",
    "BUP": "",
    "BKL": "Bucks Lake",
    "FOR": "Four Trees",
    "BRS": "Brush Creek",
    # East Branch / Indian Creek (orange on map)
    "KTL": "",
    "ANT": "Antelope Lake",
    "CSH": "",
    "QYR": "",
    "QCY": "Quincy",
    # Middle Fork Feather (blue on map)
    "GRZ": "",
    "DAV": "Lake Davis",
    "FRD": "Frenchman Dam",
    "PLP": "",
    "SVL": "Sierraville",
    "FBS": "Forbestown",
    # South Fork Feather / Yuba (green on map)
    "LAP": "La Porte",
    "GOL": "Gold Lake",
    "PKC": "Pike County Lookout",
    "SBY": "Strawberry Valley",
    "CAM": "Camptonville",
    "ALY": "Alleghany",
    "DRC": "",
    "LSP": "",
}

# Watershed areas (map colours). Each site's output folder is placed inside
# the folder for its area, e.g. CDEC\North_Fork_Feather\CHS
AREAS = {
    "North_Fork_Feather": ["CHS", "WWD", "PVL", "HMB", "RTL", "BUP", "BKL",
                           "FOR", "BRS"],
    "East_Branch_Indian_Creek": ["KTL", "ANT", "CSH", "QYR", "QCY"],
    "Middle_Fork_Feather": ["GRZ", "DAV", "FRD", "PLP", "SVL", "FBS"],
    "South_Fork_Feather_Yuba": ["LAP", "GOL", "PKC", "SBY", "CAM", "ALY",
                                "DRC", "LSP"],
}
SITE_AREA = {site: area for area, sites in AREAS.items() for site in sites}


def site_label(site, name):
    """Plot label: 'ID (Name)' when a name is known, otherwise just the ID."""
    return f"{site} ({name})" if name else site


CDEC_URL = "https://cdec.water.ca.gov/dynamicapp/req/CSVDataServlet"
SENSOR_OPTIONS = [2, 16]        # 2 = accumulated precip, 16 = tipping bucket
DURATION_OPTIONS = ["H", "E"]   # H = hourly, E = event

# Request window (one day of padding on each side for differencing)
REQUEST_START = "2017-01-31"
REQUEST_END = "2017-03-01"
FEB_START = pd.Timestamp("2017-02-01 00:00")
FEB_END = pd.Timestamp("2017-02-28 23:00")

INCH_TO_MM = 25.4
MAX_HOURLY_MM = 76.2  # 3 in/hr; larger hourly values are treated as errors

# The 8 February 2017 events (start, end) in PST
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
EVENTS = {k: (pd.Timestamp(s), pd.Timestamp(e)) for k, (s, e) in EVENTS.items()}

EVENT_COLORS = plt.cm.tab10.colors


# -----------------------------------------------------------------------------
# 3. Data download
# -----------------------------------------------------------------------------
def build_cdec_url(station, sensor, dur_code, start, end):
    """Build a CDEC CSVDataServlet URL."""
    return (f"{CDEC_URL}?Stations={station}&SensorNums={sensor}"
            f"&dur_code={dur_code}&Start={start}&End={end}")


def fetch_cdec_csv(station, sensor, dur_code, retries=3):
    """Download one CDEC CSV and return it as a DataFrame (empty if no data)."""
    url = build_cdec_url(station, sensor, dur_code, REQUEST_START, REQUEST_END)
    for attempt in range(1, retries + 1):
        try:
            resp = requests.get(url, timeout=60)
            resp.raise_for_status()
            text = resp.text.strip()
            if not text or "STATION_ID" not in text.upper():
                return pd.DataFrame(), url
            df = pd.read_csv(io.StringIO(text))
            df.columns = [c.strip().upper() for c in df.columns]
            return df, url
        except (requests.RequestException, pd.errors.ParserError) as exc:
            print(f"    attempt {attempt} failed for {url}: {exc}")
            time.sleep(3 * attempt)
    return pd.DataFrame(), url


def parse_cdec_values(df):
    """Return a time-indexed numeric Series of accumulated precip (inches)."""
    time_col = "DATE TIME" if "DATE TIME" in df.columns else "OBS DATE"
    times = pd.to_datetime(df[time_col].astype(str), format="%Y%m%d %H%M",
                           errors="coerce")
    values = pd.to_numeric(df["VALUE"], errors="coerce")  # '---' -> NaN
    series = pd.Series(values.values, index=times).dropna()
    series = series[~series.index.isna()].sort_index()
    series = series[~series.index.duplicated(keep="last")]
    return series


def get_station_data(station):
    """Try the sensor/duration combinations until usable data is found."""
    for sensor in SENSOR_OPTIONS:
        for dur_code in DURATION_OPTIONS:
            print(f"  Requesting {station}: sensor {sensor}, duration {dur_code}")
            raw_df, url = fetch_cdec_csv(station, sensor, dur_code)
            if raw_df.empty or "VALUE" not in raw_df.columns:
                continue
            series = parse_cdec_values(raw_df)
            if series.empty:
                continue
            print(f"    -> {len(series)} valid records from {url}")
            return raw_df, series, sensor, dur_code
    return pd.DataFrame(), pd.Series(dtype=float), None, None


# -----------------------------------------------------------------------------
# 4. Processing
# -----------------------------------------------------------------------------
def accumulated_to_hourly_mm(accum_in, dur_code):
    """Convert accumulated precipitation (in) to hourly increments (mm)."""
    if dur_code == "E":
        # Event data: last accumulated reading in each hour
        accum_in = accum_in.resample("h", label="right", closed="right").last()
    full_index = pd.date_range(accum_in.index.min().floor("h"),
                               accum_in.index.max().ceil("h"), freq="h")
    accum_in = accum_in.reindex(full_index)

    hourly_in = accum_in.diff()
    hourly_in[hourly_in < 0] = 0.0           # gauge reset or drain
    hourly_mm = hourly_in * INCH_TO_MM
    hourly_mm[hourly_mm > MAX_HOURLY_MM] = float("nan")  # unrealistic spike

    feb_index = pd.date_range(FEB_START, FEB_END, freq="h")
    out = pd.DataFrame(index=feb_index)
    out.index.name = "DATETIME_PST"
    out["ACCUM_PRECIP_IN"] = accum_in.reindex(feb_index)
    out["HOURLY_PRECIP_MM"] = hourly_mm.reindex(feb_index)
    return out


# -----------------------------------------------------------------------------
# 5. Plotting
# -----------------------------------------------------------------------------
def cumulative_from_zero(data, start):
    """Running total that starts at 0 at the beginning of the first hour."""
    cum = data.fillna(0).cumsum()
    zero = pd.Series([0.0], index=[start - pd.Timedelta(hours=1)])
    return pd.concat([zero, cum])


def plot_full_month(site, name, hourly, out_path):
    """Full-month hourly precipitation with the 8 events shaded."""
    fig, ax = plt.subplots(figsize=(14, 5))
    ax.bar(hourly.index, hourly["HOURLY_PRECIP_MM"], width=1 / 24,
           color="steelblue", align="edge", label="Hourly precipitation")
    for ev, (start, end) in EVENTS.items():
        ax.axvspan(start - pd.Timedelta(hours=1), end,
                   color=EVENT_COLORS[(ev - 1) % 10], alpha=0.2)
        ax.text(start, 1.0, f"E{ev}", transform=ax.get_xaxis_transform(),
                ha="left", va="top", fontsize=9, fontweight="bold")
    ax.set_title(f"{site_label(site, name)} - Hourly Precipitation, "
                 f"February 2017")
    ax.set_xlabel("Date (PST)")
    ax.set_ylabel("Hourly precipitation (mm)")
    ax.set_xlim(FEB_START - pd.Timedelta(hours=1), FEB_END)
    ax.xaxis.set_major_locator(mdates.DayLocator(interval=2))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(out_path, dpi=200)
    plt.close(fig)


def plot_event(site, name, hourly, ev, start, end, out_path):
    """Hourly precipitation time series for one event."""
    data = hourly.loc[start:end, "HOURLY_PRECIP_MM"]
    total = data.sum(min_count=1)
    peak = data.max()
    mean = data.mean()
    duration_hr = int((end - start) / pd.Timedelta(hours=1))

    fig, ax = plt.subplots(figsize=(10, 5))
    ax.bar(data.index - pd.Timedelta(hours=1), data.values, width=1 / 24,
           align="edge", color=EVENT_COLORS[(ev - 1) % 10],
           edgecolor="black", linewidth=0.4, label="Hourly precipitation")
    ax2 = ax.twinx()
    cum = cumulative_from_zero(data, start)
    ax2.plot(cum.index, cum.values, color="black", lw=1.5,
             label="Cumulative precipitation")
    ax2.set_ylabel("Cumulative precipitation (mm)")

    ax.set_title(f"{site_label(site, name)} - Event {ev}: "
                 f"{start:%m-%d %H:00} to {end:%m-%d %H:00} PST 2017")
    ax.set_xlabel("Date-Hour (PST)")
    ax.set_ylabel("Hourly precipitation (mm)")
    ax.set_xlim(start - pd.Timedelta(hours=1), end)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d\n%H:00"))
    ax.grid(axis="y", alpha=0.3)

    stats = (f"Total: {total:.1f} mm\nMean: {mean:.2f} mm/hr\n"
             f"Max: {peak:.1f} mm/hr\nLength: {duration_hr} hr")
    ax.text(0.01, 0.97, stats, transform=ax.transAxes, va="top", fontsize=9,
            bbox=dict(boxstyle="round", facecolor="white", alpha=0.8))

    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="upper right", fontsize=9)
    fig.tight_layout()
    fig.savefig(out_path, dpi=200)
    plt.close(fig)

    return {"SITE": site, "EVENT": ev, "START_PST": start, "END_PST": end,
            "LENGTH_HR": duration_hr, "TOTAL_MM": round(total, 2),
            "MEAN_HOURLY_MM": round(mean, 2), "MAX_HOURLY_MM": round(peak, 2),
            "MISSING_HOURS": int(data.isna().sum())}


def plot_event_grid(site, name, hourly, out_path):
    """All 8 events in one 4-row x 2-column figure.

    The hourly (left) and cumulative (right) y-axes use the same range in
    every panel, so events can be compared directly within a site.
    """
    event_data = {ev: hourly.loc[s:e, "HOURLY_PRECIP_MM"]
                  for ev, (s, e) in EVENTS.items()}
    max_hourly = max((d.max() for d in event_data.values()
                      if d.notna().any()), default=1.0)
    max_cum = max((d.fillna(0).cumsum().max() for d in event_data.values()),
                  default=1.0)
    hourly_ylim = max(max_hourly, 1.0) * 1.15
    cum_ylim = max(max_cum, 1.0) * 1.15

    fig, axes = plt.subplots(4, 2, figsize=(14, 16))
    for ax, (ev, (start, end)) in zip(axes.flat, EVENTS.items()):
        data = event_data[ev]
        color = EVENT_COLORS[(ev - 1) % 10]
        ax.bar(data.index - pd.Timedelta(hours=1), data.values, width=1 / 24,
               align="edge", color=color, edgecolor="black", linewidth=0.4)
        ax2 = ax.twinx()
        if data.notna().any():
            cum = cumulative_from_zero(data, start)
            ax2.plot(cum.index, cum.values, color="black", lw=1.3)
        ax.set_ylim(0, hourly_ylim)
        ax2.set_ylim(0, cum_ylim)

        ax.set_title(f"Event {ev}: {start:%m-%d %H:00} to {end:%m-%d %H:00}",
                     fontsize=11)
        ax.set_xlim(start - pd.Timedelta(hours=1), end)
        ax.xaxis.set_major_locator(mdates.AutoDateLocator(maxticks=6))
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d\n%H:00"))
        ax.tick_params(axis="x", labelsize=8)
        ax.grid(axis="y", alpha=0.3)

        total = data.sum(min_count=1)
        peak = data.max()
        missing = int(data.isna().sum())
        stats = (f"Total: {total:.1f} mm\nMax: {peak:.1f} mm/hr"
                 if data.notna().any() else "No data")
        if missing and data.notna().any():
            stats += f"\nMissing: {missing} hr"
        ax.text(0.02, 0.96, stats, transform=ax.transAxes, va="top",
                fontsize=8.5,
                bbox=dict(boxstyle="round", facecolor="white", alpha=0.8))

        col = (ev - 1) % 2
        if col == 0:
            ax.set_ylabel("Hourly precip (mm)")
        else:
            ax2.set_ylabel("Cumulative precip (mm)")

    fig.suptitle(f"{site_label(site, name)} - Hourly Precipitation for the "
                 f"8 February 2017 Events (PST)\n"
                 f"Bars: hourly precipitation   Line: cumulative "
                 f"precipitation", fontsize=13)
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    fig.savefig(out_path, dpi=200)
    plt.close(fig)


# -----------------------------------------------------------------------------
# 6. Main workflow
# -----------------------------------------------------------------------------
def main():
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    summary_rows = []
    skipped = []

    for site, name in STATIONS.items():
        print(f"\n=== {site} - {name} ===")
        area = SITE_AREA.get(site, "Other")
        site_dir = os.path.join(OUTPUT_DIR, area, site)
        os.makedirs(site_dir, exist_ok=True)

        raw_df, accum, sensor, dur_code = get_station_data(site)
        if accum.empty:
            print(f"  WARNING: no precipitation data found for {site}; skipping.")
            skipped.append(site)
            continue

        raw_df.to_csv(os.path.join(site_dir, f"{site}_Feb2017_raw.csv"),
                      index=False)

        hourly = accumulated_to_hourly_mm(accum, dur_code)
        hourly["SENSOR"] = sensor
        hourly["DUR_CODE"] = dur_code
        hourly.to_csv(os.path.join(site_dir,
                                   f"{site}_Feb2017_hourly_precip.csv"))
        print(f"  February total: {hourly['HOURLY_PRECIP_MM'].sum():.1f} mm "
              f"({hourly['HOURLY_PRECIP_MM'].isna().sum()} missing hours)")

        plot_full_month(site, name, hourly,
                        os.path.join(site_dir, f"{site}_Feb2017_full_month.png"))

        for ev, (start, end) in EVENTS.items():
            fname = (f"{site}_Event{ev}_{start:%m%d%H}-{end:%m%d%H}"
                     f"_hourly_precip.png")
            row = plot_event(site, name, hourly, ev, start, end,
                             os.path.join(site_dir, fname))
            summary_rows.append({"AREA": area, **row})
        plot_event_grid(site, name, hourly,
                        os.path.join(site_dir, f"{site}_Feb2017_event_grid.png"))
        print(f"  Saved 8 event plots and event grid to {site_dir}")

    if summary_rows:
        summary_path = os.path.join(OUTPUT_DIR, "CDEC_Feb2017_event_summary.csv")
        pd.DataFrame(summary_rows).to_csv(summary_path, index=False)
        print(f"\nEvent summary saved to {summary_path}")
    if skipped:
        print(f"\nStations skipped (no CDEC precip data): {', '.join(skipped)}")
    print("\nDone.")


if __name__ == "__main__":
    main()
