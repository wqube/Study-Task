import asyncio
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from time import monotonic
from html.parser import HTMLParser
from urllib.parse import urlencode

import httpx

from b3_moodle.secrets import read_token


class MoodleUnavailableError(Exception):
    pass


class MoodleAccessError(Exception):
    pass


@dataclass(frozen=True)
class MoodleAssignment:
    id: int
    name: str
    description: str | None
    url: str
    due_date: datetime | None
    cutoff_date: datetime | None
    team_submission: bool
    grouping_id: int | None


@dataclass(frozen=True)
class MoodleGroupData:
    id: int
    name: str
    course_id: int


@dataclass(frozen=True)
class MoodleGrouping:
    id: int
    groups: tuple[MoodleGroupData, ...]


def parse_date(value: int) -> datetime | None:
    return datetime.fromtimestamp(value, tz=timezone.utc) if value else None


class MoodleDescription(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        if tag == "br":
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self.hidden:
            self.hidden -= 1
        if tag in {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def description_text(content: str, content_format: int = 1) -> str:
    if content_format in {2, 4}:  # Plain text and Markdown
        return content.strip()
    parser = MoodleDescription()
    parser.feed(content)
    parser.close()
    return re.sub(r"\n{3,}", "\n\n", "".join(parser.parts)).strip()


def numeric_params(name: str, values: list[int]) -> dict[str, int]:
    return {f"{name}[{index}]": value for index, value in enumerate(values)}


def parse_group(payload: dict) -> MoodleGroupData:
    return MoodleGroupData(int(payload["id"]), payload["name"], int(payload["courseid"]))


class MoodleGateway:
    """Adapter GoF. Преобразует REST Moodle в модели чтения StudyTask."""

    def __init__(self, base_url: str, token: str, *, transport=None, timeout: float = 8):
        if not token:
            raise MoodleAccessError
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.transport = transport
        self.deadline = monotonic() + timeout

    async def _call(self, function: str, params: dict):
        remaining = self.deadline - monotonic()
        if remaining <= 0:
            raise MoodleUnavailableError
        try:
            async with asyncio.timeout(remaining), httpx.AsyncClient(
                transport=self.transport, timeout=remaining
            ) as client:
                response = await client.post(
                    f"{self.base_url}/webservice/rest/server.php",
                    data={
                        "wstoken": self.token,
                        "wsfunction": function,
                        "moodlewsrestformat": "json",
                        **params,
                    },
                )
            if response.status_code in {401, 403}:
                raise MoodleAccessError
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, TimeoutError, ValueError):
            raise MoodleUnavailableError from None
        if monotonic() > self.deadline:
            raise MoodleUnavailableError
        if isinstance(payload, dict) and ("exception" in payload or "errorcode" in payload):
            raise MoodleAccessError
        return payload

    async def list_assignments(self, course_id: int) -> list[MoodleAssignment]:
        payload = await self._call("mod_assign_get_assignments", {"courseids[0]": course_id})
        try:
            if any(warning.get("item") == "course" and int(warning.get("itemid", 0)) == course_id
                   for warning in payload.get("warnings", [])):
                raise MoodleAccessError
            return [
                MoodleAssignment(
                    id=int(row["id"]),
                    name=row["name"],
                    description=(description_text(row["intro"], int(row.get("introformat", 1)))
                                 if row.get("intro") is not None else None),
                    url=f"{self.base_url}/mod/assign/view.php?{urlencode({'id': row['cmid']})}",
                    due_date=parse_date(int(row["duedate"])),
                    cutoff_date=parse_date(int(row["cutoffdate"])),
                    team_submission=bool(int(row["teamsubmission"])),
                    grouping_id=int(row["teamsubmissiongroupingid"]) or None,
                )
                for course in payload["courses"]
                if int(course["id"]) == course_id
                for row in course["assignments"]
            ]
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError):
            raise MoodleUnavailableError from None

    async def get_groupings(self, grouping_ids: list[int]) -> list[MoodleGrouping]:
        payload = await self._call(
            "core_group_get_groupings",
            {**numeric_params("groupingids", grouping_ids), "returngroups": 1},
        )
        try:
            return [
                MoodleGrouping(int(row["id"]), tuple(map(parse_group, row.get("groups", []))))
                for row in payload
            ]
        except (KeyError, TypeError, ValueError):
            raise MoodleUnavailableError from None

    async def get_course_groups(self, course_id: int) -> list[MoodleGroupData]:
        payload = await self._call("core_group_get_course_groups", {"courseid": course_id})
        try:
            return list(map(parse_group, payload))
        except (KeyError, TypeError, ValueError):
            raise MoodleUnavailableError from None

    async def get_group_members(self, group_ids: list[int]) -> dict[int, set[int]]:
        if not group_ids:
            return {}
        payload = await self._call("core_group_get_group_members", numeric_params("groupids", group_ids))
        try:
            memberships = {int(row["groupid"]): set(map(int, row["userids"])) for row in payload}
            if memberships.keys() != set(group_ids):
                raise MoodleUnavailableError
            return memberships
        except (KeyError, TypeError, ValueError):
            raise MoodleUnavailableError from None

    async def fetch_assignment(self, course_id: int, assignment_id: int) -> MoodleAssignment:
        assignments = await self.list_assignments(course_id)
        for assignment in assignments:
            if assignment.id == assignment_id:
                return assignment
        raise MoodleAccessError

    async def eligible_memberships(
        self, course_id: int, grouping_id: int | None
    ) -> list[tuple[MoodleGroupData, set[int]]]:
        if grouping_id:
            groupings = await self.get_groupings([grouping_id])
            if len(groupings) != 1 or groupings[0].id != grouping_id:
                raise MoodleAccessError
            groups = list(groupings[0].groups)
        else:
            groups = await self.get_course_groups(course_id)
        if any(group.course_id != course_id for group in groups):
            raise MoodleAccessError
        members = await self.get_group_members([group.id for group in groups])
        return [(group, members[group.id]) for group in groups]


def gateway_for(connection) -> MoodleGateway:
    return MoodleGateway(connection.base_url, read_token(connection.ws_token_secret_ref))
