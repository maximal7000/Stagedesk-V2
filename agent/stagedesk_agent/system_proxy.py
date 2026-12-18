"""System-wide proxy for everything the agent does not start itself (apt, curl or wget by hand, sudo).

Like the agent, the system only uses the proxy while it answers: a small detect script checks the port and
prints the proxy URL or DIRECT. apt asks it per connection (Proxy-Auto-Detect), login shells once per login
(profile.d). sudo keeps the variables (env_keep). Without a proxy all files are removed.
"""
import logging
import os

from .proxy import parse

log = logging.getLogger("stagedesk_agent.system_proxy")
DETECT = ("usr", "local", "bin", "stagedesk-proxy-detect")
APT = ("etc", "apt", "apt.conf.d", "95stagedesk-proxy")
PROFILE = ("etc", "profile.d", "stagedesk-proxy.sh")
SUDOERS = ("etc", "sudoers.d", "stagedesk-proxy")
NO_PROXY = "localhost,127.0.0.1,::1,.local"


def _detect(url):
    host, port = parse(url)
    # apt runs it as the _apt user, so it lives outside the agent's private directories.
    return ("#!/bin/bash\n"
            "# Written by the Stagedesk agent: prints the proxy while it answers, else DIRECT.\n"
            f"if timeout 2 bash -c ': </dev/tcp/{host}/{port}' 2>/dev/null; then echo {url}; else echo DIRECT; fi\n")


def _apt(detect):
    return ("// Written by the Stagedesk agent: the proxy only while it answers.\n"
            f'Acquire::http::Proxy-Auto-Detect "{detect}";\n'
            f'Acquire::https::Proxy-Auto-Detect "{detect}";\n')


def _profile(detect):
    return ("# Written by the Stagedesk agent: the proxy only while it answers (checked at login).\n"
            f'_stagedesk_proxy="$({detect} 2>/dev/null)"\n'
            'if [ -n "$_stagedesk_proxy" ] && [ "$_stagedesk_proxy" != DIRECT ]; then\n'
            '  export http_proxy="$_stagedesk_proxy" https_proxy="$_stagedesk_proxy"\n'
            '  export HTTP_PROXY="$_stagedesk_proxy" HTTPS_PROXY="$_stagedesk_proxy"\n'
            f'  export no_proxy="{NO_PROXY}" NO_PROXY="{NO_PROXY}"\n'
            "fi\n"
            "unset _stagedesk_proxy\n")


SUDOERS_TEXT = ("# Written by the Stagedesk agent: sudo keeps the proxy of the login shell.\n"
                'Defaults env_keep += "http_proxy https_proxy no_proxy HTTP_PROXY HTTPS_PROXY NO_PROXY"\n')


def _path(paths, parts):
    return paths.root.joinpath(*parts)


def _write(path, text, mode):
    """Return True when the file changed."""
    try:
        if path.read_text(encoding="utf-8") == text and (path.stat().st_mode & 0o777) == mode:
            return False
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, mode)
    os.replace(tmp, path)
    return True


def _write_sudoers(path, runner):
    """A broken sudoers file locks sudo, so visudo checks it before it goes in place."""
    try:
        if path.read_text(encoding="utf-8") == SUDOERS_TEXT:
            return False
    except OSError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("." + path.name + ".tmp")  # sudo skips names with a dot
    tmp.write_text(SUDOERS_TEXT, encoding="utf-8")
    os.chmod(tmp, 0o440)
    result = runner.run(["visudo", "-cf", str(tmp)], timeout=15)
    if result.code != 0:
        log.warning("sudoers file for the proxy rejected by visudo: %s", (result.err or result.out).strip())
        tmp.unlink(missing_ok=True)
        return False
    os.replace(tmp, path)
    return True


def apply(paths, url, runner):
    """Write or remove the files for `url` (http://host:port or empty). Return True when anything changed."""
    files = [_path(paths, p) for p in (DETECT, APT, PROFILE, SUDOERS)]
    if not url or parse(url) is None:
        changed = False
        for path in files:
            if path.exists():
                path.unlink()
                changed = True
        if changed:
            log.info("system-wide proxy removed")
        return changed
    detect_path = "/" + "/".join(DETECT)
    changed = _write(files[0], _detect(url), 0o755)
    changed |= _write(files[1], _apt(detect_path), 0o644)
    changed |= _write(files[2], _profile(detect_path), 0o644)
    changed |= _write_sudoers(files[3], runner)
    if changed:
        log.info("system-wide proxy set to %s", url)
    return changed
