"""Repair only the three XDG base directories in the installed desktop account."""
import os
import pwd
import stat


def repair_directory(home, name, uid, gid):
    try:
        os.mkdir(name, 0o700, dir_fd=home)
    except FileExistsError:
        pass
    fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=home)
    try:
        info = os.fstat(fd)
        if info.st_dev != os.fstat(home).st_dev or info.st_uid not in (0, uid):
            raise ValueError("unexpected desktop directory owner or filesystem")
        if info.st_uid == 0:
            os.fchmod(fd, 0o700)
            os.fchown(fd, uid, gid)
        elif stat.S_IMODE(info.st_mode) & 0o700 != 0o700:
            os.fchmod(fd, stat.S_IMODE(info.st_mode) | 0o700)
    finally:
        os.close(fd)


if __name__ == "__main__":
    account = pwd.getpwnam("claude")
    if account.pw_dir != "/home/claude" or not account.pw_uid:
        raise ValueError("unexpected desktop account")
    home = os.open(account.pw_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if os.fstat(home).st_uid != account.pw_uid:
            raise ValueError("unexpected home owner")
        for directory in (".config", ".local", ".cache"):
            repair_directory(home, directory, account.pw_uid, account.pw_gid)
    finally:
        os.close(home)
