"""Tiny GitHub Releases client (standard library only). The token is only ever sent to GitHub's own API host,
never to the file-storage host GitHub redirects downloads to."""
import json, re, urllib.error, urllib.parse, urllib.request

API = "https://api.github.com"


class GitHubError(Exception):
    pass


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v))[:4]) or (0,)


class _NoAuthOnRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        r = super().redirect_request(req, fp, code, msg, headers, newurl)
        if r is not None and urllib.parse.urlparse(newurl).netloc != urllib.parse.urlparse(req.full_url).netloc:
            r.headers.pop("Authorization", None); r.unredirected_hdrs.pop("Authorization", None)
        return r


_OPENER = urllib.request.build_opener(_NoAuthOnRedirect)


def call(url, token="", accept="application/vnd.github+json", timeout=60, chunk_callback=None):
    h = {"Accept": accept, "User-Agent": "mfd-manager", "X-GitHub-Api-Version": "2022-11-28"}
    if token: h["Authorization"] = f"Bearer {token}"
    try:
        with _OPENER.open(urllib.request.Request(url, headers=h), timeout=timeout) as r:
            if chunk_callback is None: return r.read()
            total = int(r.headers.get("Content-Length") or 0); got = bytearray()
            while True:
                b = r.read(256 * 1024)
                if not b: break
                got += b; chunk_callback(len(got), total)
            return bytes(got)
    except urllib.error.HTTPError as e:
        why = {401: "The access token is missing, wrong or expired.", 403: "The access token may not read this repository (or GitHub's rate limit was hit).",
               404: "Release or repository not found. Check the repository name, that a release exists, and (for a private repository) the token."}.get(e.code, f"GitHub answered {e.code}.")
        raise GitHubError(why)
    except urllib.error.URLError as e:
        raise GitHubError(f"No connection to GitHub ({e.reason}). Check the internet connection.")


def latest_release(repo, token="", base=API):
    return json.loads(call(f"{base}/repos/{repo}/releases/latest", token))
