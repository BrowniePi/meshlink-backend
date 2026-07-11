"""Event catalogue: the list the app's event-selection screen offers.

There is no events table — an event exists as soon as a ticket names its
event_id (tickets/store.py). This endpoint is the organiser-curated list of
*joinable* events, seeded from the environment so a deployment can change it
without a code push:

    MESHLINK_EVENTS="meshlink-demo=MeshLink Demo,summerfest-2026=Summerfest 2026"

Read per request (same rule as config.get_settings) so tests can override it
per-test. Unset, it falls back to the single demo event the app and node
default to (MESHLINK_EVENT_ID=meshlink-demo).
"""
import os

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/events", tags=["events"])

DEFAULT_EVENTS = "meshlink-demo=MeshLink Demo"


class Event(BaseModel):
    event_id: str
    name: str


class EventsResponse(BaseModel):
    events: list[Event]


def parse_events(text: str) -> list[Event]:
    """Parse "id=Name,id2=Name2" (same shape as the node's zone table env).

    A bare id (no "=") is its own display name; empty entries are skipped.
    """
    events = []
    for entry in text.split(","):
        entry = entry.strip()
        if not entry:
            continue
        event_id, _, name = entry.partition("=")
        events.append(Event(event_id=event_id.strip(),
                            name=name.strip() or event_id.strip()))
    return events


@router.get("", response_model=EventsResponse)
def list_events() -> EventsResponse:
    return EventsResponse(
        events=parse_events(os.environ.get("MESHLINK_EVENTS", DEFAULT_EVENTS))
    )
