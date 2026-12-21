from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, render
from clients.models import Client
from .services import client_portfolio


@login_required
def portfolio_view(request, pk):
    c = get_object_or_404(Client.objects.for_user(request.user), pk=pk)
    return render(request, "portfolio/portfolio.html", {"client": c, "p": client_portfolio(c)})
