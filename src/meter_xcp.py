"""Read-only XCP 1.0 on TCP for the DMC-600 measurement bridge."""

import asyncio
import logging
import struct
import time
from dataclasses import dataclass, field


HOST = "127.0.0.1"
PORT = 15555
PERIODS_MS = (200, 500)
EVENT_NAMES = tuple(f"DMC600_{period}ms" for period in PERIODS_MS)
EVENT_UNIT = 7  # 10 ms
MAX_CTO = 64
MAX_DTO = 256
MAX_ODTS = 32
MAX_ENTRIES = 32
HEADER = struct.Struct("<HH")
OK = b"\xff"
LOG = logging.getLogger(__name__)


class CommandError(Exception):
    pass


def require(condition, error=0x22):
    if not condition:
        raise CommandError(error)


def clock_ms():
    return (time.monotonic_ns() // 1_000_000) & 0xFFFFFFFF


@dataclass
class DaqList:
    odts: list = field(default_factory=list)
    event: int | None = None
    selected: bool = False
    due: float | None = None


class Session:
    def __init__(self, snapshot, a2l_name, address_base):
        self.snapshot = snapshot
        self.a2l_name = a2l_name
        self.address_base = address_base
        self.connected = False
        self.reset()

    def reset(self):
        self.lists = []
        self.pointer = None
        self.mta = 0
        self.upload_text = None
        self.allocation = 0

    def command(self, packet, now):
        command = packet[0]
        try:
            if command == 0xFF:  # CONNECT
                require(len(packet) == 2 and packet[1] == 0, 0x21)
                self.reset()
                self.connected = True
                return struct.pack("<BBBBHBB", 0xFF, 0x04, 0, MAX_CTO, MAX_DTO, 1, 1)
            if command == 0xFC:  # SYNCH
                return b"\xfe\x00"
            require(self.connected, 0x29)
            return self.execute(command, packet, now)
        except struct.error:
            return b"\xfe\x21"
        except CommandError as error:
            return bytes((0xFE, error.args[0]))

    def execute(self, command, packet, now):
        if command == 0xFE:  # DISCONNECT
            self.connected = False
            self.reset()
        elif command == 0xFD:  # GET_STATUS
            running = any(daq.due is not None for daq in self.lists)
            return bytes((0xFF, 0x40 if running else 0, 0, 0, 0, 0))
        elif command == 0xFA:  # GET_ID, transferred using UPLOAD
            _, kind = struct.unpack("<BB", packet)
            names = {0: "DMC600", 1: self.a2l_name, 2: self.a2l_name}
            require(kind in names)
            self.upload_text = names[kind].encode("ascii", errors="replace")
            self.mta = 0
            return struct.pack("<B3xI", 0xFF, len(self.upload_text))
        elif command == 0xF6:  # SET_MTA
            extension, self.mta = struct.unpack("<3xBI", packet)
            require(extension == 0)
            self.upload_text = None
        elif command in (0xF5, 0xF4):  # UPLOAD / SHORT_UPLOAD
            if command == 0xF4:
                size, extension, address = struct.unpack("<xBxBI", packet)
                require(extension == 0)
                data = self.snapshot()
            else:
                _, size = struct.unpack("<BB", packet)
                address = self.mta
                data = self.snapshot() if self.upload_text is None else self.upload_text
            if command == 0xF4 or self.upload_text is None:
                address -= self.address_base
            require(0 < size < MAX_CTO and 0 <= address <= len(data) - size)
            if command == 0xF5:
                self.mta += size
            return OK + data[address:address + size]
        elif command == 0xDA:  # GET_DAQ_PROCESSOR_INFO
            # Dynamic DAQ, timestamps, relative ODT byte and DAQ list byte.
            return struct.pack("<BBHHBB", 0xFF, 0x11, len(PERIODS_MS), len(PERIODS_MS), 0, 0x40)
        elif command == 0xD9:  # GET_DAQ_RESOLUTION_INFO
            return struct.pack("<BBBBBBH", 0xFF, 1, 248, 1, 0, 0x6C, 1)
        elif command == 0xD7:  # GET_DAQ_EVENT_INFO
            event, = struct.unpack("<2xH", packet)
            require(event < len(PERIODS_MS))
            self.upload_text = EVENT_NAMES[event].encode("ascii")
            self.mta = 0
            return bytes((0xFF, 0x84, len(PERIODS_MS), len(self.upload_text),
                          PERIODS_MS[event] // 10, EVENT_UNIT, 0))
        elif command == 0xDC:  # GET_DAQ_CLOCK
            return struct.pack("<B3xI", 0xFF, clock_ms())
        elif command == 0xD6:  # FREE_DAQ
            self.lists.clear()
            self.pointer = None
            self.allocation = 1
        elif command in (0xD5, 0xD4, 0xD3):
            self.allocate(command, packet)
        elif command == 0xE2:  # SET_DAQ_PTR
            index, odt, entry = struct.unpack("<2xHBB", packet)
            daq = self.get_list(index)
            require(odt < len(daq.odts) and entry < len(daq.odts[odt]))
            require(daq.due is None, 0x11)
            self.pointer = (index, odt, entry)
        elif command == 0xE1:  # WRITE_DAQ
            bit, size, extension, address = struct.unpack("<xBBBI", packet)
            require(self.pointer is not None, 0x29)
            require(bit == 0xFF and extension == 0 and 0 < size <= 248)
            address -= self.address_base
            require(0 <= address <= len(self.snapshot()) - size)
            index, odt, entry = self.pointer
            daq = self.get_list(index)
            require(daq.due is None, 0x11)
            entries = daq.odts[odt]
            require(entry < len(entries))
            entries[entry] = (address, size)
            self.pointer = (index, odt, entry + 1)
        elif command == 0xE0:  # SET_DAQ_LIST_MODE
            mode, index, event, prescaler, _ = struct.unpack("<xBHHBB", packet)
            daq = self.get_list(index)
            require(daq.due is None, 0x11)
            require(mode in (0, 0x10) and event < len(PERIODS_MS) and prescaler == 1)
            daq.event = event
        elif command == 0xDF:  # GET_DAQ_LIST_MODE
            index, = struct.unpack("<2xH", packet)
            daq = self.get_list(index)
            flags = 0x10 | (1 if daq.selected else 0) | (0x40 if daq.due is not None else 0)
            return struct.pack("<BB2xHBB", 0xFF, flags, daq.event or 0, 1, 0)
        elif command == 0xDE:  # START_STOP_DAQ_LIST
            mode, index = struct.unpack("<xBH", packet)
            daq = self.get_list(index)
            require(mode in (0, 1, 2))
            if mode == 0:
                daq.due = None
                daq.selected = False
            else:
                self.check_ready(daq)
                if mode == 1:
                    daq.due = now
                daq.selected = mode == 2
            return b"\xff\x00"  # ODT numbering starts at zero for each DAQ list.
        elif command == 0xDD:  # START_STOP_SYNCH
            _, mode = struct.unpack("<BB", packet)
            require(mode in (0, 1, 2))
            for daq in self.lists:
                if mode == 0 or daq.selected:
                    daq.due = now if mode == 1 else None
                    daq.selected = False
        else:
            LOG.debug("Unsupported XCP command 0x%02X", command)
            raise CommandError(0x20)
        return OK

    def get_list(self, index):
        require(index < len(self.lists))
        return self.lists[index]

    def allocate(self, command, packet):
        if command == 0xD5:  # ALLOC_DAQ
            count, = struct.unpack("<2xH", packet)
            require(self.allocation == 1, 0x29)
            require(0 < count <= len(PERIODS_MS), 0x30)
            self.lists = [DaqList() for _ in range(count)]
            self.allocation = 2
        elif command == 0xD4:  # ALLOC_ODT
            index, count = struct.unpack("<2xHB", packet)
            daq = self.get_list(index)
            require(self.allocation == 2 and not daq.odts, 0x29)
            require(0 < count <= MAX_ODTS, 0x30)
            daq.odts = [[] for _ in range(count)]
        else:  # ALLOC_ODT_ENTRY
            index, odt, count = struct.unpack("<2xHBB", packet)
            daq = self.get_list(index)
            require(odt < len(daq.odts))
            require(self.allocation in (2, 3) and not daq.odts[odt], 0x29)
            require(0 < count <= MAX_ENTRIES, 0x30)
            daq.odts[odt] = [None] * count
            self.allocation = 3

    @staticmethod
    def check_ready(daq):
        require(daq.event is not None and daq.odts, 0x2A)
        for index, entries in enumerate(daq.odts):
            require(entries and all(entry is not None for entry in entries), 0x2A)
            require(sum(size for _, size in entries) + (6 if index == 0 else 2) <= MAX_DTO,
                    0x2A)

    def samples(self, now):
        memory = self.snapshot()
        timestamp = struct.pack("<I", clock_ms())
        for number, daq in enumerate(self.lists):
            if daq.due is None or now < daq.due:
                continue
            period = PERIODS_MS[daq.event] / 1000
            # Skip missed periods so a delayed loop cannot create a burst of old samples.
            daq.due += (int((now - daq.due) / period) + 1) * period
            for odt, entries in enumerate(daq.odts):
                header = bytes((odt, number)) + (timestamp if odt == 0 else b"")
                yield header + b"".join(memory[address:address + size] for address, size in entries)


async def serve(port, snapshot, a2l_name, *, address_base, on_listening=None):
    clients = set()

    async def handle(reader, writer):
        if clients:
            writer.close()
            await writer.wait_closed()
            return
        task = asyncio.current_task()
        clients.add(task)
        session = Session(snapshot, a2l_name, address_base)
        loop = asyncio.get_running_loop()
        counter = 0

        def send(payload):
            nonlocal counter
            writer.write(HEADER.pack(len(payload), counter) + payload)
            counter = (counter + 1) & 0xFFFF

        async def receive():
            length, _ = HEADER.unpack(await reader.readexactly(HEADER.size))
            if not 0 < length <= MAX_CTO:
                raise ValueError(f"Invalid XCP packet length: {length}")
            return await reader.readexactly(length)

        incoming = asyncio.create_task(receive())
        try:
            while True:
                deadlines = [daq.due for daq in session.lists if daq.due is not None]
                timeout = max(0, min(deadlines) - loop.time()) if deadlines else None
                done, _ = await asyncio.wait((incoming,), timeout=timeout)
                if done:
                    send(session.command(incoming.result(), loop.time()))
                    incoming = asyncio.create_task(receive())
                for sample in session.samples(loop.time()):
                    send(sample)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError, ValueError) as error:
            LOG.debug("XCP session closed: %s", error)
        finally:
            incoming.cancel()
            await asyncio.gather(incoming, return_exceptions=True)
            writer.close()
            clients.discard(task)

    server = await asyncio.start_server(handle, HOST, port)
    async with server:
        try:
            LOG.info("XCP/TCP: %s:%s", HOST, port)
            if on_listening is not None:
                on_listening()
            await server.serve_forever()
        finally:
            for task in tuple(clients):
                task.cancel()
            await asyncio.gather(*clients, return_exceptions=True)
