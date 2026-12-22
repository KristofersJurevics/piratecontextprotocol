"""The public report ID, private receipt and operator session have distinct authority."""

from starlette.testclient import TestClient

from pcp.moderation import REVIEW, reference
from pcp.reports import LIFETIME, PUBLIC, app

HOST = "https://node.example"
PUBLIC_HEADERS = {"Origin": HOST, "X-PCP-Report": "1"}
REVIEW_HEADERS = {"X-PCP-Internal": "review"}
REPORT = {"action": "submit", "kind": "spam", "details": "Example report", "location": "note.1"}
REF = reference("W")


def test_report_review_and_expiry(tmp_path):
    now = [1000]
    calls = []

    def block(ref, reason):
        calls.append(ref)
        return True

    def server():
        return app(HOST, tmp_path / "db", "review", "block", clock=lambda: now[0], block=block)

    with TestClient(server()) as c:
        assert c.post(PUBLIC, json=REPORT).status_code == 403
        assert (
            c.post(
                PUBLIC, headers=PUBLIC_HEADERS | {"Origin": "https://other.example"}, json=REPORT
            ).status_code
            == 403
        )
        assert c.post(REVIEW, headers=PUBLIC_HEADERS, json={"action": "list"}).status_code == 404
        assert c.post(PUBLIC, headers=PUBLIC_HEADERS, json={"action": "list"}).status_code == 400
        r = c.post(
            PUBLIC,
            headers=PUBLIC_HEADERS,
            json=dict(REPORT, reference=REF, name="Reporter", email="a@example.org", goodFaith=True),
        )
        assert r.status_code == 201 and "no-store" in r.headers["cache-control"]
        case = r.json()
        assert case["expires"] == 1000 + LIFETIME
    with TestClient(server()) as c:

        def status(key):
            return c.post(PUBLIC, headers=PUBLIC_HEADERS, json=dict(action="status", key=key))

        def review(**data):
            return c.post(REVIEW, headers=REVIEW_HEADERS, json=data)

        assert status(REF).status_code == status(case["id"]).status_code == 404
        receipt = status(case["key"]).json()
        assert receipt["decision"] == "open" and set(receipt) == {
            "id",
            "created",
            "expires",
            "decision",
            "reason",
            "decided",
        }
        data = review(action="list").json()
        assert data["open"] == 1 and data["items"][0]["reference"] == REF
        assert case["key"] not in str(data) and "token_hash" not in str(data)
        choice = dict(
            action="decide", id=case["id"], decision="block", reason="Test rule applies", reference=REF
        )
        assert review(**dict(choice, reference=reference("W"))).status_code == 400
        assert review(**dict(choice, reason="")).status_code == 400
        assert calls == []
        assert review(**choice).json()["decision"] == "blocked"
        assert review(**choice).status_code == 409 and calls == [REF]
        assert status(case["key"]).json()["reason"] == choice["reason"]
        now[0] += LIFETIME
        assert status(case["key"]).status_code == 404
        assert review(action="list").json()["items"] == []
        assert b"a@example.org" not in (tmp_path / "db").read_bytes()


def test_no_grants_anonymous_and_limits(tmp_path):
    with TestClient(app(HOST, tmp_path / "db", "review", "block")) as c:
        for details in ("https://node.example/play/0.5/key", "%2f0.4%2fkey", "/melden#case-secret"):
            assert (
                c.post(PUBLIC, headers=PUBLIC_HEADERS, json=dict(REPORT, details=details)).json()["error"]
                == "private"
            )
        r = c.post(PUBLIC, headers=PUBLIC_HEADERS, json=REPORT)
        assert r.status_code == 201
        choice = dict(
            action="decide", id=r.json()["id"], decision="block", reference=REF, reason="Other workspace"
        )
        assert c.post(REVIEW, headers=REVIEW_HEADERS, json=choice).status_code == 400
        assert (
            c.post(REVIEW, headers=REVIEW_HEADERS, json=dict(choice, decision="keep")).json()["decision"]
            == "kept"
        )
        assert c.post(PUBLIC, headers=PUBLIC_HEADERS, json=REPORT).status_code == 201
        assert c.post(PUBLIC, headers=PUBLIC_HEADERS, json=REPORT).status_code == 429


def test_unavailable_block_is_not_counted_as_resolved(tmp_path):
    def offline(*args):
        raise OSError

    with TestClient(app(HOST, tmp_path / "db", "review", "block", block=offline)) as c:
        r = c.post(PUBLIC, headers=PUBLIC_HEADERS, json=dict(REPORT, reference=REF))
        choice = dict(
            action="decide", id=r.json()["id"], decision="block", reference=REF, reason="Example rule"
        )
        assert c.post(REVIEW, headers=REVIEW_HEADERS, json=choice).status_code == 503
        assert c.post(REVIEW, headers=REVIEW_HEADERS, json={"action": "count"}).json() == {"open": 1}
