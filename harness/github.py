"""The harness's own GitHub identity (Day 5, D7): a bot account whose fine-grained token sits in .env.

    GITHUB_BOT_OWNER   the bot's login
    GITHUB_BOT_TOKEN   fine-grained token: all repositories; Administration, Contents, Issues read+write

Everything here is safe to repeat (the build graph may run a step twice after a crash):
    ensure_repo  -> an existing repo of that name is reused, not an error
    ensure_issue -> an open issue with the same title is reused, not opened again
    push         -> pushing the same commit twice changes nothing
The token never goes into a URL, a command line or .git/config: git gets it through GIT_CONFIG_* env variables,
for that one push only.
"""
import base64
import json
import os
import subprocess
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"


class GitHubError(RuntimeError):
    pass


OFFLINE = lambda: os.environ.get("GITHUB_OFFLINE") == "1"  # v2: offline rebuild tests make no repos or issues


def _creds():
    from . import env
    env.load()
    tok, owner = os.environ.get("GITHUB_BOT_TOKEN", ""), os.environ.get("GITHUB_BOT_OWNER", "")
    if not tok or not owner:
        raise GitHubError("GITHUB_BOT_TOKEN / GITHUB_BOT_OWNER missing in .env")
    return tok, owner


def _call(method, path, body=None):
    tok, _ = _creds()
    req = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json",
                                          "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "delivery-harness"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        data = json.loads(e.read() or b"{}")
        data["_needs"] = e.headers.get("X-Accepted-GitHub-Permissions")
        return e.code, data


def ensure_repo(name, description="", private=False):
    if OFFLINE():
        return {"html_url": None, "offline": True}
    """The bot's repo `name`, created if missing. Returns the repo JSON (html_url, clone_url, ...)."""
    _, owner = _creds()
    st, repo = _call("GET", f"/repos/{owner}/{name}")
    if st == 200:
        return repo
    st, repo = _call("POST", "/user/repos", {"name": name, "description": description[:300], "private": private,
                                             "has_issues": True, "auto_init": False})
    if st != 201:
        raise GitHubError(f"create repo {name}: {st} {repo.get('message')} (needs {repo.get('_needs')})")
    return repo


def ensure_issue(repo, title, body=""):
    if OFFLINE():
        return None
    """An open issue with this title (reused if it exists). Returns its number."""
    _, owner = _creds()
    st, found = _call("GET", f"/repos/{owner}/{repo}/issues?state=all&per_page=100")
    if st == 200:
        for it in found:
            if it.get("title") == title and "pull_request" not in it:
                return it["number"]
    st, it = _call("POST", f"/repos/{owner}/{repo}/issues", {"title": title[:250], "body": body[:60000]})
    if st != 201:
        raise GitHubError(f"open issue in {repo}: {st} {it.get('message')} (needs {it.get('_needs')})")
    return it["number"]


def _git_auth(workdir, *args, timeout=120):
    """Run one git command against the bot's GitHub, with the token only in this process's environment."""
    tok, _ = _creds()
    basic = base64.b64encode(f"x-access-token:{tok}".encode()).decode()
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_COUNT": "1",
           "GIT_CONFIG_KEY_0": "http.https://github.com/.extraHeader",
           "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}"}
    # Day 6: the workspace belongs to `builder`; without safe.directory git refused every push ("dubious ownership")
    return subprocess.run(["git", "-c", "safe.directory=*", "-C", str(workdir), *args], env=env, capture_output=True, text=True, timeout=timeout)


def repo_url(repo):
    _, owner = _creds()
    return f"https://github.com/{owner}/{urllib.parse.quote(repo)}.git"


def push(workdir, repo, branch="main"):
    if OFFLINE():
        return None
    """Push the local git repo in `workdir` to the bot's repo. Never forces: if GitHub has commits we don't, it
    fails loudly instead of overwriting them. Returns the pushed commit sha."""
    out = _git_auth(workdir, "push", repo_url(repo), f"HEAD:refs/heads/{branch}")
    if out.returncode != 0:
        raise GitHubError(f"push to {repo}: {out.stderr.strip()[-400:]}")
    return subprocess.run(["git", "-c", "safe.directory=*", "-C", str(workdir), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()


def commit_url(repo, sha):
    _, owner = _creds()
    return f"https://github.com/{owner}/{repo}/commit/{sha}"
