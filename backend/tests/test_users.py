"""Tests for user management and role-based access control."""


def test_admin_can_create_a_user(client, make_tenant):
    tenant = make_tenant()
    response = client.post(
        "/users",
        json={
            "email": "staff@example.com",
            "password": "supersecret123",
            "role": "staff",
        },
        headers=tenant["headers"],
    )

    assert response.status_code == 201
    body = response.json()
    assert body["role"] == "staff"
    assert body["tenant_id"] == tenant["tenant_id"]
    assert "hashed_password" not in body


def test_new_user_lands_in_the_admins_tenant_not_one_of_their_choosing(
    client, make_tenant
):
    """tenant_id comes from the token, so a body field cannot override it."""
    tenant, other = make_tenant(), make_tenant("Beta Vending")

    response = client.post(
        "/users",
        json={
            "email": "staff@example.com",
            "password": "supersecret123",
            "tenant_id": other["tenant_id"],
        },
        headers=tenant["headers"],
    )

    assert response.status_code == 201
    assert response.json()["tenant_id"] == tenant["tenant_id"]


def test_duplicate_email_in_the_same_tenant_is_rejected(client, make_tenant):
    tenant = make_tenant()
    payload = {"email": "staff@example.com", "password": "supersecret123"}

    assert client.post("/users", json=payload, headers=tenant["headers"]).status_code == 201
    assert client.post("/users", json=payload, headers=tenant["headers"]).status_code == 409


def test_same_email_is_allowed_in_a_different_tenant(client, make_tenant):
    tenant, other = make_tenant(), make_tenant("Beta Vending")
    payload = {"email": "staff@example.com", "password": "supersecret123"}

    assert client.post("/users", json=payload, headers=tenant["headers"]).status_code == 201
    assert client.post("/users", json=payload, headers=other["headers"]).status_code == 201


def test_creating_a_user_requires_a_token(client):
    response = client.post(
        "/users", json={"email": "staff@example.com", "password": "supersecret123"}
    )
    assert response.status_code == 401


def test_staff_cannot_create_users(client, make_tenant):
    tenant = make_tenant()
    staff = tenant["add_user"]("staff")

    response = client.post(
        "/users",
        json={"email": "another@example.com", "password": "supersecret123"},
        headers=staff["headers"],
    )

    assert response.status_code == 403


def test_manager_cannot_create_users(client, make_tenant):
    tenant = make_tenant()
    manager = tenant["add_user"]("manager")

    response = client.post(
        "/users",
        json={"email": "another@example.com", "password": "supersecret123"},
        headers=manager["headers"],
    )

    assert response.status_code == 403


def test_manager_can_list_users_but_staff_cannot(client, make_tenant):
    tenant = make_tenant()
    manager = tenant["add_user"]("manager")
    staff = tenant["add_user"]("staff")

    assert client.get("/users", headers=manager["headers"]).status_code == 200
    assert client.get("/users", headers=staff["headers"]).status_code == 403


def test_listing_shows_only_your_own_tenants_users(client, make_tenant):
    tenant, other = make_tenant(), make_tenant("Beta Vending")
    tenant["add_user"]("staff")
    other["add_user"]("staff")

    listed = client.get("/users", headers=tenant["headers"]).json()

    assert len(listed) == 2  # this tenant's admin + its one staff member
    assert all(u["tenant_id"] == tenant["tenant_id"] for u in listed)


def test_a_user_in_another_tenant_reads_as_404(client, make_tenant):
    tenant, other = make_tenant(), make_tenant("Beta Vending")
    outsider = other["add_user"]("staff")

    response = client.get(f"/users/{outsider['id']}", headers=tenant["headers"])

    assert response.status_code == 404


def test_staff_can_read_their_own_record(client, make_tenant):
    tenant = make_tenant()
    staff = tenant["add_user"]("staff")

    response = client.get(f"/users/{staff['id']}", headers=staff["headers"])

    assert response.status_code == 200
    assert response.json()["email"] == staff["email"]


def test_staff_cannot_read_someone_elses_record(client, make_tenant):
    tenant = make_tenant()
    staff = tenant["add_user"]("staff")
    colleague = tenant["add_user"]("staff")

    response = client.get(f"/users/{colleague['id']}", headers=staff["headers"])

    assert response.status_code == 403


def test_admin_can_change_a_users_role(client, make_tenant):
    tenant = make_tenant()
    staff = tenant["add_user"]("staff")

    response = client.patch(
        f"/users/{staff['id']}", json={"role": "manager"}, headers=tenant["headers"]
    )

    assert response.status_code == 200
    assert response.json()["role"] == "manager"


def test_admin_cannot_demote_themselves(client, make_tenant):
    tenant = make_tenant()

    response = client.patch(
        f"/users/{tenant['admin_id']}",
        json={"role": "staff"},
        headers=tenant["headers"],
    )

    assert response.status_code == 400


def test_admin_cannot_deactivate_themselves(client, make_tenant):
    tenant = make_tenant()

    response = client.patch(
        f"/users/{tenant['admin_id']}",
        json={"is_active": False},
        headers=tenant["headers"],
    )

    assert response.status_code == 400


def test_admin_cannot_delete_themselves(client, make_tenant):
    tenant = make_tenant()

    response = client.delete(f"/users/{tenant['admin_id']}", headers=tenant["headers"])

    assert response.status_code == 400


def test_admin_can_delete_another_user(client, make_tenant):
    tenant = make_tenant()
    staff = tenant["add_user"]("staff")

    assert client.delete(f"/users/{staff['id']}", headers=tenant["headers"]).status_code == 204
    assert client.get(f"/users/{staff['id']}", headers=tenant["headers"]).status_code == 404


def test_deactivated_user_can_no_longer_log_in(client, make_tenant):
    tenant = make_tenant()
    staff = tenant["add_user"]("staff")

    client.patch(
        f"/users/{staff['id']}", json={"is_active": False}, headers=tenant["headers"]
    )

    response = client.post(
        "/auth/login",
        json={
            "email": staff["email"],
            "password": "supersecret123",
            "tenant_id": tenant["tenant_id"],
        },
    )
    assert response.status_code == 401
