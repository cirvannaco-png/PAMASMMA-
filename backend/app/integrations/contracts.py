"""Contracts for Google Workspace and MCP integrations."""
import re
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, HttpUrl, model_validator


class IntegrationProvider(StrEnum):
    GOOGLE="google"
    MCP="mcp"


class GoogleService(StrEnum):
    GMAIL="gmail"
    DRIVE="drive"


class GoogleSendEmail(BaseModel):
    to:list[str]=Field(min_length=1,max_length=50)
    subject:str=Field(min_length=1,max_length=998)
    body:str=Field(min_length=1,max_length=1_000_000)
    cc:list[str]=Field(default_factory=list,max_length=50)
    bcc:list[str]=Field(default_factory=list,max_length=50)
    confirm_send:bool=False


class DriveUpload(BaseModel):
    name:str=Field(min_length=1,max_length=255)
    mime_type:str=Field(default="application/octet-stream",max_length=255)
    content_base64:str=Field(min_length=1,max_length=25_000_000)
    parent_id:str|None=Field(default=None,max_length=255)


class McpConnectorCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    endpoint: HttpUrl
    auth_mode: Literal["none", "bearer", "oauth"] = "bearer"
    bearer_token: str | None = Field(default=None, max_length=10000)
    oauth_client_id: str | None = Field(default=None, min_length=1, max_length=2000)
    oauth_client_secret: str | None = Field(default=None, max_length=10000)
    oauth_issuer: str | None = Field(default=None, min_length=1, max_length=2000)
    oauth_scopes: str | None = Field(default=None, max_length=2000)
    oauth_token_endpoint_auth_method: Literal[
        "none", "client_secret_post", "client_secret_basic"
    ] = "client_secret_post"
    enabled: bool = True

    @model_validator(mode="after")
    def validate_auth_mode(self):
        if self.auth_mode == "none" and (
            self.bearer_token
            or self.oauth_client_id
            or self.oauth_client_secret
            or self.oauth_issuer
            or self.oauth_scopes
        ):
            raise ValueError("Public MCP mode cannot include credentials or OAuth scopes.")
        if self.auth_mode == "bearer" and (
            self.oauth_client_id
            or self.oauth_client_secret
            or self.oauth_issuer
            or self.oauth_scopes
        ):
            raise ValueError("OAuth client credentials and scopes require auth_mode='oauth'.")
        if self.auth_mode == "oauth" and self.bearer_token:
            raise ValueError("Bearer token and OAuth authentication cannot be combined.")
        if self.oauth_scopes is not None:
            scope_tokens = self.oauth_scopes.split()
            if (
                not scope_tokens
                or len(scope_tokens) > 64
                or len(scope_tokens) != len(set(scope_tokens))
                or any(
                    not re.fullmatch(r"[\x21\x23-\x5B\x5D-\x7E]{1,128}", token)
                    for token in scope_tokens
                )
            ):
                raise ValueError("OAuth scopes must be unique, valid space-separated scope tokens.")
            self.oauth_scopes = " ".join(scope_tokens)
        if self.oauth_client_secret and not self.oauth_client_id:
            raise ValueError("An OAuth client secret requires an OAuth client ID.")
        if (
            self.oauth_token_endpoint_auth_method != "none"
            and self.oauth_client_id
            and not self.oauth_client_secret
        ):
            raise ValueError("This OAuth token authentication method requires a client secret.")
        if self.oauth_issuer and not self.oauth_client_id:
            raise ValueError("An OAuth issuer requires a pre-registered OAuth client ID.")
        if self.oauth_client_id and not self.oauth_issuer:
            raise ValueError(
                "Pre-registered OAuth clients require the exact authorization-server issuer."
            )
        if self.endpoint.host == "mcp.hubspot.com":
            if self.auth_mode != "oauth":
                raise ValueError("HubSpot remote MCP requires OAuth authentication.")
            if not self.oauth_client_id or not self.oauth_client_secret:
                raise ValueError(
                    "HubSpot requires a pre-registered MCP connector client ID and secret."
                )
            if self.oauth_issuer != "https://mcp.hubspot.com":
                raise ValueError(
                    "HubSpot's OAuth issuer must be exactly https://mcp.hubspot.com."
                )
            if self.oauth_token_endpoint_auth_method != "client_secret_post":
                raise ValueError(
                    "HubSpot requires client_secret_post token endpoint authentication."
                )
        return self


class McpToolCall(BaseModel):
    tool_name:str=Field(min_length=1,max_length=255)
    arguments:dict=Field(default_factory=dict)
    confirmed:bool=False
