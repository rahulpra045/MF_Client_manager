from django.contrib.auth import get_user_model, login
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.views import LoginView
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management import call_command
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from . import updates


class AppLoginView(LoginView):
    """The very first visit (no users yet) goes to the one-time administrator setup page."""
    def dispatch(self, request, *a, **kw):
        if not get_user_model().objects.exists(): return redirect("setup")
        return super().dispatch(request, *a, **kw)


def setup(request):
    U = get_user_model()
    if U.objects.exists(): return redirect("login")
    errors = []; P = request.POST
    if request.method == "POST":
        username, full = P.get("username", "").strip(), P.get("full_name", "").strip()
        if not username: errors.append("Choose a username.")
        if P.get("password") != P.get("password2"): errors.append("The two passwords are not the same.")
        else:
            try: validate_password(P.get("password", ""))
            except ValidationError as e: errors += list(e.messages)
        if not errors:
            from accounts.models import Role
            if not Role.objects.exists(): call_command("seed_defaults")
            u = U.objects.create_superuser(username, "", P["password"], first_name=full.split(" ")[0] if full else "", last_name=" ".join(full.split(" ")[1:]) if full else "")
            u.role = Role.objects.filter(name="Super Administrator").first(); u.save()
            login(request, u, backend="django.contrib.auth.backends.ModelBackend"); return redirect("dashboard")
    return render(request, "core/setup.html", {"errors": errors, "p": P})


# ------------------------------------------------------------------ updates
def can_update(user):
    return bool(user.is_authenticated and (user.is_superuser or (getattr(user, "role", None) and user.role.name in ("Super Administrator", "Administrator"))))


def _admin_only(request):
    if not can_update(request.user): raise PermissionDenied


def updates_page(request):
    _admin_only(request)
    return render(request, "core/updates.html", {"st": updates.status(), "progress": updates.progress(), "repo": updates.repo(), "has_token": bool(updates.token()), "frozen": updates.is_frozen()})


def updates_status(request):
    if not can_update(request.user): return JsonResponse({"available": False})
    s = updates.status(); s.pop("notes", None) if not s["available"] else None
    return JsonResponse(s)


@require_POST
def updates_check(request):
    _admin_only(request); updates.status(force=True); return redirect("updates_page")


@require_POST
def updates_install(request):
    _admin_only(request)
    from django.contrib import messages
    ok, msg = updates.start_install()
    if not ok: messages.error(request, msg)
    return redirect("updates_page")


def updates_progress(request):
    _admin_only(request); return JsonResponse({**updates.progress(), "current": updates.current_version()})


@require_POST
def updates_settings(request):
    _admin_only(request)
    from django.contrib import messages
    try:
        updates.save_settings(request.POST.get("repo", ""), request.POST.get("token") or None); messages.success(request, "Update settings saved.")
    except ValueError as e: messages.error(request, str(e))
    return redirect("updates_page")
