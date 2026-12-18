"""Initialize a mounted data volume and permanently drop root before starting Python."""

import os
import sys
from pathlib import Path

if __name__ == "__main__":
    os.umask(0o077)
    data = Path("/data/desk")
    if os.environ.get("DESK_DATA") != str(data):
        raise SystemExit("Mount the persistent service volume at /data.")
    if os.getenv("RAILWAY_PROJECT_ID"):
        if os.getenv("RAILWAY_VOLUME_MOUNT_PATH") != "/data":
            raise SystemExit("Attach a Railway volume at /data before starting Practice Desk.")
        if os.environ.get("COOKIE_SECURE") != "1":
            raise SystemExit("Secure cookies are required on Railway.")
    data.mkdir(mode=0o700, parents=True, exist_ok=True)
    if data.is_symlink() or not data.is_dir():
        raise SystemExit("Invalid storage directory.")
    if os.geteuid() == 0:
        os.chown(data, 10001, 10001, follow_symlinks=False)
        os.setgroups([])
        os.setgid(10001)
        os.setuid(10001)
    data.chmod(0o700)
    os.environ["HOME"] = str(data)
    os.execvp(sys.argv[1], sys.argv[1:])
