"""HTTP client for the People service (the system that owns vacation balances).

Every outcome of a call falls into one of three groups, and the worker treats
each one differently:

- PeopleUnavailableError:   temporary, or we can't tell what happened. Retry.
- PeopleConfigurationError: OUR side is wrong (URL, token, contract). Retry too,
  so jobs heal by themselves once it's fixed, but log it as an error: somebody
  has to act.
- PeoplePermanentError:     People understood the request and said no. Retrying
  can't help; the job is marked failed for an operator.

Retrying after an unknown outcome is safe only because every attempt of a job
carries the same Idempotency-Key and People deduplicates on it.

The contract below is an ASSUMPTION (documented in docs/PEOPLE_INTEGRATION.md),
implemented by people_mock.py. Check it against the real People API.
"""

import asyncio

import httpx

# Error codes in a 4xx body that mean "a business rule said no".
BUSINESS_REJECTION_CODES = frozenset(
    {"insufficient_balance", "employee_not_found", "already_deducted", "idempotency_conflict"}
)
_TEMPORARY_STATUSES = frozenset({408, 425, 429})
# Without a known code, only these mean that People refused the data itself.
_REJECTION_STATUSES = frozenset({409, 422})


class PeopleError(Exception):
    """`code` is stable and machine-readable. The message is safe to store and
    log: it never contains a response body (may hold personal data) or a token."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class PeopleUnavailableError(PeopleError):
    pass


class PeopleConfigurationError(PeopleError):
    pass


class PeoplePermanentError(PeopleError):
    pass


class PeopleClient:
    def __init__(
        self,
        base_url: str,
        token: str | None = None,
        timeout: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,  # injected by tests
    ):
        self._url = f"{base_url.rstrip('/')}/deductions"
        self._token = token
        self._timeout = timeout
        self._transport = transport

    def deduct_days(
        self, employee_id: int, vacation_request_id: int, days: int, idempotency_key: str
    ) -> None:
        """Returns only if People confirmed this exact deduction; raises PeopleError otherwise."""
        payload = {
            "employee_id": employee_id,
            "vacation_request_id": vacation_request_id,
            "days": days,
        }
        headers = {"Idempotency-Key": idempotency_key}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"

        try:
            response = asyncio.run(self._post(payload, headers))
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise PeopleUnavailableError("timeout", "People did not answer in time") from exc
        except (httpx.InvalidURL, httpx.UnsupportedProtocol) as exc:
            raise PeopleConfigurationError("invalid_url", "PEOPLE_API_URL is not usable") from exc
        except httpx.RequestError as exc:  # every other network/protocol/decoding failure
            raise PeopleUnavailableError(
                "connection_error", f"Connection to People failed ({type(exc).__name__})"
            ) from exc

        _check_response(response, payload)

    async def _post(self, payload: dict[str, int], headers: dict[str, str]) -> httpx.Response:
        # httpx timeouts apply to each connect/read separately, so a server that
        # drips one byte at a time never trips them. asyncio.timeout is a deadline
        # for the WHOLE call, which is what the worker's lease has to outlive.
        async with asyncio.timeout(self._timeout):
            async with httpx.AsyncClient(
                transport=self._transport, timeout=self._timeout, follow_redirects=False
            ) as client:
                return await client.post(self._url, json=payload, headers=headers)


def _json_object(response: httpx.Response) -> dict:
    try:
        body = response.json()
    except ValueError:  # empty, truncated, HTML, or not even text
        return {}
    return body if isinstance(body, dict) else {}


def _error_code(response: httpx.Response) -> str | None:
    """Reads {"code": ...} or FastAPI's {"detail": {"code": ...}}."""
    body = _json_object(response)
    detail = body.get("detail")
    code = body.get("code") or (detail.get("code") if isinstance(detail, dict) else None)
    return code if isinstance(code, str) else None


def _check_response(response: httpx.Response, sent: dict[str, int]) -> None:
    status = response.status_code

    if 200 <= status < 300:
        # "200 OK" alone proves nothing: a proxy or a login page can return it too.
        body = _json_object(response)
        if any(body.get(field) != value for field, value in sent.items()):
            raise PeopleUnavailableError(
                "unconfirmed_response", f"People answered HTTP {status} without confirming the deduction"
            )
        return

    if status >= 500 or status in _TEMPORARY_STATUSES:
        raise PeopleUnavailableError(f"http_{status}", f"People is temporarily unavailable (HTTP {status})")

    if 400 <= status < 500:
        code = _error_code(response)
        if code in BUSINESS_REJECTION_CODES:
            raise PeoplePermanentError(code, f"People rejected the deduction: {code}")
        if status in _REJECTION_STATUSES:
            raise PeoplePermanentError(
                f"rejected_http_{status}", f"People rejected the deduction (HTTP {status}, no known code)"
            )

    # Redirects, 401/403 (token), 404/405 (wrong URL), 400/415 (contract mismatch)...
    raise PeopleConfigurationError(
        f"http_{status}", f"People integration is misconfigured (HTTP {status})"
    )
