#!/usr/bin/env python3
"""Read eTicket's advertised Dancefloor status without reserving tickets."""

import argparse
import datetime as dt
import http.cookiejar
import json
import math
import os
from pathlib import Path
import tempfile
import urllib.error
import urllib.parse
import urllib.request


EVENT_ID = 8542
EVENT_NAME = "MARTIN GARRIX"
EVENT_URL = "https://www.eticket.gt/paso1a.aspx?idevento=8542"
TARGET_SECTION = "DANCEFLOOR"
TARGET_SECTION_ID = 51668
AUTH_URL = "https://www.eticket.gt/webRequests/Access/Auth.ashx?action=getGuestToken"
# Observed in the official event page's API_URL and paso1a.js loadSections().
SECTIONS_URL = "https://api.eticket.com.gt/v2/sections/event/8542"
ALLOWED_HOSTS = {"www.eticket.gt", "queue.eticket.com.gt", "api.eticket.com.gt"}
MAX_RESPONSE_BYTES = 2_000_000
TIMEOUT_SECONDS = 25
USER_AGENT = "Mozilla/5.0 (compatible; DancefloorAvailabilityMonitor/1.0)"


class CheckError(Exception):
    """A safe, non-secret explanation for an indeterminate check."""


class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urllib.parse.urlsplit(newurl)
        if (
            url.scheme != "https"
            or url.hostname not in ALLOWED_HOSTS
            or url.username is not None
            or url.password is not None
            or url.port not in (None, 443)
        ):
            raise CheckError("The site redirected to an unexpected destination.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def read_response(opener, request):
    with opener.open(request, timeout=TIMEOUT_SECONDS) as response:
        body = response.read(MAX_RESPONSE_BYTES + 1)
        if len(body) > MAX_RESPONSE_BYTES:
            raise CheckError("The site's response exceeded the expected size.")
        charset = response.headers.get_content_charset() or "utf-8"
        return body.decode(charset, errors="replace")


def fetch_sections():
    """Read the page's public guest API; keep tokens and cookies in memory.

    oauth.js getGuestToken() uses the empty POST below; paso1a.js loadSections()
    uses the authenticated GET. Neither operation creates a cart or reservation.
    """
    opener = urllib.request.build_opener(
        SafeRedirectHandler(),
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
    )
    base_headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/json"}
    headers = dict(base_headers, Referer=EVENT_URL)
    guest = json.loads(read_response(opener, urllib.request.Request(AUTH_URL, data=b"", headers=headers)))
    if not isinstance(guest, dict) or not isinstance(guest.get("access_token"), str) or not guest["access_token"]:
        raise CheckError("The site's public guest session could not be established.")

    headers.update({"Authorization": "Bearer " + guest["access_token"], "Origin": "https://www.eticket.gt"})
    request = urllib.request.Request(SECTIONS_URL, headers=headers)
    return json.loads(read_response(opener, request))


def safe_evidence(section):
    """Keep only the documented display fields, never entire API responses."""
    evidence = {}
    for key in ("sectionID", "name", "isSoldOut", "lowestPriceAvailable", "availablePricesQuantity"):
        value = section.get(key)
        if isinstance(value, (str, bool, int)) or value is None:
            evidence[key] = value
        elif isinstance(value, float) and math.isfinite(value):
            evidence[key] = value
    return evidence


def classify_sections(payload):
    if not isinstance(payload, list) or not payload:
        return "unknown", [], "The availability response was not a non-empty section list."
    if any(
        not isinstance(section, dict)
        or not isinstance(section.get("name"), str)
        or type(section.get("sectionID")) is not int
        for section in payload
    ):
        return "unknown", [], "The availability response contained malformed section records."

    candidates = [
        section for section in payload
        if section["name"].strip().casefold() == TARGET_SECTION.casefold()
        or section["sectionID"] == TARGET_SECTION_ID
    ]
    evidence = [safe_evidence(section) for section in candidates]
    if not candidates:
        return "unknown", evidence, "Dancefloor was missing from the availability response."
    if len(candidates) != 1:
        return "unknown", evidence, "The availability response contained ambiguous Dancefloor records."
    section = candidates[0]
    if section["sectionID"] != TARGET_SECTION_ID or section["name"].strip().casefold() != TARGET_SECTION.casefold():
        return "unknown", evidence, "The Dancefloor section name or ID changed; review is required."
    if type(section.get("isSoldOut")) is not bool:
        return "unknown", evidence, "Dancefloor's isSoldOut field was missing or was not a boolean."
    if section["isSoldOut"]:
        return "sold_out", evidence, "The event page's section API marks Dancefloor as sold out."
    return "available", evidence, "The event page's section API marks Dancefloor as available; checkout is not verified."


def check(input_json=None):
    result = {
        "schema_version": 1,
        "event_id": EVENT_ID,
        "event_name": EVENT_NAME,
        "url": EVENT_URL,
        "target_section": TARGET_SECTION,
        "checked_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "status": "unknown",
        "sections": [],
        "reason": "The check did not complete.",
    }
    try:
        if input_json is None:
            payload = fetch_sections()
        else:
            payload = json.loads(Path(input_json).read_text(encoding="utf-8"))
        result["status"], result["sections"], result["reason"] = classify_sections(payload)
    except CheckError as exc:
        result["reason"] = str(exc)
    except urllib.error.HTTPError as exc:
        result["reason"] = "The site returned HTTP {} during the check.".format(exc.code)
    except urllib.error.URLError:
        result["reason"] = "The site could not be reached during the check."
    except (json.JSONDecodeError, UnicodeError, LookupError):
        result["reason"] = "The site or input file returned data that could not be decoded."
    except (OSError, ValueError):
        result["reason"] = "The check encountered an I/O error or an invalid response."
    return result


def atomic_write(path, text):
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_name = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent, delete=False) as temporary:
            temporary_name = temporary.name
            temporary.write(text)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_name, destination)
    finally:
        if temporary_name is not None and os.path.exists(temporary_name):
            os.unlink(temporary_name)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Atomically write the same JSON result to this path.")
    parser.add_argument("--input-json", type=Path, help="Classify a saved sections fixture without accessing the network.")
    args = parser.parse_args(argv)
    result = check(args.input_json)
    encoded = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    if args.output is not None:
        try:
            atomic_write(args.output, encoded)
        except OSError:
            result["status"] = "unknown"
            result["reason"] = "The check result could not be saved to the requested output path."
            encoded = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    print(encoded, end="")
    return 2 if result["status"] == "unknown" else 0


if __name__ == "__main__":
    raise SystemExit(main())
