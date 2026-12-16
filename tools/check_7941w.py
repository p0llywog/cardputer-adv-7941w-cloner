#!/usr/bin/env python3
'''7941W dual-band RFID reader/writer — desktop tool.

Works over a USB-UART adapter with the 7941W module:
  125 kHz:  EM4100 read (0x15), T5577 write (0x16)
  13.56 MHz: Mifare Classic UID read/write, block read/write, full 1K dump/clone

Wiring (7941W -> USB-UART adapter):
  5V  -> +5V
  GND -> GND
  TX  -> RX (adapter)
  RX  -> TX (adapter)
  IO  -> unconnected

Examples:
  python tools/check_7941w.py COM3                     # interactive menu
  python tools/check_7941w.py COM3 --read-id           # read 125 kHz EM4100 ID
  python tools/check_7941w.py COM3 --write-id 2E00B6A302      # write T5577
  python tools/check_7941w.py COM3 --read-uid          # read Mifare UID
  python tools/check_7941w.py COM3 --dump dump.mfd --key FFFFFFFFFFFF
  python tools/check_7941w.py COM3 --clone dump.mfd --key FFFFFFFFFFFF

Dump files are raw 1024-byte images (64 blocks * 16 bytes), no header.
Requires: pip install pyserial
'''

import argparse
import sys
import time

import serial

DEFAULT_BAUD = 115200
DEFAULT_KEY = 'FFFFFFFFFFFF'
MIFARE_1K_BLOCKS = 64
COMMON_KEYS = [
    'FFFFFFFFFFFF', 'A0A1A2A3A4A5', 'B0B1B2B3B4B5', 'D3F7D3F7D3F7',
    '4D3A99C351DD', '1A982C7E459A', 'AABBCCDDEEFF', '000000000000',
]


def hexstr(data):
    return data.hex(' ').upper() if data else '(empty)'


def parse_hex(text):
    cleaned = text.replace(' ', '').replace(':', '').replace('-', '')
    return bytes.fromhex(cleaned)


class Rfid7941W:
    def __init__(self, ser):
        self.ser = ser

    @staticmethod
    def xor(body):
        result = 0
        for b in body:
            result ^= b
        return result

    def send(self, command, data=b''):
        body = bytes([0x00, command, len(data)]) + data
        frame = bytes([0xAB, 0xBA]) + body + bytes([self.xor(body)])
        self.ser.reset_input_buffer()
        self.ser.write(frame)
        return frame

    def recv(self, timeout=2.0):
        self.ser.timeout = 0.1
        start = time.time()
        buf = bytearray()
        while time.time() - start < timeout:
            b = self.ser.read(1)
            if not b:
                continue
            buf += b
            if len(buf) == 2 and bytes(buf) != bytes([0xCD, 0xDC]):
                buf = bytearray()
                continue
            if len(buf) >= 5:
                length = buf[4]
                if len(buf) >= 6 + length:
                    checksum = 0
                    for i in range(2, 5 + length):
                        checksum ^= buf[i]
                    if checksum != buf[5 + length]:
                        buf = bytearray()
                        continue
                    return buf[3], bytes(buf[5:5 + length])
            if len(buf) > 4096:
                buf = bytearray()
        return None, None

    def cmd(self, command, data=b'', timeout=2.0):
        self.send(command, data)
        return self.recv(timeout)

    # ---- 125 kHz ----
    def read_id_125(self):
        return self.cmd(0x15)

    def write_t5577(self, id5):
        return self.cmd(0x16, id5)

    # ---- 13.56 MHz ----
    def read_uid(self):
        return self.cmd(0x10)

    def write_uid(self, uid4):
        return self.cmd(0x11, uid4)

    def read_block(self, sector, block, key):
        return self.cmd(0x12, bytes([sector, block, 0x0A]) + key)

    def write_block(self, sector, block, data16, key):
        return self.cmd(0x13, bytes([sector, block, 0x0A]) + key + data16)

    def read_all(self, key):
        return self.cmd(0x17, bytes([0x0A]) + key, timeout=6.0)


def is_ok(status):
    return status == 0x81


