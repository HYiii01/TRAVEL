import logging
import re
import threading
import time
from datetime import datetime, timedelta
from functools import lru_cache
from urllib.parse import urljoin, urlparse
from uuid import UUID

import httpx

from services.profile_service import get_user_client

logger = logging.getLogger(__name__)

COORD_PATTERNS = [
    re.compile(r"@(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)"),
    re.compile(r"[?&](?:q|ll)=(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)"),
    re.compile(r"!3d(-?\d+(?:\.\d+)?)!4d(-?\d+(?:\.\d+)?)"),
]
GOOGLE_MAPS_SHORT_HOSTS = {"goo.gl", "maps.app.goo.gl"}
GOOGLE_MAPS_HOSTS = {
    "google.com",
    "maps.google.com",
    "www.google.com",
    "goo.gl",
    "maps.app.goo.gl",
}

_last_nominatim_call = 0.0
_nominatim_lock = threading.Lock()


def get_user_trips(user_id: str, access_token: str | None = None) -> list[dict]:
    if not user_id or not access_token:
        return []

    try:
        supabase = get_user_client(access_token)
        res = (
            supabase.table("trips")
            .select("*")
            .eq("owner_id", user_id)
            .order("created_at", desc=True)
            .execute()
        )
        return res.data or []
    except Exception as exc:
        logger.warning("get_user_trips error: %s", exc)
        return []


