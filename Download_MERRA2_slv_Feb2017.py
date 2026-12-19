"""
Download_MERRA2_slv_Feb2017.py
==============================

Downloads MERRA-2 tavg1_2d_slv_Nx (collection M2T1NXSLV, v5.12.4) hourly
single-level fields for 1-28 February 2017 from NASA GES DISC, subset by
OPeNDAP to only the variables and domain that
Cleaned_Figure_Production_PMalek.py needs:

    U250, V250 (250 hPa wind), SLP, T850, U850, V850, U10M, V10M

Domain matches the existing tavg1_2d_int_Nx.SUB.nc files:
    lon -178.75 to -101.25 (indices 2..126), lat 13.0 to 74.5 (indices 206..329)

Files are written to MERRA_DIR as
    MERRA2_400.tavg1_2d_slv_Nx.201702DD.SUB.nc
and existing files are skipped.

Authentication (one of)
-----------------------
1. EARTHDATA_TOKEN environment variable holding an Earthdata Login bearer
   token (generate at https://urs.earthdata.nasa.gov -> Generate Token), or
2. A %USERPROFILE%\\_netrc file containing
       machine urs.earthdata.nasa.gov login <username> password <password>
The Earthdata account must have "NASA GESDISC DATA ARCHIVE" authorized
(Profile -> Applications -> Authorized Apps).
"""

import netrc
import os
import sys

import requests

MERRA_DIR = r"C:\Users\Parker\Documents\Oroville\MERRAII_Data"
# NASA Earthdata cloud OPeNDAP (Hyrax); the old goldsmr4 OPeNDAP server is retired (HTTP 410)
BASE = ("https://opendap.earthdata.nasa.gov/collections/C1276812863-GES_DISC/granules/"
        "M2T1NXSLV.5.12.4%3AMERRA2_400.tavg1_2d_slv_Nx.201702{day:02d}.nc4.dap.nc4")
VARIABLES = ["U250", "V250", "SLP", "T850", "U850", "V850", "U10M", "V10M"]
LAT_IDX = (206, 329)   # 13.0 .. 74.5 N   (0.5 deg grid from -90)
LON_IDX = (2, 126)     # -178.75 .. -101.25 (0.625 deg grid from -180)
EDL_HOST = "urs.earthdata.nasa.gov"


class EarthdataSession(requests.Session):
    """Keeps credentials on the redirect to Earthdata Login only."""

    def rebuild_auth(self, prepared_request, response):
        headers = prepared_request.headers
        url = requests.utils.urlparse(prepared_request.url).hostname
        if "Authorization" in headers and not url.endswith("earthdata.nasa.gov"):
            del headers["Authorization"]


def make_session():
    s = EarthdataSession()
    token = os.environ.get("EARTHDATA_TOKEN")
    if token:
        s.headers["Authorization"] = f"Bearer {token}"
        return s
    try:
        auth = netrc.netrc().authenticators(EDL_HOST)
    except (FileNotFoundError, netrc.NetrcParseError):
        auth = None
    if not auth:
        sys.exit("No Earthdata credentials: set EARTHDATA_TOKEN or create "
                 "%USERPROFILE%\\_netrc (see header).")
    s.auth = (auth[0], auth[2])
    return s


def subset_url(day):
    # DAP4 constraint expression: /var[start:stride:stop], ';'-separated
    t = "[0:1:23]"
    y = f"[{LAT_IDX[0]}:1:{LAT_IDX[1]}]"
    x = f"[{LON_IDX[0]}:1:{LON_IDX[1]}]"
    fields = [f"/{v}{t}{y}{x}" for v in VARIABLES] + [f"/time{t}", f"/lat{y}", f"/lon{x}"]
    return BASE.format(day=day) + "?dap4.ce=" + requests.utils.quote(";".join(fields), safe="/:;")

#pull February 2017 MERRA2 single-level data from NASA GES DISC, subset by OPeNDAP to only the variables and domain needed for Cleaned_Figure_Production_PMalek.py. Save files to MERRA_DIR as MERRA2_400.tavg1_2d_slv_Nx.201702DD.SUB.nc, skipping existing files. Requires Earthdata credentials via EARTHDATA_TOKEN or _netrc file.
def main():
    os.makedirs(MERRA_DIR, exist_ok=True)
    session = make_session()
    failed = []
    for day in range(1, 29):
        out = os.path.join(MERRA_DIR, f"MERRA2_400.tavg1_2d_slv_Nx.201702{day:02d}.SUB.nc")
        if os.path.exists(out) and os.path.getsize(out) > 0:
            print(f"2017-02-{day:02d}: exists, skipping")
            continue
        r = session.get(subset_url(day), timeout=300)
        ctype = r.headers.get("Content-Type", "")
        if r.status_code != 200 or "html" in ctype:
            print(f"2017-02-{day:02d}: FAILED (HTTP {r.status_code}, {ctype})")
            failed.append(day)
            continue
        with open(out, "wb") as f:
            f.write(r.content)
        print(f"2017-02-{day:02d}: saved {len(r.content) / 1e6:.1f} MB")
    if failed:
        sys.exit(f"Failed days: {failed}. Check credentials / GES DISC app authorization.")


if __name__ == "__main__":
    main()
