from machine import UART, Pin
from time import sleep_ms

# LD2410: UART default 256000 8N1, TX->RX of ESP32-C3
uart = UART(1, baudrate=256000, tx=Pin(20), rx=Pin(21))
trig = Pin(10, Pin.IN)

DATA_HEAD = b'\xf4\xf3\xf2\xf1'
DATA_TAIL = b'\xf8\xf7\xf6\xf5'
CMD_HEAD  = b'\xfd\xfc\xfb\xfa'
CMD_TAIL  = b'\x04\x03\x02\x01'

def send_cmd(cmd_word, value=b''):
    body = cmd_word + value
    frame = CMD_HEAD + len(body).to_bytes(2, 'little') + body + CMD_TAIL
    uart.write(frame)
    sleep_ms(100)
    return uart.read()

def enable_config():
    return send_cmd(b'\xff\x00', b'\x01\x00')

def end_config():
    return send_cmd(b'\xfe\x00')

def set_max_gate(moving=8, static=8, no_one_duration=5):
    # cmd 0x0060: set max gate / no-one duration
    val = (b'\x00\x00' + moving.to_bytes(4, 'little')
         + b'\x01\x00' + static.to_bytes(4, 'little')
         + b'\x02\x00' + no_one_duration.to_bytes(4, 'little'))
    return send_cmd(b'\x60\x00', val)

def set_gate_sensitivity(gate, moving=40, static=40):
    # cmd 0x0064: set per-gate sensitivity
    val = (b'\x00\x00' + gate.to_bytes(4, 'little')
         + b'\x01\x00' + moving.to_bytes(4, 'little')
         + b'\x02\x00' + static.to_bytes(4, 'little'))
    return send_cmd(b'\x64\x00', val)

def parse_frame(buf):
    # returns (result_or_None, remaining_buf)
    i = buf.find(DATA_HEAD)
    if i < 0:
        return None, buf[-3:] if len(buf) > 3 else buf
    if len(buf) < i + 6:
        return None, buf[i:]
    plen = int.from_bytes(buf[i+4:i+6], 'little')
    end = i + 6 + plen + 4
    if len(buf) < end:
        return None, buf[i:]
    if buf[end-4:end] != DATA_TAIL:
        return None, buf[i+4:]  # corrupt, skip past this head
    p = buf[i+6:i+6+plen]
    rest = buf[end:]
    # p: type(1) head(1) state(1) mov_d(2) mov_e(1) sta_d(2) sta_e(1) det_d(2) ...
    # type: 0x02 basic, 0x01 engineering (longer, same first 11 bytes)
    if plen < 11 or p[0] not in (0x01, 0x02) or p[1] != 0xAA:
        return None, rest
    state = p[2]
    mov_d = int.from_bytes(p[3:5], 'little')
    mov_e = p[5]
    sta_d = int.from_bytes(p[6:8], 'little')
    sta_e = p[8]
    det_d = int.from_bytes(p[9:11], 'little')
    return (state, mov_d, mov_e, sta_d, sta_e, det_d), rest

# --- modify default settings here ---
# each gate = 0.75 m. gate 1 = 0.75 m, 2 = 1.5 m ... 8 = 6 m (max)
MAX_GATE_MOVING   = 4   # max detection range for moving targets (gates)
MAX_GATE_STATIC   = 2   # max detection range for static targets (gates)
NO_ONE_DURATION_S = 0   # seconds with no target before trig drops
SENS_GATE         = 3   # which gate to set sensitivity on (0..8)
SENS_MOVING       = 30  # 0..100, higher = stricter
SENS_STATIC       = 30

print("enable cfg:", enable_config())
print("set gates:", set_max_gate(MAX_GATE_MOVING, MAX_GATE_STATIC, NO_ONE_DURATION_S))
print("set sens:", set_gate_sensitivity(SENS_GATE, SENS_MOVING, SENS_STATIC))
print("end cfg:", end_config())

# --- read loop ---
STATE_NAMES = {0: "none", 1: "moving", 2: "static", 3: "both"}
buf = b''
while True:
    try:
        if uart.any():
            buf += uart.read()
            if len(buf) > 1024: buf = buf[-1024:]
            while True:
                r, buf = parse_frame(buf)
                if r is None: break
                state, md, me, sd, se, dd = r
                print("trig=%d %s mov=%dcm/%d sta=%dcm/%d det=%dcm" %
                      (trig.value(), STATE_NAMES.get(state, "?"),
                       md, me, sd, se, dd))
        sleep_ms(50)
    except Exception as e:
        print("err:", e)
        buf = b''
        sleep_ms(100)
