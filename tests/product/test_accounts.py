"""Passwords, invitations and managing people."""
import re

import pytest

from conftest import PASSWORD, Client

NEW = "a completely new password"


def token(mail, address, page):
    return re.search(rf"/{page}#token=([\w-]+)", mail.to(address)[-1]).group(1)


def sign_in(app, email, password):
    return Client(app).post("/api/auth/login", json={"email": email, "password": password})


# ------------------------------------------------------------------ passwords


def test_changing_the_password_ends_every_other_session(app, people):
    theo, elsewhere = people("theo"), Client(app, "theo@acme.test")
    assert theo.post("/api/auth/password", json={"current": "wrong", "password": NEW}).status_code == 403
    assert theo.post("/api/auth/password", json={"current": PASSWORD, "password": "short"}).status_code == 422
    assert theo.post("/api/auth/password", json={"current": PASSWORD, "password": NEW}).status_code == 200
    assert theo.get("/api/session").status_code == 200
    assert elsewhere.get("/api/session").status_code == 401
    assert sign_in(app, "theo@acme.test", PASSWORD).status_code == 401
    assert sign_in(app, "theo@acme.test", NEW).status_code == 200


def test_the_current_password_cannot_be_guessed_with_a_stolen_session(people):
    theo = people("theo")
    codes = [theo.post("/api/auth/password", json={"current": f"guess {n}", "password": NEW}).status_code for n in range(7)]
    assert codes == [403] * 5 + [429] * 2
    assert theo.post("/api/auth/password", json={"current": PASSWORD, "password": NEW}).status_code == 429


def test_forgotten_password(app, people, mail):
    old = people("theo")
    assert Client(app).post("/api/auth/forgot", json={"email": "Theo@acme.test"}).status_code == 202
    link = token(mail, "theo@acme.test", "reset")
    visitor = Client(app)
    assert visitor.post("/api/auth/reset", json={"token": link, "password": "short"}).status_code == 422  # costs nothing
    assert visitor.post("/api/auth/reset", json={"token": link, "password": NEW}).json()["user"]["email"] == "theo@acme.test"
    assert visitor.get("/api/session").status_code == 200 and old.get("/api/session").status_code == 401
    assert Client(app).post("/api/auth/reset", json={"token": link, "password": NEW}).status_code == 400  # single use
    assert sign_in(app, "theo@acme.test", NEW).status_code == 200


def test_only_the_newest_link_works_and_it_expires(app, people, mail, database):
    people(None)
    for _ in range(2):
        Client(app).post("/api/auth/forgot", json={"email": "maya@acme.test"})
    first, second = (re.search(r"#token=([\w-]+)", m).group(1) for m in mail.to("maya@acme.test"))
    assert Client(app).post("/api/auth/reset", json={"token": first, "password": NEW}).status_code == 400
    database("UPDATE password_links SET expires_at = now() - interval '1 second'")
    assert Client(app).post("/api/auth/reset", json={"token": second, "password": NEW}).status_code == 400
    assert sign_in(app, "maya@acme.test", PASSWORD).status_code == 200


def test_forgot_does_not_tell_whether_an_account_exists(app, people, mail):
    known, unknown = (Client(app).post("/api/auth/forgot", json={"email": e}) for e in ("nina@acme.test", "nobody@acme.test"))
    assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    assert "#token=" not in mail.to("nobody@acme.test")[0]  # both get an email, so both take equally long


def test_forgot_is_limited(app, people, mail):
    codes = [Client(app).post("/api/auth/forgot", json={"email": "ari@acme.test"}).status_code for _ in range(7)]
    assert codes == [202] * 5 + [429] * 2


def test_links_are_not_stored_readably(app, people, mail, database):
    Client(app).post("/api/auth/forgot", json={"email": "theo@acme.test"})
    assert token(mail, "theo@acme.test", "reset") not in str(database("SELECT * FROM password_links"))


# ------------------------------------------------------------------ invitations