def create_trip(
    supabase_client,
    user_id: str,
    title: str,
    destination: str = "",
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict | None:
    payload = {
        "owner_id": user_id,
        "title": title,
        "destination": destination or None,
        "start_date": start_date or None,
        "end_date": end_date or None,
    }
    res = supabase_client.table("trips").insert(payload).execute()
    rows = res.data or []
    created = rows[0] if rows else None

    if created and created.get("id"):
        try:
            supabase_client.table("trip_members").insert({
                "trip_id": created["id"],
                "user_id": user_id,
                "role": "owner",
            }).execute()
        except Exception as exc:
            logger.warning("trip_members insert warning: %s", exc)

    return created


def get_trip_by_id(supabase_client, trip_id: str) -> dict | None:
    try:
        UUID(str(trip_id))
    except (ValueError, TypeError):
        return None

    res = (
        supabase_client.table("trips")
        .select("*")
        .eq("id", trip_id)
        .limit(1)
        .execute()
    )
    rows = res.data or []
    return rows[0] if rows else None


def _resolve_google_maps_short_url(url: str) -> str:
    current_url = url
    for _ in range(5):
        try:
            response = httpx.head(
                current_url,
                follow_redirects=False,
                timeout=3,
            )
            if response.status_code not in {301, 302, 303, 307, 308}:
                return current_url
            location = response.headers.get("Location")
        except (httpx.HTTPError, httpx.InvalidURL, ValueError):
            logger.warning("Unable to resolve Google Maps short link", exc_info=True)
            return current_url

        if not location:
            return current_url

        next_url = urljoin(current_url, location)
        parsed = urlparse(next_url)
        hostname = (parsed.hostname or "").lower()
        if parsed.scheme not in {"http", "https"} or hostname not in GOOGLE_MAPS_HOSTS:
            logger.warning("Google Maps short link redirected to an unsupported host")
            return current_url
        current_url = next_url

    return current_url


def parse_google_maps_coords(raw_text: str) -> tuple[float | None, float | None]:
    if not raw_text:
        return None, None

    text = raw_text.strip()
    try:
        parsed = urlparse(text)
        hostname = (parsed.hostname or "").lower()
    except ValueError:
        return None, None

    if hostname in GOOGLE_MAPS_SHORT_HOSTS and parsed.scheme in {"http", "https"}:
        text = _resolve_google_maps_short_url(text)

    for pattern in COORD_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        try:
            lat, lng = float(match.group(1)), float(match.group(2))
        except ValueError:
            continue
        if -90 <= lat <= 90 and -180 <= lng <= 180:
            return lat, lng

    return None, None


@lru_cache(maxsize=512)
def cached_nominatim_search(query: str) -> tuple[float | None, float | None]:
    global _last_nominatim_call

    normalized_query = (query or "").strip().lower()
    if not normalized_query:
        return None, None

    with _nominatim_lock:
        if _last_nominatim_call > 0:
            elapsed = time.monotonic() - _last_nominatim_call
            if elapsed < 1.0:
                time.sleep(1.0 - elapsed)

        try:
            _last_nominatim_call = time.monotonic()
            response = httpx.get(
                "https://nominatim.openstreetmap.org/search",
                params={"q": normalized_query, "format": "json", "limit": 1},
                headers={"User-Agent": "TravelPlannerApp/1.0"},
                timeout=4,
            )
            response.raise_for_status()
            results = response.json()
            if results:
                return float(results[0]["lat"]), float(results[0]["lon"])
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            logger.warning("Nominatim lookup failed for query %r", normalized_query, exc_info=True)

    return None, None


def get_trip_stops(supabase_client, trip_ids: list[str]) -> list[dict]:
    if not trip_ids:
        return []

    response = (
        supabase_client.table("trip_stops")
        .select("*")
        .in_("trip_id", trip_ids)
        .order("day_num")
        .order("sort_order")
        .order("created_at")
        .execute()
    )
    return response.data or []


def reorder_trip_stops(supabase_client, trip_id: str, positions: list[dict]) -> None:
    for position in positions:
        (
            supabase_client.table("trip_stops")
            .update({
                "day_num": position["day_num"],
                "sort_order": position["sort_order"],
            })
            .eq("id", position["id"])
            .eq("trip_id", trip_id)
            .execute()
        )


def attach_days_and_stops(trips: list[dict], stops: list[dict]) -> list[dict]:
    stops_by_trip_day: dict[tuple[str, int], list[dict]] = {}
    for stop in stops:
        stop["desc"] = stop.get("description") or ""
        key = (str(stop["trip_id"]), int(stop.get("day_num") or 1))
        stops_by_trip_day.setdefault(key, []).append(stop)

    for trip in trips:
        trip_id = str(trip["id"])
        start_value = trip.get("start_date")
        end_value = trip.get("end_date")
        days = []

        if start_value and end_value:
            try:
                start = datetime.strptime(str(start_value)[:10], "%Y-%m-%d").date()
                end = datetime.strptime(str(end_value)[:10], "%Y-%m-%d").date()
                if end >= start:
                    current = start
                    day_num = 1
                    while current <= end and day_num <= 30:
                        days.append({
                            "day_num": day_num,
                            "date": current.isoformat(),
                            "stops": stops_by_trip_day.get((trip_id, day_num), []),
                        })
                        current += timedelta(days=1)
                        day_num += 1
            except ValueError:
                logger.warning("Invalid trip date range for trip %s", trip_id)

        if not days:
            days.append({
                "day_num": 1,
                "date": start_value or "Day 1",
                "stops": stops_by_trip_day.get((trip_id, 1), []),
            })

        trip["days"] = days

    return trips


def create_trip_stop(
    supabase_client,
    trip_id: str,
    payload: dict,
    trip_destination: str = "",
) -> dict | None:
    name = (payload.get("name") or "").strip()
    raw_location = (payload.get("raw_location") or "").strip()
    destination = (payload.get("destination") or trip_destination or "").strip()

    try:
        day_num = max(1, int(payload.get("day_num") or 1))
    except (TypeError, ValueError):
        day_num = 1

    if not name:
        return None

    is_url = raw_location.startswith(("http://", "https://"))
    maps_url = raw_location if is_url else None
    address = None if is_url else (raw_location or None)

    lat, lng = parse_google_maps_coords(raw_location)
    if lat is None or lng is None:
        query = address or " ".join(part for part in (name, destination) if part)
        lat, lng = cached_nominatim_search(query)

    order_response = (
        supabase_client.table("trip_stops")
        .select("sort_order")
        .eq("trip_id", trip_id)
        .eq("day_num", day_num)
        .execute()
    )
    existing_orders = order_response.data or []
    sort_order = max(
        (
            int(stop["sort_order"])
            for stop in existing_orders
            if stop.get("sort_order") is not None
        ),
        default=-1,
    ) + 1

    row = {
        "trip_id": trip_id,
        "day_num": day_num,
        "sort_order": sort_order,
        "name": name,
        "address": address,
        "maps_url": maps_url,
        "description": (payload.get("desc") or "").strip()
        or address
        or ("Google Maps link saved" if maps_url else ""),
        "img": (payload.get("img") or "").strip(),
        "lat": lat,
        "lng": lng,
    }
    response = supabase_client.table("trip_stops").insert(row).execute()
    rows = response.data or []
    if not rows:
        return None

    saved_stop = rows[0]
    saved_stop["desc"] = saved_stop.get("description") or ""
    return saved_stop