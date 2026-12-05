"""Authenticated preview admission for directory organization."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Request
from pydantic import Field, NonNegativeInt, PositiveInt, StringConstraints, model_validator

from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import Body, ReceiptView
from admin.routes_base import get_admin_user
from api.responses import ApiResponse

router = APIRouter(prefix="/api/media", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)])

Identifier = Annotated[str, StringConstraints(min_length=1, max_length=256)]
CloudId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,128}$")]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]
Mode = Literal["none", "move", "copy"]
IdentityList = Annotated[list[Identifier], Field(min_length=1, max_length=5_000)]


class OrganizationSelection(Body):
    match_ids: IdentityList | None = None
    group_keys: IdentityList | None = None
    filter: dict | None = None
    organization_revision: NonNegativeInt | None = None

    @model_validator(mode="after")
    def one_method(self):
        if sum(value is not None for value in (self.match_ids, self.group_keys, self.filter)) != 1:
            raise ValueError("Exactly one organization selection method is required")
        return self


class OrganizationNaming(Body):
    config_revision: PositiveInt | None = None
    rule_ids: Annotated[list[Identifier], Field(max_length=200)] | None = None


class OrganizationPreview(Body):
    analysis_id: Identifier
    analysis_revision: PositiveInt
    selection: OrganizationSelection | None = None
    selected_match_ids: IdentityList | None = None
    target_root_id: CloudId
    operation_mode: Mode | None = None
    move: bool | None = None
    rename: bool = False
    naming: OrganizationNaming = Field(default_factory=OrganizationNaming)
    task_timeout_seconds: PositiveInt | None = None

    @model_validator(mode="after")
    def validate_compatibility(self):
        if self.selection is None and self.selected_match_ids is None:
            raise ValueError("An organization selection is required")
        if self.selection is not None and self.selected_match_ids is not None:
            if self.selection.match_ids is None or set(self.selection.match_ids) != set(self.selected_match_ids):
                raise ValueError("Legacy and current match selection disagree")
        if self.move is not None and self.operation_mode is not None and self.operation_mode != ("move" if self.move else "none"):
            raise ValueError("Legacy move and current operation mode disagree")
        return self

    def normalized(self) -> dict:
        result = self.model_dump(exclude={"selected_match_ids", "move"}, exclude_none=True)
        selection = result.get("selection") or {"match_ids": self.selected_match_ids}
        for key in ("match_ids", "group_keys"):
            if key in selection:
                selection[key] = sorted(set(selection[key]))
        result["selection"] = selection
        if self.move is not None and self.operation_mode is None:
            result["operation_mode"] = "move" if self.move else "none"
        return result


@router.post("/organization-plans", response_model=ApiResponse[ReceiptView], status_code=202)
async def preview_organization(request: Request, body: OrganizationPreview, key: IdempotencyKey, user: str = Depends(get_admin_user)):
    commands = get_ready_runtime(request).organization_commands
    status, data = await commands.create(request_context(request, user), key, body.normalized())
    return media_response(ReceiptView.model_validate(data), status)