def test_invitation(app, people, mail):
    admin = people("priya")
    sent = admin.post("/api/invitations", json={"email": "New@acme.test", "role": "Reviewer", "team": "Legal"})
    assert sent.status_code == 201 and "token" not in sent.text
    link = token(mail, "new@acme.test", "join")
    assert "Acme" not in mail.to("new@acme.test")[0]  # no text that the inviting workspace controls
    offer = Client(app).post("/api/auth/invitation", json={"token": link}).json()
    assert offer == {"organization": "Acme Payments", "invitedBy": "Priya Shah", "email": "new@acme.test", "role": "Reviewer", "team": "Legal"}
    visitor = Client(app)
    assert visitor.post("/api/auth/join", json={"token": link, "name": "New Person", "password": NEW}).status_code == 201
    me = visitor.get("/api/session").json()["user"]
    assert (me["email"], me["role"], me["team"]) == ("new@acme.test", "Reviewer", "Legal")
    assert Client(app).post("/api/auth/join", json={"token": link, "name": "Again", "password": NEW}).status_code == 400
    assert admin.get("/api/invitations").json() == []
    admin.delete(f"/api/users/{me['id']}")


def test_the_request_cannot_choose_the_role_or_workspace(app, people, mail):
    people("priya").post("/api/invitations", json={"email": "sly@acme.test", "role": "Employee"})
    res = Client(app).post("/api/auth/join", json={"token": token(mail, "sly@acme.test", "join"), "name": "Sly", "password": NEW,
                                                  "role": "Admin", "organization": "org-globex", "email": "other@acme.test"}).json()
    assert (res["user"]["role"], res["user"]["email"], res["org"]["id"]) == ("Employee", "sly@acme.test", "org-acme")
    people("priya").delete(f"/api/users/{res['user']['id']}")


def test_withdrawn_resent_and_expired_invitations(app, people, mail, database):
    admin = people("priya")
    i = admin.post("/api/invitations", json={"email": "late@acme.test"}).json()
    first = token(mail, "late@acme.test", "join")
    assert admin.post(f"/api/invitations/{i['id']}/resend").status_code == 200
    second = token(mail, "late@acme.test", "join")
    assert Client(app).post("/api/auth/invitation", json={"token": first}).status_code == 400
    database("UPDATE invitations SET expires_at = now() - interval '1 second'")
    assert Client(app).post("/api/auth/join", json={"token": second, "name": "Late", "password": NEW}).status_code == 400
    assert admin.get("/api/invitations").json()[0]["expired"] is True
    assert admin.delete(f"/api/invitations/{i['id']}").status_code == 200
    assert admin.post(f"/api/invitations/{i['id']}/resend").status_code == 404


@pytest.mark.parametrize("who", ["dana", "marcus", "theo", "samira", "helen"])
def test_only_admins_invite(people, who):
    p = people(who)
    assert p.post("/api/invitations", json={"email": "x@acme.test"}).status_code == 403 and p.get("/api/invitations").status_code == 403


def test_invitations_stay_in_their_workspace(people, mail):
    i = people("priya").post("/api/invitations", json={"email": "mine@acme.test"}).json()
    gwen = people("gwen")
    assert gwen.get("/api/invitations").json() == []
    assert gwen.delete(f"/api/invitations/{i['id']}").status_code == 404 and gwen.post(f"/api/invitations/{i['id']}/resend").status_code == 404


def test_existing_accounts_cannot_be_invited(people, mail):
    assert people("priya").post("/api/invitations", json={"email": "omar@globex.test"}).status_code == 409
    assert mail.to("omar@globex.test") == []


# ------------------------------------------------------------------ people


