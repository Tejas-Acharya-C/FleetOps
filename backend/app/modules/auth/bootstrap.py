import sys

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.modules.auth.models import Organization, User, UserRole
from app.modules.auth.service import normalize_email


def run_bootstrap(
    db: Session,
    org_name: str | None,
    admin_email: str | None,
    admin_password: str | None,
) -> tuple[bool, str]:
    """Create the initial organization and ADMIN user idempotently in one transaction.

    Returns (created_new, message). Raises ValueError on invalid/missing inputs.
    """
    if not org_name or not org_name.strip():
        raise ValueError("BOOTSTRAP_ORG_NAME is required.")
    if not admin_email or not admin_email.strip():
        raise ValueError("BOOTSTRAP_ADMIN_EMAIL is required.")
    if not admin_password or len(admin_password) < 8:
        raise ValueError("BOOTSTRAP_ADMIN_PASSWORD is required and must be at least 8 characters.")

    clean_org_name = org_name.strip()
    clean_email = normalize_email(admin_email)

    existing_user = db.scalar(select(User).where(User.email == clean_email))
    existing_org = db.scalar(select(Organization).where(Organization.name == clean_org_name))

    if existing_user is not None or existing_org is not None:
        return False, (
            f"Bootstrap already completed for organization '{clean_org_name}' "
            f"or email '{clean_email}'; no changes made."
        )

    organization = Organization(name=clean_org_name, is_active=True)
    db.add(organization)
    db.flush()

    admin_user = User(
        organization_id=organization.id,
        full_name="Initial Administrator",
        email=clean_email,
        password_hash=hash_password(admin_password),
        role=UserRole.ADMIN,
        is_active=True,
    )
    db.add(admin_user)
    db.commit()
    return True, (
        f"Bootstrap succeeded: created organization '{clean_org_name}' "
        f"and ADMIN user '{clean_email}'."
    )


def main() -> int:
    settings = get_settings()
    db = SessionLocal()
    try:
        _, message = run_bootstrap(
            db=db,
            org_name=settings.bootstrap_org_name,
            admin_email=settings.bootstrap_admin_email,
            admin_password=settings.bootstrap_admin_password,
        )
        print(message)
        return 0
    except ValueError as exc:
        db.rollback()
        print(f"Bootstrap failed: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
