"""Serve live or replayed DMC-600 measurements to a local INCA experiment."""

import argparse
import asyncio
import logging
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from meter_inca import ADDRESS, Snapshot, write_a2l
from meter_xcp import PERIODS_MS, PORT, serve


LOG = logging.getLogger("dmc600.inca")


class Source:
    def __init__(self, query_ms, replay, repeat):
        self.query_ms = query_ms
        self.replay = replay
        self.repeat = repeat
        self.utc_offset = time.time() - time.monotonic()
        self.measurement = Snapshot()
        self.address = ""

    def put(self, event):
        kind, value = event
        if kind == "packet":
            stamp, _, reading, hold = value
            if reading is not None:
                self.measurement.update(stamp, reading, hold,
                                        self.utc_offset if self.replay is None else None)
        elif kind == "device":
            self.address = value
        elif kind == "status":
            LOG.info("%s", value)

    async def run(self, address):
        from threading import Event

        from meter_dashboard import acquire

        self.address = address or ""
        stop = Event()
        while True:
            try:
                await acquire(self.address, self.replay, stop, self,
                              strict_address=bool(self.address),
                              query_interval_ms=lambda: self.query_ms)
            except Exception as error:
                if self.replay is not None:
                    raise
                LOG.warning("BLE: %s", error)
            finally:
                self.measurement.invalidate()
            if self.replay is not None and not self.repeat:
                return
            await asyncio.sleep(1 if self.replay else 2)


async def run(args):
    source = Source(args.ble_query_ms, args.replay, args.loop)
    server = asyncio.create_task(serve(args.port, source.measurement.read, args.a2l.name,
                                       address_base=ADDRESS))
    acquisition = asyncio.create_task(source.run(args.address))
    try:
        if args.replay:
            done, _ = await asyncio.wait((server, acquisition),
                                         return_when=asyncio.FIRST_COMPLETED)
            if acquisition in done:
                await acquisition
            await server
        else:
            await asyncio.gather(server, acquisition)
    finally:
        for task in (acquisition, server):
            task.cancel()
        await asyncio.gather(acquisition, server, return_exceptions=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    input_source = parser.add_mutually_exclusive_group()
    input_source.add_argument("--address", help="BLE address of a specific meter")
    input_source.add_argument("--replay", type=Path, help="Replay a local dashboard capture CSV")
    parser.add_argument("--loop", action="store_true", help="Repeat playback until stopped")
    parser.add_argument("--port", type=int, default=PORT, help="Local TCP port (default: %(default)s)")
    parser.add_argument("--ble-query-ms", type=int, choices=PERIODS_MS, default=200)
    parser.add_argument("--a2l", type=Path, default=Path("DMC600.a2l"))
    parser.add_argument("--a2l-only", action="store_true", help="Write the A2L and exit")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be in 1..65535")
    if args.replay is not None and not args.replay.is_file():
        parser.error(f"Capture file does not exist: {args.replay}")
    if args.loop and args.replay is None:
        parser.error("--loop requires --replay")
    if args.a2l.suffix.lower() != ".a2l":
        parser.error("--a2l must end in .a2l")
    if args.replay and args.a2l.resolve() == args.replay.resolve():
        parser.error("--a2l and --replay must be different files")
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(message)s")
    try:
        write_a2l(args.a2l, args.port)
        LOG.info("A2L: %s", args.a2l.resolve())
        if not args.a2l_only:
            asyncio.run(run(args))
    except KeyboardInterrupt:
        return 0
    except (OSError, RuntimeError, ValueError) as error:
        LOG.error("%s", error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
