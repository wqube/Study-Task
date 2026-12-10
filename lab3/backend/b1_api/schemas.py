from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Code = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]
Url = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, max_length=4000)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProjectIn(Input):
    moodleAssignmentId: Annotated[int, Field(gt=0)]
    courseId: UUID | None = None
    teamName: Title | None = None
    teamId: UUID | None = None


class ReviewIn(Input):
    revision: int


class RequirementIn(Input):
    text: Body
    code: Code


class TextIn(Input):
    text: Body


class TaskIn(Input):
    title: Title
    description: Description = ""
    assigneeId: UUID | None = None
    dueAt: AwareDatetime | None = None
    parentId: UUID | None = None


class TaskUpdate(Input):
    version: int
    resultUrl: Url | None = None
    title: Title | None = None
    description: Description | None = None
    status: Literal["todo", "doing", "done"] | None = None
    assigneeId: UUID | None = None
    dueAt: AwareDatetime | None = None

    @model_validator(mode="after")
    def disallow_null_fields(self):
        for name in {"title", "description", "status"} & self.model_fields_set:
            if getattr(self, name) is None:
                raise ValueError(f"{name} не может быть null")
        return self


class LinkIn(Input):
    url: Url


class CommentIn(Input):
    body: Body


class InvitationIn(Input):
    expiresAt: AwareDatetime


class TokenIn(Input):
    token: Annotated[str, StringConstraints(min_length=1, max_length=200)]
