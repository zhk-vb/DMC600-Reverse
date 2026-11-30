"""Shared DMC-600 XCP measurements and INCA project description."""
import struct
import time

from meter_ascii import SIGNALS, SIGNAL_UNITS, STATUS, measurement_values
from meter_xcp import EVENT_NAMES, EVENT_UNIT, HOST, MAX_CTO, MAX_DTO, PERIODS_MS

ADDRESS = 0x1000  # Logical XCP addresses, independent of Python process memory.
VALUE_SIZE = struct.calcsize("<d")
FRAME = struct.Struct("<" + "d" * len(SIGNALS))
INVALID_FRAME = FRAME.pack(*(STATUS["invalid"] if name == "Status" else float("nan")
                             for name in SIGNALS))


class Snapshot:
    """Keep an immutable measurement that the XCP server can read across threads."""

    def __init__(self):
        self.latest = None

    def update(self, stamp, reading, hold, utc_offset):
        values = measurement_values(reading, hold)
        if utc_offset is not None:
            values["UTC_s"] = stamp + utc_offset
        self.latest = stamp, FRAME.pack(*(values.get(name, float("nan")) for name in SIGNALS))

    def invalidate(self):
        self.latest = None

    def read(self):
        latest = self.latest
        if latest is None or time.monotonic() - latest[0] >= 2:
            return INVALID_FRAME
        return latest[1]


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
