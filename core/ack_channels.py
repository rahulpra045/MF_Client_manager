"""Acknowledgement channel interface. The core app only knows these actions; each route is an adapter.
Phase 6/7 ship the MANUAL adapter (staff log a reply-by-email / signed PDF). A cloud relay or e-sign
adapter can be added later without changing the workflow."""

REGISTRY = {}


class AckChannel:
    name = "base"
    def issue(self, letter_or_proposal): raise NotImplementedError   # make the request reachable by the client
    def collect(self): return []                                     # pull responses (relay / e-sign adapters)


class ManualChannel(AckChannel):
    name = "manual"
    def issue(self, obj): return None      # staff send the document by email/post and record it as sent
    def collect(self): return []           # responses are recorded by staff


REGISTRY["manual"] = ManualChannel()
