#!/usr/bin/env python3
'''PC check tool for the 7941W dual-band RFID reader/writer over a USB-UART adapter.

Wiring (7941W -> USB-UART adapter):
  5V  -> +5V
  GND -> GND
  TX  -> RX of the adapter
  RX  -> TX of the adapter
  IO  -> unconnected
Baud: 115200, 8N1.

Usage:
  python tools/check_7941w.py COM3
'''
import sys
import time
import serial

BAUD = 115200


def xor_checksum(body: bytes) -> int:
    x = 0
    for b in body:
        x ^= b
    return x


def build(addr: int, cmd: int, data: bytes = None) -> bytes:
    if data is None:
        data = bytes()
    body = bytes([addr, cmd, len(data)]) + data
    return bytes([0xAB, 0xBA]) + body + bytes([xor_checksum(body)])


def read_frame(ser, timeout=2.0):
    ser.timeout = 0.1
    start = time.time()
    buf = bytearray()
    while time.time() - start < timeout:
        b = ser.read(1)
        if not b:
            continue
        buf += b
        if len(buf) == 2 and bytes(buf) != bytes([0xCD, 0xDC]):
            buf = bytearray()
            continue
        if len(buf) >= 5:
            length = buf[4]
            if len(buf) >= 6 + length:
                x = 0
                for i in range(2, 5 + length):
                    x ^= buf[i]
                if x != buf[5 + length]:
                    buf = bytearray()
                    continue
                return bytes(buf)
        if len(buf) > 64:
            buf = bytearray()
    return bytes()


def show_frame(frame: bytes) -> None:
    if not frame:
        print('No response (check wiring / power).')
        return
    cmd = frame[3]
    length = frame[4]
    data = frame[5:5 + length]
    if cmd == 0x81:
        status = 'OK'
    elif cmd == 0x80:
        status = 'FAIL'
    else:
        status = 'cmd 0x%02X' % cmd
    print('Response: ' + status + ', ' + str(length) + ' data bytes: ' + data.hex(' ').upper())


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 1
    port = sys.argv[1]
    ser = serial.Serial(port, BAUD, timeout=0.1)
    time.sleep(0.2)
    ser.reset_input_buffer()
    print('Opened ' + port + ' @ ' + str(BAUD) + ' 8N1')
    print('Place a card on the antenna, then:')
    print('  1) read ID (125 kHz EM4100)')
    print('  2) write last ID to T5577')
    print('  q) quit')
    last_id = None
    while True:
        choice = input('> ').strip().lower()
        if choice in ('q', 'quit', ''):
            break
        if choice == '1':
            ser.write(build(0x00, 0x15))
            frame = read_frame(ser)
            show_frame(frame)
            if frame and frame[3] == 0x81 and frame[4] == 5:
                last_id = frame[5:10]
                print('ID captured.')
        elif choice == '2':
            if last_id is None:
                print('Read an ID first (option 1).')
                continue
            print('Place a blank T5577 on the antenna, then press Enter to write...')
            input()
            ser.write(build(0x00, 0x16, last_id))
            frame = read_frame(ser)
            show_frame(frame)
        else:
            print('Unknown option.')
    ser.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())