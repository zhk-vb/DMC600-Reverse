"""Serve live or replayed DMC-600 measurements to a local INCA experiment."""

import argparse
import asyncio
import logging
import struct
import sys
import time
from pathlib import Path

from xcp import EVENT_NAMES, EVENT_UNIT, HOST, MAX_CTO, MAX_DTO, PERIODS_MS, PORT, serve

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from meter_ascii import SIGNALS, SIGNAL_UNITS, STATUS, measurement_values


ADDRESS = 0x1000  # Logical XCP addresses, independent of Python process memory.
VALUE_SIZE = struct.calcsize("<d")
LOG = logging.getLogger("dmc600.inca")

# A2ML for the subset of standard XCP IF_DATA emitted below.
A2ML = """
  /begin A2ML
    taggedstruct XcpCommon {
        block "PROTOCOL_LAYER" struct {
          uint; uint; uint; uint; uint; uint; uint; uint; uchar; uint;
          enum { "BYTE_ORDER_MSB_LAST" = 0 };
          enum { "ADDRESS_GRANULARITY_BYTE" = 1 };
          taggedstruct {
            ("OPTIONAL_CMD" enum {
              "GET_ID" = 250, "SET_MTA" = 246, "UPLOAD" = 245, "SHORT_UPLOAD" = 244,
              "SET_DAQ_PTR" = 226, "WRITE_DAQ" = 225, "SET_DAQ_LIST_MODE" = 224,
              "GET_DAQ_LIST_MODE" = 223, "START_STOP_DAQ_LIST" = 222,
              "START_STOP_SYNCH" = 221, "GET_DAQ_CLOCK" = 220,
              "GET_DAQ_PROCESSOR_INFO" = 218, "GET_DAQ_RESOLUTION_INFO" = 217,
              "GET_DAQ_EVENT_INFO" = 215, "FREE_DAQ" = 214, "ALLOC_DAQ" = 213,
              "ALLOC_ODT" = 212, "ALLOC_ODT_ENTRY" = 211
            })*;
          };
        };
        block "DAQ" struct {
          enum { "DYNAMIC" = 1 }; uint; uint; uchar;
          enum { "OPTIMISATION_TYPE_DEFAULT" = 0 };
          enum { "ADDRESS_EXTENSION_FREE" = 0 };
          enum { "IDENTIFICATION_FIELD_TYPE_RELATIVE_BYTE" = 1 };
          enum { "GRANULARITY_ODT_ENTRY_SIZE_DAQ_BYTE" = 1 }; uchar;
          enum { "NO_OVERLOAD_INDICATION" = 0 };
          taggedstruct {
            block "TIMESTAMP_SUPPORTED" struct {
              uint; enum { "SIZE_DWORD" = 4 }; enum { "UNIT_1MS" = 6 };
              taggedstruct { "TIMESTAMP_FIXED"; };
            };
            (block "EVENT" struct {
              char[101]; char[9]; uint; enum { "DAQ" = 1 };
              uchar; uchar; uchar; uchar;
            })*;
          };
        };
        block "DAQ_EVENT" taggedunion {
          "VARIABLE" taggedstruct {
            block "AVAILABLE_EVENT_LIST" taggedstruct { ("EVENT" uint)*; };
            block "DEFAULT_EVENT_LIST" taggedstruct { ("EVENT" uint)*; };
          };
        };
    };
    block "IF_DATA" taggedunion if_data {
      "XCP" struct {
        taggedstruct XcpCommon;
        taggedstruct {
          block "XCP_ON_TCP_IP" struct {
            uint; uint; taggedunion { "ADDRESS" char[15]; };
            taggedstruct XcpCommon;
          };
        };
      };
    };
  /end A2ML
"""


