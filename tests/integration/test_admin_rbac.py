import asyncio
from datetime import datetime, timezone
import os
from uuid import uuid4

import jwt
import pytest
from alembic import command
from alembic.config import Config
from fastapi import APIRouter, Depends
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.main import create_app
from app.modules.auth.authorization import require_roles
from app.modules.auth.dependencies import AuthenticatedIdentity
from app.modules.auth.models import AuthSession
from app.modules.auth.tokens import issue_access_token
from app.modules.users.models import User
from app.modules.users.service import (
    AdministratorAlreadyProvisioned,
    UserAlreadyExists,
    provision_first_administrator,
)

TEST_DATABASE_URL = os.getenv("OPSDESK_TEST_DATABASE_URL")
JWT_SECRET = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set OPSDESK_TEST_DATABASE_URL to an empty, dedicated PostgreSQL database",
)


def migration_config(database_url: str) -> Config:
    configuration = Config("alembic.ini")
    configuration.attributes["database_url"] = database_url
    return configuration


def test_first_admin_provisioning_and_persisted_rbac(
    caplog: pytest.LogCaptureFixture,
) -> None:
    assert TEST_DATABASE_URL is not None
    settings = Settings(
        app_env="test",
        database_url=TEST_DATABASE_URL,
        jwt_secret=JWT_SECRET,
        jwt_issuer="opsdesk-test",
        jwt_audience="opsdesk-api-test",
    )
    app = create_app(settings)

    test_router = APIRouter()

    @test_router.get("/__test/admin-resource")
    async def admin_test_resource(
        identity: AuthenticatedIdentity = Depends(require_roles("admin")),
    ) -> dict[str, str]:
        return {"role": identity.user.role}

    @test_router.get("/__test/authenticated-resource")
    async def authenticated_test_resource(
        identity: AuthenticatedIdentity = Depends(require_roles("admin", "user")),
    ) -> dict[str, str]:
        return {"role": identity.user.role}

    app.include_router(test_router)

    async def exercise() -> None:
        factory = app.state.db_session_factory
        failed_password = "Synthetic rejected admin password 93!"
        failed_email = "rollback-admin@example.test"

        # A real PostgreSQL insert error rolls the full provisioning transaction
        # back; neither account nor administrator state can be left partially set.
        async with app.state.db_engine.begin() as connection:
            await connection.execute(text("""
                CREATE FUNCTION reject_first_admin_insert() RETURNS trigger AS $$
                BEGIN RAISE EXCEPTION 'synthetic admin insert failure'; END;
                $$ LANGUAGE plpgsql
            """))
            await connection.execute(text("""
                CREATE TRIGGER reject_first_admin_insert BEFORE INSERT ON users
                FOR EACH ROW WHEN (NEW.role = 'admin')
                EXECUTE FUNCTION reject_first_admin_insert()
            """))
        try:
            async with factory() as db:
                with pytest.raises(SQLAlchemyError):
                    await provision_first_administrator(
                        db,
                        name="Rejected Admin",
                        email=failed_email,
                        password=failed_password,
                        settings=settings,
                    )
        finally:
            async with app.state.db_engine.begin() as connection:
                await connection.execute(text(
                    "DROP TRIGGER reject_first_admin_insert ON users"
                ))
                await connection.execute(text("DROP FUNCTION reject_first_admin_insert()"))
        async with factory() as db:
            assert await db.scalar(select(func.count()).select_from(User)) == 0

        # Separate sessions/connections race to provision the first admin.
        # PostgreSQL advisory xact lock permits exactly one successful insert.
        admin_passwords = ["First admin password 84!", "Second admin password 85!"]
        async def provision(index: int):
            try:
                async with factory() as db:
                    return await provision_first_administrator(
                        db,
                        name=f"Admin Candidate {index}",
                        email=f" ADMIN-CANDIDATE-{index}@Example.test ",
                        password=admin_passwords[index],
                        settings=settings,
                    )
            except AdministratorAlreadyProvisioned:
                return None

        candidates = await asyncio.gather(provision(0), provision(1))
        administrators = [candidate for candidate in candidates if candidate is not None]
        assert len(administrators) == 1
        administrator = administrators[0]
        assert administrator.role == "admin"
        assert administrator.email == administrator.email.lower()
        admin_password = admin_passwords[int(administrator.email.split("-")[-1].split("@")[0])]

        from app.modules.auth.passwords import password_service_from_settings

        password_service = password_service_from_settings(settings)
        assert administrator.password_hash.startswith("$argon2id$")
        assert password_service.verify_password(
            admin_password, administrator.password_hash
        ).verified
        assert admin_password not in administrator.password_hash

        # Existing account is never promoted and a second distinct admin is
        # refused once the initial provision has completed.
        ordinary = User(
            name="Ordinary User", email="ordinary@example.test",
            password_hash=password_service.hash_password("ordinary password 86!"),
        )
        async with factory() as db:
            db.add(ordinary)
            await db.commit()
        with pytest.raises(UserAlreadyExists):
            async with factory() as db:
                await provision_first_administrator(
                    db,
                    name="Attempted Promotion",
                    email=" ORDINARY@EXAMPLE.TEST ",
                    password="attempted promotion password 87!",
                    settings=settings,
                )
        with pytest.raises(AdministratorAlreadyProvisioned):
            async with factory() as db:
                await provision_first_administrator(
                    db,
                    name="Second Administrator",
                    email="second-admin@example.test",
                    password="second admin password 88!",
                    settings=settings,
                )
        async with factory() as db:
            unchanged_ordinary = await db.scalar(
                select(User).where(User.email == ordinary.email)
            )
        assert unchanged_ordinary is not None and unchanged_ordinary.role == "user"

        # The test-only protected resource demonstrates the reusable dependency
        # without adding a fake administrative endpoint to the production API.
        admin_session = AuthSession(user_id=administrator.id)
        user_session = AuthSession(user_id=ordinary.id)
        revoked_session = AuthSession(
            user_id=ordinary.id,
            revoked_at=datetime.now(timezone.utc),
            revoke_reason="test",
        )
        async with factory() as db:
            db.add_all([admin_session, user_session, revoked_session])
            await db.commit()

        admin_access = issue_access_token(administrator.id, admin_session.id, settings=settings)
        user_access = issue_access_token(ordinary.id, user_session.id, settings=settings)
        revoked_access = issue_access_token(ordinary.id, revoked_session.id, settings=settings)

        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            admin_response = await client.get(
                "/__test/admin-resource",
                headers={"Authorization": f"Bearer {admin_access}"},
            )
            assert admin_response.status_code == 200
            assert admin_response.json() == {"role": "admin"}
            assert (await client.get("/__test/admin-resource")).status_code == 401
            assert (await client.get(
                "/__test/admin-resource",
                headers={"Authorization": f"Bearer {user_access}"},
            )).status_code == 403
            assert (await client.get(
                "/__test/authenticated-resource",
                headers={"Authorization": f"Bearer {user_access}"},
            )).status_code == 200
            assert (await client.get(
                "/__test/admin-resource",
                headers={"Authorization": f"Bearer {revoked_access}"},
            )).status_code == 401

            # Role is read from PostgreSQL on each request. The same JWT loses
            # and later gains test-resource access when the persisted role changes.
            async with factory() as db:
                persisted_admin = await db.get(User, administrator.id)
                assert persisted_admin is not None
                persisted_admin.role = "user"
                await db.commit()
            assert (await client.get(
                "/__test/admin-resource",
                headers={"Authorization": f"Bearer {admin_access}"},
            )).status_code == 403
            async with factory() as db:
                persisted_user = await db.get(User, ordinary.id)
                assert persisted_user is not None
                persisted_user.role = "admin"
                await db.commit()
            promoted_by_database = await client.get(
                "/__test/admin-resource",
                headers={"Authorization": f"Bearer {user_access}"},
            )
            assert promoted_by_database.status_code == 200

            # A role claim is not part of the access-token contract. Even a
            # correctly signed token with an extra role claim is rejected.
            claims = jwt.decode(
                user_access, settings.jwt_secret, algorithms=["HS256"],
                audience=settings.jwt_audience, issuer=settings.jwt_issuer,
            )
            claims["role"] = "admin"
            forged_role_claim = jwt.encode(claims, settings.jwt_secret, algorithm="HS256")
            assert (await client.get(
                "/__test/admin-resource",
                headers={"Authorization": f"Bearer {forged_role_claim}"},
            )).status_code == 401

        assert JWT_SECRET not in caplog.text
        assert failed_password not in caplog.text
        assert admin_password not in caplog.text
        assert administrator.password_hash not in caplog.text

    try:
        command.upgrade(migration_config(TEST_DATABASE_URL), "head")
        asyncio.run(exercise())
    finally:
        asyncio.run(app.state.db_engine.dispose())
        command.downgrade(migration_config(TEST_DATABASE_URL), "base")
