"""Pydantic schemas for Meta WhatsApp Cloud API webhook payloads."""

from pydantic import BaseModel, ConfigDict, Field


class WhatsAppText(BaseModel):
    """Text body of an incoming WhatsApp message."""

    model_config = ConfigDict(extra="allow")

    body: str


class WhatsAppMessage(BaseModel):
    """Incoming WhatsApp message object."""

    model_config = ConfigDict(extra="allow")

    id: str
    from_: str = Field(..., alias="from")
    timestamp: str | None = None
    type: str
    text: WhatsAppText | None = None


class WhatsAppContactProfile(BaseModel):
    """Sender profile metadata."""

    model_config = ConfigDict(extra="allow")

    name: str | None = None


class WhatsAppContact(BaseModel):
    """Contact entry in webhook value."""

    model_config = ConfigDict(extra="allow")

    wa_id: str
    profile: WhatsAppContactProfile | None = None


class WhatsAppStatus(BaseModel):
    """Outbound message delivery/read status update."""

    model_config = ConfigDict(extra="allow")

    id: str
    status: str
    recipient_id: str | None = None
    timestamp: str | None = None


class WebhookValue(BaseModel):
    """Value payload inside a WhatsApp webhook change."""

    model_config = ConfigDict(extra="allow")

    messaging_product: str | None = None
    messages: list[WhatsAppMessage] = Field(default_factory=list)
    statuses: list[WhatsAppStatus] = Field(default_factory=list)
    contacts: list[WhatsAppContact] = Field(default_factory=list)


class WebhookChange(BaseModel):
    """Change entry inside a webhook entry."""

    model_config = ConfigDict(extra="allow")

    field: str
    value: WebhookValue


class WebhookEntry(BaseModel):
    """Entry inside a Meta webhook payload."""

    model_config = ConfigDict(extra="allow")

    id: str
    changes: list[WebhookChange] = Field(default_factory=list)


class WebhookPayload(BaseModel):
    """Top-level Meta WhatsApp Cloud API webhook event payload."""

    model_config = ConfigDict(extra="allow")

    object: str
    entry: list[WebhookEntry] = Field(default_factory=list)
