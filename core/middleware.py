from django.http import Http404
from . import features


class FeatureGate:
    """Pages of switched-off modules simply do not exist (404), even if someone types the address."""
    def __init__(self, get_response): self.get_response = get_response
    def __call__(self, request): return self.get_response(request)
    def process_view(self, request, view_func, view_args, view_kwargs):
        m = request.resolver_match
        mod = features.URL_MODULE.get(m.url_name) if m else None
        if mod and not features.on(mod): raise Http404("This part of the application is not switched on.")
