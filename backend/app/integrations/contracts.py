"""Contracts for Google Workspace and MCP integrations."""
import re
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, HttpUrl, model_validator

from app.integrations.mcp_provider_adapters import (
    normalize_custom_mcp_headers,
    validate_mcp_provider_auth,
)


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
    auth_mode: Literal["none", "bearer", "oauth", "custom_headers"] = "bearer"
    bearer_token: str | None = Field(default=None, max_length=10000)
    custom_headers: dict[str, str] | None = None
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
            or self.custom_headers
        ):
            raise ValueError("Public MCP mode cannot include credentials.")
        if self.auth_mode == "bearer" and (
            self.oauth_client_id or self.oauth_client_secret or self.oauth_issuer or self.oauth_scopes
        ):
            raise ValueError("OAuth credentials require auth_mode='oauth'.")
        if self.auth_mode == "oauth" and self.bearer_token:
            raise ValueError("Bearer credentials cannot be combined with OAuth.")
        if self.auth_mode == "custom_headers":
            if self.bearer_token or self.oauth_client_id or self.oauth_client_secret or self.oauth_issuer or self.oauth_scopes:
                raise ValueError("Custom-header-only authentication cannot be combined with Bearer or OAuth credentials.")
            self.custom_headers = normalize_custom_mcp_headers(self.custom_headers)
        elif self.auth_mode in {"bearer", "oauth"} and self.custom_headers:
            self.custom_headers = normalize_custom_mcp_headers(
                self.custom_headers,
                block_authorization=True,
            )
        elif self.custom_headers:
            raise ValueError("Public MCP mode cannot include custom authentication headers.")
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
                raise ValueError(
                    "OAuth scopes must be unique, valid space-separated scope tokens."
                )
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
        validate_mcp_provider_auth(
            endpoint=str(self.endpoint),
            auth_mode=self.auth_mode,
            oauth_client_id=self.oauth_client_id,
            oauth_client_secret=self.oauth_client_secret,
            oauth_issuer=self.oauth_issuer,
            oauth_token_endpoint_auth_method=self.oauth_token_endpoint_auth_method,
        )
        return self


class McpResourceRead(BaseModel):
    uri: str = Field(min_length=1, max_length=4000)


class McpPromptGet(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    arguments: dict[str, str] = Field(default_factory=dict, max_length=64)

    @model_validator(mode="after")
    def validate_argument_sizes(self):
        if any(len(key) > 255 or len(value) > 4000 for key, value in self.arguments.items()):
            raise ValueError("MCP prompt arguments exceed the supported limits.")
        return self


class McpToolCall(BaseModel):
    tool_name:str=Field(min_length=1,max_length=255)
    arguments:dict=Field(default_factory=dict)
    confirmed:bool=False
