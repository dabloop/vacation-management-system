"""PeopleClient: every HTTP outcome must map to retry / configuration / rejection."""

import asyncio
import json
import time

import httpx
import pytest

from app.people_client import (
    PeopleClient,
    PeopleConfigurationError,
    PeoplePermanentError,
    PeopleUnavailableError,
)

JOB = {"employee_id": 7, "vacation_request_id": 42, "days": 3, "idempotency_key": "key-1"}
CONFIRMATION = {"employee_id": 7, "vacation_request_id": 42, "days": 3}


def _client(handler, **kwargs) -> PeopleClient:
    return PeopleClient("https://people.test/", transport=httpx.MockTransport(handler), **kwargs)


def _responding(status: int, **kwargs) -> PeopleClient:
    return _client(lambda _request: httpx.Response(status, **kwargs))


def test_sends_payload_idempotency_key_and_bearer_token():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=CONFIRMATION)

    _client(handler, token="s3cret").deduct_days(**JOB)
    (request,) = seen
    assert str(request.url) == "https://people.test/deductions"
    assert request.headers["Idempotency-Key"] == "key-1"
    assert request.headers["Authorization"] == "Bearer s3cret"
    assert json.loads(request.content) == CONFIRMATION


def test_no_authorization_header_without_a_token():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=CONFIRMATION)

    _client(handler).deduct_days(**JOB)
    assert "Authorization" not in seen[0].headers


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError,
        httpx.ConnectTimeout,
        httpx.ReadTimeout,
        httpx.ReadError,
        httpx.WriteError,
        httpx.RemoteProtocolError,
        httpx.ProxyError,
        httpx.DecodingError,
    ],
)
def test_transport_errors_are_retryable(error):
    def handler(request):
        raise error("boom", request=request)

    with pytest.raises(PeopleUnavailableError) as exc:
        _client(handler).deduct_days(**JOB)
    assert exc.value.code in {"connection_error", "timeout"}


@pytest.mark.parametrize("status", [408, 425, 429, 500, 502, 503, 504])
def test_temporary_http_errors_are_retryable(status):
    with pytest.raises(PeopleUnavailableError) as exc:
        _responding(status).deduct_days(**JOB)
    assert exc.value.code == f"http_{status}"


@pytest.mark.parametrize("status", [301, 302, 307, 308, 400, 401, 403, 404, 405, 415])
def test_configuration_errors_are_not_business_rejections(status):
    client = _responding(status, headers={"Location": "https://elsewhere.test/"})
    with pytest.raises(PeopleConfigurationError) as exc:
        client.deduct_days(**JOB)
    assert exc.value.code == f"http_{status}"


def test_redirects_are_never_followed():
    """Following one could send the token and the deduction to another host."""
    hosts = []

    def handler(request):
        hosts.append(request.url.host)
        return httpx.Response(307, headers={"Location": "https://evil.test/deductions"})

    with pytest.raises(PeopleConfigurationError):
        _client(handler, token="s3cret").deduct_days(**JOB)
    assert hosts == ["people.test"]


@pytest.mark.parametrize(
    "status, body, code",
    [
        (409, {"detail": {"code": "insufficient_balance", "message": "x"}}, "insufficient_balance"),
        (422, {"code": "insufficient_balance"}, "insufficient_balance"),
        (404, {"code": "employee_not_found"}, "employee_not_found"),
        (409, {"detail": {"code": "idempotency_conflict"}}, "idempotency_conflict"),
        (409, {"detail": "free text"}, "rejected_http_409"),
        (422, None, "rejected_http_422"),
    ],
)
def test_business_rejections_are_permanent_with_a_code(status, body, code):
    with pytest.raises(PeoplePermanentError) as exc:
        _responding(status, json=body).deduct_days(**JOB)
    assert exc.value.code == code


def test_a_business_code_on_a_server_error_stays_retryable():
    with pytest.raises(PeopleUnavailableError):
        _responding(503, json={"code": "insufficient_balance"}).deduct_days(**JOB)


@pytest.mark.parametrize(
    "response",
    [
        {"content": b""},
        {"content": b"<html>login</html>"},
        {"content": b'{"employee_id": 7, "vaca'},
        {"content": b"\xff\xfe\x00"},
        {"json": {"status": "accepted"}},
        {"json": [CONFIRMATION]},
        {"json": {**CONFIRMATION, "days": 2}},
        {"json": {**CONFIRMATION, "employee_id": 8}},
    ],
)
@pytest.mark.parametrize("status", [200, 202, 204])
def test_2xx_without_matching_confirmation_is_not_success(status, response):
    with pytest.raises(PeopleUnavailableError) as exc:
        _responding(status, **response).deduct_days(**JOB)
    assert exc.value.code == "unconfirmed_response"


def test_total_deadline_covers_a_server_that_drips_bytes():
    """httpx timeouts are per read; a slow drip would never trip them."""

    class Drip(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(100):
                await asyncio.sleep(0.05)
                yield b" "

    client = _client(lambda _r: httpx.Response(200, stream=Drip()), timeout=0.2)
    started = time.monotonic()
    with pytest.raises(PeopleUnavailableError) as exc:
        client.deduct_days(**JOB)
    assert exc.value.code == "timeout"
    assert time.monotonic() - started < 2


def test_error_messages_do_not_leak_response_bodies_or_tokens():
    client = _client(
        lambda _r: httpx.Response(409, json={"detail": "Eve Employee, salary 100"}), token="s3cret"
    )
    with pytest.raises(PeoplePermanentError) as exc:
        client.deduct_days(**JOB)
    assert "Eve" not in str(exc.value) and "s3cret" not in str(exc.value)
