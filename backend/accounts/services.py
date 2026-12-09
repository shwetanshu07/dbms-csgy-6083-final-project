"""Account services shared by management commands and (later) the admin workspace."""

from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.db import transaction

from .roles import GROUP_PERMISSIONS


@transaction.atomic
def ensure_employee_groups() -> dict[str, Group]:
    """Create the three employee groups and set exactly their permissions.

    Safe to run repeatedly: it converges each group to the matrix in ``roles.py``.
    Requires migrations to have run, because the permissions are created by them.
    """
    from .models import User

    content_type = ContentType.objects.get_for_model(User)
    groups = {}
    for group_name, codenames in GROUP_PERMISSIONS.items():
        permissions = list(
            Permission.objects.filter(content_type=content_type, codename__in=codenames)
        )
        missing = set(codenames) - {p.codename for p in permissions}
        if missing:
            raise RuntimeError(
                f"Permissions {sorted(missing)} are missing; run migrations first."
            )
        group, _ = Group.objects.get_or_create(name=group_name)
        group.permissions.set(permissions)
        groups[group_name] = group
    return groups
