"""Verify the experimental bridge over a real TCP stream."""

import asyncio
import math
import socket
import struct
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from meter_inca import ADDRESS, SIGNALS, Snapshot, VALUE_SIZE
from meter_protocol import Measurement
from meter_xcp import EVENT_NAMES, HEADER, HOST, serve


async def verify(port):
    source = Snapshot()
    reading = Measurement(1, 12.5, 2, 2, 1, b"", b"")
    stamp = time.monotonic()
    offset = time.time() - stamp
    source.update(stamp, reading, False, offset)
    memory = struct.unpack("<" + "d" * len(SIGNALS), source.read())
    assert memory[SIGNALS.index("Voltage_V")] == 12.5
    assert memory[SIGNALS.index("Mode")] == 1
    assert memory[SIGNALS.index("Status")] == 0
    assert memory[SIGNALS.index("Hold")] == 0
    assert math.isfinite(memory[SIGNALS.index("UTC_s")])

    server = asyncio.create_task(serve(port, source.read, "DMC600.a2l", address_base=ADDRESS))
    writer = None
    try:
        for attempt in range(20):
            try:
                reader, writer = await asyncio.open_connection(HOST, port)
                break
            except ConnectionRefusedError:
                if server.done():
                    await server
                if attempt == 19:
                    raise
                await asyncio.sleep(0.05)

        tx_counter = rx_counter = 0

        async def receive():
            nonlocal rx_counter
            header = await asyncio.wait_for(reader.readexactly(HEADER.size), 1)
            length, counter = HEADER.unpack(header)
            assert counter == rx_counter
            rx_counter += 1
            return await asyncio.wait_for(reader.readexactly(length), 1)

        async def command(payload, expected=b"\xff"):
            nonlocal tx_counter
            if isinstance(payload, str):
                payload = bytes.fromhex(payload)
            frame = HEADER.pack(len(payload), tx_counter) + payload
            tx_counter += 1
            writer.write(frame[:3])
            await writer.drain()
            writer.write(frame[3:])
            await writer.drain()
            response = await receive()
            assert response == expected, (payload.hex(), response.hex(), expected.hex())

        await command("ff00", bytes.fromhex("ff04004000010101"))
        await command("da", bytes.fromhex("ff11020002000040"))
        await command("d9", bytes.fromhex("ff01f801006c0100"))
        await command("f0", bytes.fromhex("fe20"))  # Calibrating is unavailable.
        for index, name in enumerate(EVENT_NAMES):
            await command(struct.pack("<BBH", 0xD7, 0, index),
                          bytes((0xFF, 0x84, 2, len(name), (20, 50)[index], 7, 0)))
            await command(bytes((0xF5, len(name))), b"\xff" + name.encode())

        source.update(stamp - 3, reading, False, offset)
        await command(struct.pack("<BBBBI", 0xF4, 8, 0, 0,
                                  ADDRESS + SIGNALS.index("Status") * VALUE_SIZE),
                      b"\xff" + struct.pack("<d", 2))
        source.update(stamp, reading, False, offset)
        await command("d6")
        await command("d5000200")
        await command("d400000001")
        await command("d400010001")
        for index in range(2):
            await command(struct.pack("<BBHBB", 0xD3, 0, index, 0, len(SIGNALS)))
            await command(struct.pack("<BBHBB", 0xE2, 0, index, 0, 0))
            for offset in range(len(SIGNALS)):
                await command(struct.pack("<BBBBI", 0xE1, 0xFF, 8, 0,
                                          ADDRESS + offset * VALUE_SIZE))
            await command(struct.pack("<BBHHBB", 0xE0, 0x10, index, index, 1, 0))
            await command(struct.pack("<BBH", 0xDE, 2, index), b"\xff\x00")
        await command("dd01")

        timestamps = [[], []]
        payload_format = struct.Struct("<BBI" + "d" * len(SIGNALS))
        while min(map(len, timestamps)) < 3:
            odt, daq, stamp, *values = payload_format.unpack(await receive())
            assert odt == 0
            for expected, actual in zip(memory, values):
                assert math.isnan(actual) if math.isnan(expected) else actual == expected
            timestamps[daq].append(stamp)
        for stamps, period in zip(timestamps, (200, 500)):
            assert all(abs(((b - a) & 0xFFFFFFFF) - period) < 100
                       for a, b in zip(stamps, stamps[1:]))
        await command("dd00")
        await command("fe")
        await command("ff00", bytes.fromhex("ff04004000010101"))
        await command("fd", bytes.fromhex("ff0000000000"))
    finally:
        if writer is not None:
            writer.close()
            await writer.wait_closed()
        server.cancel()
        await asyncio.gather(server, return_exceptions=True)


if __name__ == "__main__":
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    asyncio.run(verify(port))
    print("XCP TCP, 12 channels and 200/500 ms DAQ: PASS")
