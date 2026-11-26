"""Provider boundary for Cloud-authorized direct live video."""

from __future__ import annotations

from dataclasses import dataclass, field
import time
from typing import TYPE_CHECKING, Callable, Protocol
from urllib.parse import urlsplit
from uuid import UUID

if TYPE_CHECKING:
    from .video import Frame


@dataclass(frozen=True)
class LiveSessionTicket:
    session_id: str
    signaling_url: str
    access_token: str = field(repr=False)
    expires_at: int


@dataclass(frozen=True)
class LiveSessionGrant:
    """Verified session and camera scope returned by the Cloud adapter."""

    session_id: str
    device_id: str
    camera_id: str
    expires_at: int


class LivePeer(Protocol):
    def close(self) -> None:
        """Stop publishing media for this peer and free its resources."""


class WebRtcProvider(Protocol):
    def open_session(
        self,
        ticket: LiveSessionTicket,
        latest_frame: Callable[[], Frame | None],
    ) -> LivePeer:
        """Connect signaling and request frames for the authorized peer."""


class LiveService:
    def __init__(
        self,
        *,
        device_id: str,
        camera_id: str,
        latest_frame: Callable[[], Frame | None],
        authorize: Callable[[LiveSessionTicket], LiveSessionGrant],
        provider: WebRtcProvider,
    ) -> None:
        self.device_id = UUID(device_id)
        self.camera_id = UUID(camera_id)
        self.latest_frame = latest_frame
        self.authorize = authorize
        self.provider = provider

    def open_session(self, ticket: LiveSessionTicket) -> LivePeer:
        session_id = UUID(ticket.session_id)
        signaling = urlsplit(ticket.signaling_url)
        if signaling.scheme not in {"https", "wss"} or not signaling.hostname:
            raise ValueError("Live signaling requires an HTTPS or WSS endpoint")
        if signaling.username is not None or signaling.password is not None:
            raise ValueError("Live signaling URLs cannot contain user credentials")
        if not ticket.access_token or _epoch_ms() >= ticket.expires_at:
            raise PermissionError("Live session ticket is missing credentials or expired")

        grant = self.authorize(ticket)
        expires_at = min(ticket.expires_at, grant.expires_at)
        if (
            UUID(grant.session_id) != session_id
            or UUID(grant.device_id) != self.device_id
            or UUID(grant.camera_id) != self.camera_id
            or _epoch_ms() >= expires_at
        ):
            raise PermissionError("Live session is expired or scoped to another camera")

        def authorized_frame() -> Frame | None:
            return self.latest_frame() if _epoch_ms() < expires_at else None

        return self.provider.open_session(ticket, authorized_frame)


def _epoch_ms() -> int:
    return time.time_ns() // 1_000_000
