"""Install a trusted native app on a CoreFW controller."""

import argparse
import json
import sys
from pathlib import Path

from capp import parse
from corefw import connect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--device", help="lppmk3, lpx, mini, lpp, mk2")
    parser.add_argument("--port", help="exact MIDI output name")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    blob = args.file.read_bytes()
    parse(blob)

    def preview(report):
        if not args.json:
            print(
                f"{report['device']['name']}  {report['usage']['available']} B free, "
                f"{report['blocks']} blocks needed, {report['spare_blocks']} spare during commit"
            )
            if report["update_space_low"]:
                print(
                    "Warning: another atomic replacement may require more space.",
                    file=sys.stderr,
                )

    with connect(args.device, args.port) as client:
        result = client.install(blob, args.check, preview)
    print(
        json.dumps(result)
        if args.json
        else "{status} {path} ({size} B)".format(**result)
    )
    return int(result["status"] == "BUSY")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError) as error:
        raise SystemExit(f"send: {error}")
