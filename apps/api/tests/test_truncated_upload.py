"""A multipart body cut short (for example by a proxy's buffer limit) is a bad
request the recruiter can act on, never an internal server error."""

from __future__ import annotations

from tests.conftest import register_user


async def test_truncated_multipart_upload_is_a_clear_400(client) -> None:
    await register_user(client, email="t@trunc.example.com", organization_name="TruncCo")
    goal_id = (await client.post("/v1/hiring-goals", json={"title": "Engineer", "description_raw": "x"})).json()["id"]
    boundary = "----recruiteraiboundary"
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="files"; filename="cv.pdf"\r\n'
        "Content-Type: application/pdf\r\n\r\n"
        "%PDF-1.4\n" + "0" * 5000
    ).encode()  # no closing boundary: the body was cut off
    res = await client.post(
        f"/v1/hiring-goals/{goal_id}/bulk-resume",
        content=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    assert res.status_code == 400, res.text
    assert res.json()["error"]["code"] == "upload_incomplete"
    assert "incomplete" in res.json()["error"]["message"].lower()


async def test_uploading_to_a_closed_role_says_so(client) -> None:
    await register_user(client, email="c@trunc.example.com", organization_name="ClosedCo")
    goal_id = (await client.post("/v1/hiring-goals", json={"title": "Engineer", "description_raw": "x"})).json()["id"]
    await client.post(f"/v1/hiring-goals/{goal_id}/close", json={"outcome": "stopped", "reason": "Budget cut", "acknowledge_loose_ends": True})
    res = await client.post(
        f"/v1/hiring-goals/{goal_id}/bulk-resume", files=[("files", ("cv.pdf", b"%PDF-1.4 x", "application/pdf"))]
    )
    assert res.status_code == 409
    body = res.json()["error"]
    assert body["code"] == "GOAL_NOT_PUBLISHED" and "closed" in body["message"]


async def test_validation_errors_name_the_field(client) -> None:
    await register_user(client, email="v@trunc.example.com", organization_name="ValidCo")
    res = await client.post("/v1/hiring-goals", json={"description_raw": "x"})
    assert res.status_code == 422
    assert "title" in res.json()["error"]["message"]
