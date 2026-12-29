from services.profile_service import get_user_client
from uuid import UUID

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
        print(f"[trips_service] get_user_trips error: {exc}")
        return []


# Create a new trip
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
            print(f"[trips_service] trip_members insert warning: {exc}")
    return created

# Get a trip by its ID
def get_trip_by_id(supabase_client, trip_id: str):
    try:
        UUID(trip_id)
    except ValueError:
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