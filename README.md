# NCFR_Thesis

Code supporting the master's thesis **"Characterizing Rainfall Variability Within a
Series of Storms Over Northern California in February 2017"** (Parker Malek,
Portland State University, 2025).

## Background

In February 2017 a sequence of atmospheric rivers (ARs) and narrow cold-frontal
rainbands (NCFRs) brought repeated heavy rain to the Feather and Yuba River
watersheds above Lake Oroville, leading to the Oroville Dam spillway crisis.
The thesis breaks this period into eight distinct precipitation pulses and
examines how rainfall varied in time and space within and between them, and
how that variability relates to the synoptic and mesoscale setting of each
storm.

The code in this repository collects the observational and reanalysis data
used in that analysis, identifies and characterizes the precipitation pulses,
and produces the figures and animations in the thesis.

## Data sources

| Source | What it provides | Use in the thesis |
|---|---|---|
| Synoptic Data / MesoWest API | Surface observations at Oroville Municipal Airport (KOVE): hourly precipitation, temperature, dew point, wind speed and direction | Reference time series for defining the eight pulses and choosing the wettest hours of each |
| California Data Exchange Center (CDEC) | Hourly precipitation from gauges across the Feather and Yuba watersheds | Comparing gauge rainfall across the watershed with KOVE, including cumulative-rainfall ratios by pulse |
| NEXRAD Level II (AWS) | Reflectivity from the Beale AFB radar (KBBX), with Sacramento (KDAX) as a backup | Rainband structure and evolution, including NCFR identification |
| MRMS | Gauge-corrected, radar-based hourly precipitation estimates (QPE) | Spatial rainfall patterns over the watersheds |
| MERRA-2 reanalysis | Integrated vapor transport (IVT), 250 hPa winds, 850 hPa temperature and winds, sea-level pressure | Synoptic setting of each pulse: AR strength and position, jet, fronts and temperature advection |
| AR landfall catalog | Dates, times and locations of AR landfalls on the California coast | Placing the February 2017 storms in the context of AR landfalls |

## Repository contents

### Event identification and surface observations
- **`Mesonet_API_script.py`**: the main analysis driver. It pulls KOVE observations for February 2017 from the Synoptic API, breaks the hourly rainfall record into precipitation events, and defines the eight pulses analyzed in the thesis. It then builds the event summary table and compares KOVE with CDEC gauges in the watershed. For each pulse it also calls the radar and reanalysis plotting routines. `Mesonet-API-script.py` is an earlier version.
- **`AR_date_time_landfall.py`**: filters an AR landfall catalog to landfalls inside a California bounding box, then saves and maps their dates and locations (`AR_California_Landfall.pickle`).

### Radar and precipitation estimates
- **`Nexrad_S3_Demo.py`**: downloads NEXRAD Level II scans from AWS and plots reflectivity. In the same figure it plots the MERRA-2 fields (IVT, 850 hPa temperature, SLP and 850 hPa temperature advection) and a KOVE time series for each hour of a pulse. These per-hour images are the basis of the multi-panel synoptic figures and of the event animations. `plottest.py` is a development version.
- **`MRMS_data_pull.py`**: downloads MRMS gauge-corrected hourly QPE for a date range and maps it over the region.

### Reanalysis
- **`MERRAII_IVT.py`**: plots MERRA-2 IVT during extreme-precipitation events.
- **`SLP_final.py`**: plots sea-level pressure panels at several times of day across consecutive days.
- **`wind_check.py`**: a code snippet for checking wind fields (contours and vectors) on a map.

### Figure and animation assembly
- **`combine_figures.py`**: pastes the four per-hour images for each pulse side by side into the multi-panel figures in the thesis.
- **`create_gif.py`** and **`Make_video.R`**: assemble per-frame images into animated GIFs or videos that follow each pulse through time.
- **`create_panel_figures.py`**: placeholder.

### Documents
- `Thesis.docx`: the thesis manuscript.
- `Draft_Thesis-Proposal_PM.docx`, `Thesis-Proposal-Malek-ACMcomments.docx` and `Thesis_Proposal.pptx`: thesis proposal drafts, reviewer comments and presentation.

### Not part of the thesis analysis
- `runfair.py` (a wrapper for the FaIR 2.1 climate model) and `untitled0.py` (scratch work).

## Workflow

1. **Define the events.** Pull KOVE observations and split February 2017 into the eight precipitation pulses (`Mesonet_API_script.py`).
2. **Characterize rainfall.** Compare KOVE with CDEC gauges across the watershed and with MRMS QPE to describe how rainfall varied within and between pulses.
3. **Describe the storm environment.** For the wettest hours of each pulse, plot radar reflectivity alongside MERRA-2 IVT, 250 hPa winds, 850 hPa temperature, SLP and temperature advection (`Nexrad_S3_Demo.py`).
4. **Build figures and animations.** Combine the per-hour images into the thesis panel figures (`combine_figures.py`), and into animations that follow each pulse through time (`create_gif.py`, `Make_video.R`).

## Requirements

Python 3 with `numpy`, `pandas`, `matplotlib`, `xarray`, `netCDF4`, `cartopy`, `metpy`, `pyproj`, `boto3` and `requests`. Some older plotting scripts use `basemap`. Animation assembly uses `imageio` and `Pillow`, or R with the `av` package.

Access requirements:
- **Synoptic API:** a token. Historical requests need a plan that covers 2017.
- **MERRA-2 downloads:** a NASA Earthdata login.
- **NEXRAD and MRMS:** publicly available.

Many scripts contain hard-coded local data paths (for example `G:/NCFR Thesis/...`) that need to be updated before running.
