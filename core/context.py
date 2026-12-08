from pathlib import Path
from django.conf import settings
from . import navigation, features


def _version():
    f = Path(settings.BASE_DIR) / "VERSION"
    return f.read_text().strip() if f.exists() else ""


def shell(request):
    u = request.user
    if not u.is_authenticated: return {}
    name = (u.get_full_name() or u.username)
    from . import views as _v
    return {"can_update": _v.can_update(u), "features": features.flags(), "app_version": _version() + ("" if features.is_full() else " basic"), "app_version_plain": _version(), "nav_groups": navigation.build(request), "nav_icons": navigation.ICONS, "me_name": name,
            "me_initials": "".join(p[0] for p in name.split()[:2]).upper() or "U", "me_role": getattr(u.role, "name", "Superuser" if u.is_superuser else "")}