def show_result(tag, result):
    status, data = result
    if is_ok(status):
        print(tag + ' OK: ' + hexstr(data))
    elif status is None:
        print(tag + ' NO RESPONSE')
    else:
        print(tag + ' FAIL (0x%02X)' % status)
    return status, data


def dump_mifare(rfid, key, verbose=True):
    dump = bytearray(MIFARE_1K_BLOCKS * 16)
    failed = []
    for sector in range(16):
        for block in range(4):
            status, data = rfid.read_block(sector, block, key)
            if not is_ok(status) or len(data) < 18:
                failed.append((sector, block))
                continue
            offset = sector * 64 + block * 16
            dump[offset:offset + 16] = data[2:18]
            if verbose:
                print('  S%02d B%d  %s' % (sector, block, hexstr(data[2:18])))
    return bytes(dump), failed


def clone_mifare(rfid, dump, key):
    if len(dump) != MIFARE_1K_BLOCKS * 16:
        raise ValueError('dump must be exactly 1024 bytes')
    uid4 = dump[0:4]
    print('Writing UID ' + hexstr(uid4))
    status, _ = rfid.write_uid(uid4)
    print('  UID: ' + ('OK' if is_ok(status) else 'FAIL'))
    for sector in range(16):
        for block in range(4):
            if sector == 0 and block == 0:
                continue  # block 0 written via the UID backdoor
            offset = sector * 64 + block * 16
            data16 = dump[offset:offset + 16]
            status, _ = rfid.write_block(sector, block, data16, key)
            if not is_ok(status):
                print('  FAIL S%02d B%d' % (sector, block))
    print('Clone finished.')


def interactive(rfid):
    key = parse_hex(DEFAULT_KEY)
    id125 = None
    dump = None
    print('7941W desktop tool')
    print('Key A: ' + hexstr(key))
    while True:
        print()
        print('125 kHz:  1 read ID  2 write T5577  3 set ID')
        print('13.56 MHz: 4 read UID  5 write UID  6 dump  7 clone  8 read block  9 write block  10 read all')
        print('files:    11 save dump  12 load dump  13 show')
        print('keys:     k set key A   q quit')
        choice = input('> ').strip().lower()
        if choice in ('q', 'quit', ''):
            break
        if choice == '1':
            status, data = rfid.read_id_125()
            show_result('read ID', (status, data))
            if is_ok(status) and len(data) == 5:
                id125 = data
        elif choice == '2':
            if id125 is None:
                print('No ID in memory. Read (1) or set (3) first.')
                continue
            print('Place a blank T5577 and press Enter...')
            input()
            show_result('write T5577', rfid.write_t5577(id125))
        elif choice == '3':
            raw = input('Enter 5-byte ID hex (e.g. 2E 00 B6 A3 02): ')
            try:
                b = parse_hex(raw)
                if len(b) != 5:
                    raise ValueError('must be 5 bytes')
                id125 = b
                print('ID set: ' + hexstr(id125))
            except Exception as exc:
                print('Bad hex: ' + str(exc))
        elif choice == '4':
            show_result('read UID', rfid.read_uid())
        elif choice == '5':
            raw = input('Enter 4-byte UID hex: ')
            try:
                b = parse_hex(raw)
                if len(b) != 4:
                    raise ValueError('must be 4 bytes')
                show_result('write UID', rfid.write_uid(b))
            except Exception as exc:
                print('Bad hex: ' + str(exc))
        elif choice == '6':
            print('Reading all 64 blocks...')
            dump, failed = dump_mifare(rfid, key)
            if failed:
                print('Failed blocks: ' + str(failed))
            else:
                print('Dump complete, 1024 bytes in memory.')
        elif choice == '7':
            if dump is None:
                print('No dump. Load (12) or dump (6) first.')
                continue
            print('Place a UID-changeable (magic) card and press Enter...')
            input()
            clone_mifare(rfid, dump, key)
        elif choice in ('8', '9'):
            try:
                sector = int(input('Sector (0-15): '))
                block = int(input('Block (0-3): '))
            except ValueError:
                print('Bad number')
                continue
            if choice == '8':
                status, data = rfid.read_block(sector, block, key)
                show_result('read block', (status, data))
            else:
                raw = input('16-byte data hex: ')
                try:
                    data16 = parse_hex(raw)
                    if len(data16) != 16:
                        raise ValueError('must be 16 bytes')
                    show_result('write block', rfid.write_block(sector, block, data16, key))
                except Exception as exc:
                    print('Bad hex: ' + str(exc))
        elif choice == '10':
            show_result('read all', rfid.read_all(key))
        elif choice == '11':
            if dump is None:
                print('No dump to save.')
                continue
            path = input('File path (raw 1024 bytes): ').strip()
            if path:
                with open(path, 'wb') as fh:
                    fh.write(dump)
                print('Saved ' + str(len(dump)) + ' bytes to ' + path)
        elif choice == '12':
            path = input('File path (raw 1024 bytes): ').strip()
            try:
                with open(path, 'rb') as fh:
                    data = fh.read()
                if len(data) != 1024:
                    raise ValueError('must be 1024 bytes')
                dump = data
                print('Loaded ' + str(len(dump)) + ' bytes. UID ' + hexstr(dump[0:4]))
            except Exception as exc:
                print('Load failed: ' + str(exc))
        elif choice == '13':
            print('ID125: ' + hexstr(id125))
            print('Dump: ' + ('1024 bytes, UID ' + hexstr(dump[0:4]) if dump else '(none)'))
            print('Key A: ' + hexstr(key))
        elif choice == 'k':
            raw = input('Key A hex (6 bytes): ')
            try:
                b = parse_hex(raw)
                if len(b) != 6:
                    raise ValueError('must be 6 bytes')
                key = b
                print('Key A set: ' + hexstr(key))
            except Exception as exc:
                print('Bad hex: ' + str(exc))
        else:
            print('Unknown option.')


