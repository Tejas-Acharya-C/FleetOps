from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.auth.models import User, UserRole
from app.modules.customers.models import Customer
from tests.conftest import auth_headers, create_org_and_user


def test_admin_and_dispatcher_customer_crud_and_filtering(
    client: TestClient, db_session: Session
) -> None:
    org, admin = create_org_and_user(
        db_session, org_name="Org Alpha", email="admin@alpha.com", role=UserRole.ADMIN
    )
    dispatcher = User(
        organization_id=org.id,
        full_name="Disp",
        email="disp@alpha.com",
        password_hash=admin.password_hash,
        role=UserRole.DISPATCHER,
        is_active=True,
    )
    db_session.add(dispatcher)
    db_session.commit()

    # Minimal customer (optional contact fields omitted)
    resp1 = client.post(
        "/api/v1/customers",
        headers=auth_headers(admin),
        json={"company_name": "Acme Retail"},
    )
    assert resp1.status_code == 201
    c1 = resp1.json()
    assert c1["is_active"] is True
    assert c1["email"] is None

    # Full customer by DISPATCHER
    resp2 = client.post(
        "/api/v1/customers",
        headers=auth_headers(dispatcher),
        json={
            "company_name": "Global Goods",
            "contact_person": "Jane Doe",
            "email": "  Jane@Global.Com ",
            "phone": "555-2000",
            "city": "Bengaluru",
        },
    )
    assert resp2.status_code == 201
    c2 = resp2.json()
    assert c2["email"] == "jane@global.com"

    # Update
    patch_resp = client.patch(
        f"/api/v1/customers/{c1['id']}",
        headers=auth_headers(dispatcher),
        json={"contact_person": "John Smith"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["contact_person"] == "John Smith"

    # Soft deactivation
    del_resp = client.delete(f"/api/v1/customers/{c1['id']}", headers=auth_headers(admin))
    assert del_resp.status_code == 200
    assert del_resp.json()["is_active"] is False

    db_session.expire_all()
    row = db_session.scalar(select(Customer).where(Customer.id == c1["id"]))
    assert row is not None and row.is_active is False

    # Filter active vs inactive
    active_list = client.get("/api/v1/customers?is_active=true", headers=auth_headers(admin))
    inactive_list = client.get("/api/v1/customers?is_active=false", headers=auth_headers(admin))
    assert active_list.status_code == 200 and len(active_list.json()) == 1
    assert inactive_list.status_code == 200 and len(inactive_list.json()) == 1


def test_driver_cannot_manage_customers_and_invalid_email_rejected(
    client: TestClient, db_session: Session
) -> None:
    org, admin = create_org_and_user(
        db_session, org_name="Org Alpha", email="admin@alpha.com", role=UserRole.ADMIN
    )
    driver_user = User(
        organization_id=org.id,
        full_name="Drv",
        email="drv@alpha.com",
        password_hash=admin.password_hash,
        role=UserRole.DRIVER,
        is_active=True,
    )
    db_session.add(driver_user)
    db_session.commit()

    assert client.get("/api/v1/customers", headers=auth_headers(driver_user)).status_code == 403
    assert (
        client.post(
            "/api/v1/customers",
            headers=auth_headers(driver_user),
            json={"company_name": "Blocked"},
        ).status_code
        == 403
    )

    bad_email = client.post(
        "/api/v1/customers",
        headers=auth_headers(admin),
        json={"company_name": "Bad Email Co", "email": "not-an-email"},
    )
    assert bad_email.status_code == 422


def test_customer_cross_org_isolation(
    client: TestClient, db_session: Session
) -> None:
    org_a, admin_a = create_org_and_user(
        db_session, org_name="Org Alpha", email="admin@alpha.com", role=UserRole.ADMIN
    )
    _, admin_b = create_org_and_user(
        db_session, org_name="Org Beta", email="admin@beta.com", role=UserRole.ADMIN
    )

    b_resp = client.post(
        "/api/v1/customers",
        headers=auth_headers(admin_b),
        json={"company_name": "Beta Client", "organization_id": str(org_a.id)},
    )
    assert b_resp.status_code == 201
    b_id = b_resp.json()["id"]
    assert b_resp.json()["organization_id"] != str(org_a.id)

    assert client.get(f"/api/v1/customers/{b_id}", headers=auth_headers(admin_a)).status_code == 404
    assert (
        client.patch(
            f"/api/v1/customers/{b_id}",
            headers=auth_headers(admin_a),
            json={"company_name": "Hijacked"},
        ).status_code
        == 404
    )
    assert (
        client.delete(f"/api/v1/customers/{b_id}", headers=auth_headers(admin_a)).status_code
        == 404
    )


def test_customer_pagination_returns_distinct_pages(
    client: TestClient, db_session: Session
) -> None:
    _, admin = create_org_and_user(
        db_session, org_name="Org Alpha", email="admin@alpha.com", role=UserRole.ADMIN
    )

    for idx in range(3):
        resp = client.post(
            "/api/v1/customers",
            headers=auth_headers(admin),
            json={"company_name": f"Customer {idx + 1}"},
        )
        assert resp.status_code == 201

    page1 = client.get("/api/v1/customers?limit=2&skip=0", headers=auth_headers(admin))
    page2 = client.get("/api/v1/customers?limit=2&skip=2", headers=auth_headers(admin))
    assert page1.status_code == 200
    assert page2.status_code == 200

    page1_ids = [c["id"] for c in page1.json()]
    page2_ids = [c["id"] for c in page2.json()]
    assert len(page1_ids) == 2
    assert len(page2_ids) == 1
    assert set(page1_ids).isdisjoint(set(page2_ids))
