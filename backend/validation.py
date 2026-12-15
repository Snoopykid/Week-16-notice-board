import re
from datetime import UTC, datetime
from uuid import UUID


class ApiError(Exception):
    def __init__(self, http_status, code, message, **details):
        super().__init__(message)
        self.status = http_status
        self.code = code
        self.details = details


def invalid(**fields):
    return ApiError(422, "VALIDATION_ERROR", "입력값을 확인해 주세요.", fields=fields)


def uuid_value(value):
    if isinstance(value, str):
        try:
            return UUID(value)
        except ValueError:
            pass
    raise ValueError("올바른 UUID가 필요합니다.")


def check_fields(data, validators, required=()):
    if not isinstance(data, dict):
        raise invalid(body="JSON 객체가 필요합니다.")
    errors = {name: "알 수 없는 필드입니다." for name in data.keys() - validators.keys()}
    errors.update({name: "필수 필드입니다." for name in required if name not in data})
    result = {}
    for name, validate in validators.items():
        if name in data:
            try:
                result[name] = validate(data[name])
            except ValueError as error:
                errors[name] = str(error)
    if errors:
        raise invalid(**errors)
    return result


def string(maximum, *, required=False):
    def validate(value):
        if not isinstance(value, str) or len(value) > maximum:
            raise ValueError(f"{maximum:,}자 이하의 문자열이 필요합니다.")
        if required and not value.strip():
            raise ValueError("공백이 아닌 내용을 입력해 주세요.")
        try:
            value.encode("utf-8")
        except UnicodeError:
            raise ValueError("올바른 유니코드 문자열이 필요합니다.") from None
        if "\x00" in value:
            raise ValueError("NUL 문자를 사용할 수 없습니다.")
        return value
    return validate


def tags(value):
    if not isinstance(value, list) or len(value) > 20:
        raise ValueError("최대 20개 태그를 배열로 입력해 주세요.")
    validate_tag = string(40, required=True)
    result = [validate_tag(tag) for tag in value]
    if len(set(result)) != len(result):
        raise ValueError("같은 태그를 두 번 입력할 수 없습니다.")
    return result


def positive_version(value):
    if type(value) is not int or value < 1:
        raise ValueError("양의 정수 버전이 필요합니다.")
    return value


def require_version(row, version):
    if row["version"] != version:
        raise ApiError(409, "VERSION_CONFLICT", "다른 변경 사항이 먼저 저장되었습니다.",
                       current_version=row["version"])


def require_confirmation(value):
    if value is not True:
        raise ValueError("삭제를 확인해 주세요.")
    return value


RFC3339 = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]+)?(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def timestamp(value):
    if isinstance(value, str) and RFC3339.fullmatch(value):
        try:
            return datetime.fromisoformat(value.upper()).astimezone(UTC)
        except (ValueError, OverflowError):
            pass
    raise ValueError("시간대 오프셋이 있는 RFC 3339 시각이 필요합니다.")


def minute_timestamp(value):
    parsed = timestamp(value)
    fraction = re.search(r"\.([0-9]+)", value)
    if parsed.second or (fraction and fraction[1].strip("0")):
        raise ValueError("초와 소수 초가 0인 분 단위 시각이 필요합니다.")
    return parsed


def local_minute(value, *, end=False):
    if end and value == "24:00":
        return 1440
    if not isinstance(value, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):(?:00|15|30|45)", value):
        raise ValueError("15분 경계의 HH:MM 시각이 필요합니다.")
    hour, minute = map(int, value.split(":"))
    return hour * 60 + minute


def windows(value):
    if not isinstance(value, list):
        raise ValueError("활동 시간 구간을 배열로 입력해 주세요.")
    result = []
    for entry in value:
        if not isinstance(entry, dict) or entry.keys() != {"weekday", "start", "end"}:
            raise ValueError("각 구간에 weekday, start, end가 필요합니다.")
        day = entry["weekday"]
        if type(day) is not int or not 1 <= day <= 7:
            raise ValueError("요일은 월요일 1부터 일요일 7까지입니다.")
        start = local_minute(entry["start"])
        end = local_minute(entry["end"], end=True)
        if start >= end:
            raise ValueError("구간 종료는 시작보다 늦어야 합니다.")
        result.append((day, start, end))
    result.sort()
    for previous, current in zip(result, result[1:]):
        if previous[0] == current[0] and previous[2] > current[1]:
            raise ValueError("같은 요일의 활동 시간 구간은 겹칠 수 없습니다.")
    return result


def seoul_timezone(value):
    if value != "Asia/Seoul":
        raise ValueError("Asia/Seoul 시간대를 사용해 주세요.")
    return value


def appointment_kind(value):
    if value != "appointment":
        raise ValueError("일반 약속만 생성할 수 있습니다.")
    return value


def pagination(query):
    def number(name, default):
        raw = query.get(name, default)
        if not re.fullmatch(r"-?[0-9]+", raw):
            raise ApiError(400, "INVALID_QUERY", "페이지 값을 정수로 입력해 주세요.")
        try:
            return int(raw)
        except ValueError:
            raise invalid(**{name: "정수 범위를 초과했습니다."}) from None

    limit = number("limit", "50")
    offset = number("offset", "0")
    if not 1 <= limit <= 100:
        raise invalid(limit="1부터 100 사이의 값이 필요합니다.")
    if not 0 <= offset <= 2**63 - 1:
        raise invalid(offset="0 이상이며 정수 범위 내여야 합니다.")
    return limit, offset


def event_query(query):
    try:
        start = timestamp(query["from"])
        end = timestamp(query["to"])
        goal_id = UUID(query["goal_id"]) if "goal_id" in query else None
    except (KeyError, ValueError):
        raise ApiError(400, "INVALID_QUERY", "조회 기간과 목표 ID를 확인해 주세요.") from None
    check_event_query_range(start, end)
    return start, end, goal_id


def check_event_query_range(start, end):
    if start >= end or (end - start).total_seconds() > 366 * 86400:
        raise invalid(to="조회 종료는 시작보다 늦고 기간은 최대 366일이어야 합니다.")


GOAL_FIELDS = {
    "title": string(200, required=True), "body": string(50000),
    "tags": tags, "due_at": minute_timestamp,
}
EVENT_FIELDS = {
    "title": string(200, required=True), "memo": string(20000),
    "starts_at": minute_timestamp, "ends_at": minute_timestamp,
}
AVAILABILITY_FIELDS = {"timezone": seoul_timezone, "windows": windows}
NOTE_BODY = string(20000, required=True)