def test_deactivating_keeps_the_knowledge_and_ends_the_session(app, people, mail):
    admin, theo = people("priya"), people("theo")
    before = admin.get("/api/knowledge").json()
    assert admin.patch("/api/users/u-theo", json={"active": False}).json()["active"] is False
    assert theo.get("/api/session").status_code == 401
    assert sign_in(app, "theo@acme.test", PASSWORD).status_code == 403
    assert sign_in(app, "theo@acme.test", "wrong").status_code == 401
    Client(app).post("/api/auth/forgot", json={"email": "theo@acme.test"})
    assert "#token=" not in mail.to("theo@acme.test")[0]
    assert [k["owner"] for k in admin.get("/api/knowledge").json()] == [k["owner"] for k in before]
    risk = next(r for r in admin.get("/api/risks").json() if r["ownerId"] == "u-theo")
    assert "Theo Brooks" not in risk["experts"] and any("no longer active" in r for r in risk["reasons"])
    assert admin.post("/api/transfers", json={"successorId": "u-theo", "area": "X"}).status_code == 422
    assert admin.patch("/api/users/u-theo", json={"active": True}).status_code == 200
    assert sign_in(app, "theo@acme.test", PASSWORD).status_code == 200


def test_editing_a_person(people):
    admin = people("priya")
    assert admin.patch("/api/users/u-theo", json={"name": "Theo B.", "team": "Core"}).json() == {
        "id": "u-theo", "name": "Theo B.", "email": "theo@acme.test", "role": "Employee", "team": "Core", "active": True}
    assert admin.patch("/api/users/u-theo", json={"role": "King"}).status_code == 422
    assert admin.patch("/api/users/u-omar", json={"name": "Not Mine"}).status_code == 404
    assert people("dana").patch("/api/users/u-theo", json={"team": "X"}).status_code == 403


def test_there_is_always_an_active_admin(people):
    admin = people("priya")
    assert admin.patch("/api/users/u-priya", json={"active": False}).status_code == 422
    assert admin.patch("/api/users/u-priya", json={"role": "Employee"}).status_code == 422
    admin.patch("/api/users/u-dana", json={"role": "Admin"})
    admin.patch("/api/users/u-dana", json={"active": False})
    assert admin.patch("/api/users/u-priya", json={"role": "Employee"}).status_code == 422  # an inactive Admin does not count


# ------------------------------------------------------------------ demo data and the command line


def test_production_gets_no_demo_accounts_unless_asked(monkeypatch):
    from app.seed import demo_wanted

    monkeypatch.setenv("NODE_ENV", "production")
    monkeypatch.delenv("DEMO_DATA", raising=False)
    assert not demo_wanted()
    monkeypatch.setenv("DEMO_DATA", "1")
    assert demo_wanted()
    monkeypatch.delenv("NODE_ENV")
    monkeypatch.setenv("DEMO_DATA", "0")
    assert not demo_wanted()


def test_options_page_offers_the_demo_only_where_it_exists(app, people, monkeypatch):
    assert Client(app).get("/api/auth/options").json()["demo"] is True
    monkeypatch.setenv("DEMO_DATA", "0")
    assert Client(app).get("/api/auth/options").json()["demo"] is False


def test_first_workspace_from_the_command_line(app, people, monkeypatch, capsys):
    import io

    from app.manage import main

    monkeypatch.setattr("sys.stdin", io.StringIO(NEW + "\n"))
    assert main(["create-workspace", "--organization", "First Ltd", "--name", "First Admin", "--email", "first@first.test"]) == 0
    assert NEW not in "".join(capsys.readouterr())
    me = sign_in(app, "first@first.test", NEW).json()
    assert me["user"]["role"] == "Admin" and me["org"]["name"] == "First Ltd"


def test_removing_the_demo_leaves_others_alone(app, people, database):
    from app.db import tx
    from app.seed import remove_demo, reset_demo

    database("INSERT INTO organizations (id, name) VALUES ('org-real', 'Real') ON CONFLICT DO NOTHING")
    with tx() as conn:
        assert remove_demo(conn) == 2
        assert conn.execute("SELECT count(*) AS n FROM organizations WHERE id = 'org-real'").fetchone()["n"] == 1
        reset_demo(conn)
