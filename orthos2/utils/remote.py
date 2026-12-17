import logging
import os
import shlex
from typing import List, Optional, Tuple

from orthos2.data.models import ServerConfig
from orthos2.utils.misc import execute

logger = logging.getLogger("utils")


def single_quote(buf: str) -> str:
    r"""
    Put the whole string into single quotes and escape
    single quotes via '\'' to properly pass shell commands via ssh

    @type  buf: string
    @param buf: The string to be escaped.
    @rtype: string
    @return: The input string put in single quotes and containing quotes escaped.
    """
    buf = "'" + buf.replace("'", "'\\''") + "'"
    return buf


def identity_files() -> List[str]:
    """Return the configured key files that exist, empty with the system user."""
    if ServerConfig.ssh.bool_by_key("ssh.use.systemuser"):
        return []
    files = []
    for path in ServerConfig.ssh.get_keys() or []:
        if not path:
            continue
        if os.path.isfile(path):
            files.append(path)
        else:
            logger.debug("Skipping SSH key %s: not an existing file", path)
    return files


def _identity_options() -> str:
    """Return `-i <key> ` for each configured existing key file."""
    return "".join("-i " + shlex.quote(path) + " " for path in identity_files())


def ssh_execute(
    cmd: str, host: str, user: Optional[str] = None, log_error: bool = True
) -> Tuple[List[str], List[str], int]:
    """
    Get the output of a command remotly via SSH.

    :param cmd: The command to execute.
    :param host: The host on which the command should be executed.
    :param user: The username on the host, the configured remote user if `None`.
    :param log_error: If True and ssh returns an error code, the stderr is written to the log.
    :returns: A tuple of (stdout, stderr, return_code).
    """
    if user is None:
        user = ServerConfig.ssh.get_remote_user()
    ssh_command = (
        "ssh -o UserKnownHostsFile=/dev/null "
        "-o StrictHostKeyChecking=no "
        "-o ConnectTimeout=5 "
        + _identity_options()
        + shlex.quote(user + "@" + host)
        + " "
        + single_quote(cmd)
    )
    (stdout, stderr, err) = execute(ssh_command)
    if err and log_error:
        logger.warning("stderr: %s", stderr)
        logger.warning("ssh command: %s", ssh_command)
        logger.warning("stdout: %s", stdout)

    stdout_split = stdout.splitlines()
    stderr_split = stderr.splitlines()
    stdout_split = stdout_split if stdout_split else []
    stderr_split = stderr_split if stderr_split else []

    return stdout_split, stderr_split, err


def scp_execute(source: str, target: str, user: Optional[str] = None) -> int:
    """
    Copy a file via SSH without host key checking.

    :param source: The full path and filename of the source.
    :param target: The full path and filename of the target.
    :param user: The username on the target host, the configured remote user if `None`.
    :returns: 0 if everything went well.
    """
    if user is None:
        user = ServerConfig.ssh.get_remote_user()
    command = (
        "scp -o UserKnownHostsFile=/dev/null "
        "-o StrictHostKeyChecking=no "
        "-o ConnectTimeout=5 "
        "{}{} {}".format(
            _identity_options(), source, shlex.quote("{}@{}".format(user, target))
        )
    )
    return execute(command)[2]
