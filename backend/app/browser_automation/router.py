"""Authenticated API for isolated, read-only browser tasks."""
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator

from app.auth.dependencies import get_current_user
from app.browser_automation.service import BrowserAccessError, run_browser_task
from app.config import get_settings

router = APIRouter(prefix="/browser", tags=["Browser Automation"])
CurrentUser = Annotated[dict, Depends(get_current_user)]
settings = get_settings()


def _require_founder(current_user: dict) -> None:
    if current_user.get("user_id") != settings.founder_user_id:
        raise HTTPException(status_code=403, detail="Browser automation is currently restricted to the founder account.")


class BrowserStep(BaseModel):
    type: Literal["click_link", "extract", "wait", "scroll"]
    selector: str | None = Field(default=None, max_length=300)
    ms: int | None = Field(default=None, ge=0, le=3000)

    @model_validator(mode="after")
    def validate_action(self) -> "BrowserStep":
        if self.type == "click_link" and not self.selector:
            raise ValueError("click_link requires a CSS selector")
        if self.type == "wait" and self.ms is None:
            raise ValueError("wait requires ms")
        if self.type != "wait" and self.ms is not None:
            raise ValueError("ms is only valid for wait")
        return self


class BrowserRunRequest(BaseModel):
    url: str = Field(min_length=9, max_length=2048)
    allowed_domains: list[str] = Field(default_factory=list, max_length=9)
    steps: list[BrowserStep] = Field(default_factory=list, max_length=10)


@router.post("/run")
async def run_browser(body: BrowserRunRequest, current_user: CurrentUser) -> dict:
    _require_founder(current_user)
    try:
        return await run_browser_task(
            body.url,
            body.allowed_domains,
            [step.model_dump(exclude_none=True) for step in body.steps],
        )
    except BrowserAccessError as exc:
        message = str(exc)
        if "rate-limited" in message:
            raise HTTPException(status_code=429, detail=message, headers={"Retry-After": "20"}) from exc
        status_code = 503 if "not configured" in message or "unavailable" in message else 422
        raise HTTPException(status_code=status_code, detail=message) from exc