def main(argv=None):
    parser = argparse.ArgumentParser(description='7941W dual-band RFID reader/writer')
    parser.add_argument('port', help='serial port, e.g. COM3 or /dev/ttyUSB0')
    parser.add_argument('--baud', type=int, default=DEFAULT_BAUD, help='baud rate (default 115200)')
    parser.add_argument('--key', default=DEFAULT_KEY, help='Mifare key A, 12 hex chars')
    parser.add_argument('--read-id', action='store_true', help='read 125 kHz EM4100 ID and exit')
    parser.add_argument('--write-id', metavar='HEX', help='write 5-byte ID to T5577 and exit')
    parser.add_argument('--read-uid', action='store_true', help='read Mifare UID and exit')
    parser.add_argument('--dump', metavar='FILE', help='dump Mifare 1K to FILE and exit')
    parser.add_argument('--clone', metavar='FILE', help='clone Mifare 1K from FILE to magic card and exit')
    args = parser.parse_args(argv)

    key = parse_hex(args.key)
    if len(key) != 6:
        parser.error('--key must be exactly 6 bytes (12 hex chars)')

    ser = serial.Serial(args.port, args.baud, timeout=0.1)
    time.sleep(0.2)
    rfid = Rfid7941W(ser)

    try:
        if args.read_id:
            show_result('read ID', rfid.read_id_125())
        elif args.write_id:
            id5 = parse_hex(args.write_id)
            if len(id5) != 5:
                parser.error('--write-id must be 5 bytes (10 hex chars)')
            print('Place a blank T5577 and press Enter...')
            input()
            show_result('write T5577', rfid.write_t5577(id5))
        elif args.read_uid:
            show_result('read UID', rfid.read_uid())
        elif args.dump:
            dump, failed = dump_mifare(rfid, key)
            with open(args.dump, 'wb') as fh:
                fh.write(dump)
            print('Saved ' + str(len(dump)) + ' bytes to ' + args.dump)
            if failed:
                print('Failed blocks: ' + str(failed))
        elif args.clone:
            with open(args.clone, 'rb') as fh:
                dump = fh.read()
            print('Place a UID-changeable (magic) card and press Enter...')
            input()
            clone_mifare(rfid, dump, key)
        else:
            interactive(rfid)
    finally:
        ser.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())