def write_a2l(path, port):
    events = "\n".join(
        f'      /begin EVENT "{name}" "{period}ms" {index} DAQ '
        f'{len(PERIODS_MS)} {period // 10} {EVENT_UNIT} 0 /end EVENT'
        for index, (period, name) in enumerate(zip(PERIODS_MS, EVENT_NAMES))
    )
    measurements = []
    available_events = " ".join(f"EVENT {index}" for index in range(len(PERIODS_MS)))
    for index, name in enumerate(SIGNALS):
        method = "NO_COMPU_METHOD"
        if unit := SIGNAL_UNITS.get(name):
            method = f"Unit_{name}"
            measurements.append(
                f'  /begin COMPU_METHOD {method} "" IDENTICAL "%16.6" "{unit}"\n'
                "  /end COMPU_METHOD"
            )
        limits = {"Status": "0 2", "Hold": "0 1", "Mode": "0 255",
                  "UTC_s": "0 1e12"}.get(name, "-1e12 1e12")
        measurements.append(
            f'  /begin MEASUREMENT DMC600_{name} "{name}" FLOAT64_IEEE {method} 0 0 {limits}\n'
            f"    ECU_ADDRESS 0x{ADDRESS + index * VALUE_SIZE:08X}\n"
            "    /begin IF_DATA XCP\n"
            "      /begin DAQ_EVENT VARIABLE\n"
            f"        /begin AVAILABLE_EVENT_LIST {available_events} /end AVAILABLE_EVENT_LIST\n"
            "        /begin DEFAULT_EVENT_LIST EVENT 1 /end DEFAULT_EVENT_LIST\n"
            "      /end DAQ_EVENT\n"
            "    /end IF_DATA\n"
            "  /end MEASUREMENT"
        )
    channels = "\n".join(measurements)
    path.write_text(f"""ASAP2_VERSION 1 61
/begin PROJECT DMC600 "DMC-600 INCA experiment"
  /begin HEADER ""
    VERSION "1.0"
    PROJECT_NO DMC600
  /end HEADER

/begin MODULE DMC600 "Read-only XCP measurement"
{A2ML}
  /begin MOD_COMMON ""
    BYTE_ORDER MSB_LAST
    ALIGNMENT_FLOAT64_IEEE 1
  /end MOD_COMMON
  /begin IF_DATA XCP
    /begin PROTOCOL_LAYER
      0x0100 1000 2000 0 0 0 0 0 {MAX_CTO} {MAX_DTO}
      BYTE_ORDER_MSB_LAST ADDRESS_GRANULARITY_BYTE
      OPTIONAL_CMD GET_ID
      OPTIONAL_CMD SET_MTA
      OPTIONAL_CMD UPLOAD
      OPTIONAL_CMD SHORT_UPLOAD
      OPTIONAL_CMD SET_DAQ_PTR
      OPTIONAL_CMD WRITE_DAQ
      OPTIONAL_CMD SET_DAQ_LIST_MODE
      OPTIONAL_CMD GET_DAQ_LIST_MODE
      OPTIONAL_CMD START_STOP_DAQ_LIST
      OPTIONAL_CMD START_STOP_SYNCH
      OPTIONAL_CMD GET_DAQ_CLOCK
      OPTIONAL_CMD GET_DAQ_PROCESSOR_INFO
      OPTIONAL_CMD GET_DAQ_RESOLUTION_INFO
      OPTIONAL_CMD GET_DAQ_EVENT_INFO
      OPTIONAL_CMD FREE_DAQ
      OPTIONAL_CMD ALLOC_DAQ
      OPTIONAL_CMD ALLOC_ODT
      OPTIONAL_CMD ALLOC_ODT_ENTRY
    /end PROTOCOL_LAYER
    /begin DAQ
      DYNAMIC {len(PERIODS_MS)} {len(PERIODS_MS)} 0 OPTIMISATION_TYPE_DEFAULT ADDRESS_EXTENSION_FREE
      IDENTIFICATION_FIELD_TYPE_RELATIVE_BYTE GRANULARITY_ODT_ENTRY_SIZE_DAQ_BYTE
      248 NO_OVERLOAD_INDICATION
      /begin TIMESTAMP_SUPPORTED 1 SIZE_DWORD UNIT_1MS TIMESTAMP_FIXED /end TIMESTAMP_SUPPORTED
{events}
    /end DAQ
    /begin XCP_ON_TCP_IP
      0x0100 {port} ADDRESS "{HOST}"
    /end XCP_ON_TCP_IP
  /end IF_DATA
{channels}
/end MODULE
/end PROJECT
""", encoding="ascii")


class Source:
    def __init__(self, query_ms, replay, repeat):
        self.query_ms = query_ms
        self.replay = replay
        self.repeat = repeat
        self.stale_after = max(2, 4 * query_ms / 1000)
        self.utc_offset = time.time() - time.monotonic()
        self.stamp = None
        self.values = {}
        self.address = ""

    def put(self, event):
        kind, value = event
        if kind == "packet":
            stamp, _, reading, hold = value
            if reading is not None:
                self.stamp = stamp
                self.values = measurement_values(reading, hold)
                if self.replay is None:
                    self.values["UTC_s"] = stamp + self.utc_offset
        elif kind == "device":
            self.address = value
        elif kind == "status":
            LOG.info("%s", value)

    def snapshot(self):
        values = self.values
        if self.stamp is None or time.monotonic() - self.stamp >= self.stale_after:
            values = {"Status": STATUS["invalid"]}
        return struct.pack("<" + "d" * len(SIGNALS),
                           *(values.get(name, float("nan")) for name in SIGNALS))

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
                self.stamp = None
            if self.replay is not None and not self.repeat:
                return
            await asyncio.sleep(1 if self.replay else 2)


async def run(args):
    source = Source(args.ble_query_ms, args.replay, args.loop)
    server = asyncio.create_task(serve(args.port, source.snapshot, args.a2l.name,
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
