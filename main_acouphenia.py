import network
import socket
import ujson as json
import _thread
from machine import Pin, reset
from time import sleep_ms, ticks_ms, ticks_diff

# ---CONFIGURATION---
DEBUG = False
WIFI_SSID   = "acouphenia-config"
WIFI_PASS   = "acouphenia-admin"
CONFIG_FILE = "config.json"
PWM_MAX     = 1 # mosfets driven as binary relays (on/off)

MOSFETS = [Pin(p, Pin.OUT, value=0) for p in (1, 2, 3, 4)]
LD2410  = Pin(10, Pin.IN)
led = Pin(8, Pin.OUT)

# ---Config load---
try:
    with open(CONFIG_FILE, 'r') as f:
        config = json.load(f)
except:
    config = {
        "crescendo_duration": 33,
        "drone_duration":     111,
        "sleep_duration":     66
    }

# ---Mosfet helpers---
def set_all(state):
    for m in MOSFETS:
        m.value(1 if state else 0)

def ramp(start, end, duration_s):
    # binary relay: switch to the target state, holding for duration_s
    set_all(end)
    sleep_ms(int(duration_s * 1000))

# ---Sound thread: triggered when LD2410 high---
def sound():
    while True:
        if LD2410.value():
            led.value(0)
            ramp(0, PWM_MAX, config["crescendo_duration"])
            t0 = ticks_ms()
            max_on_ms = config["drone_duration"] * 1000
            while LD2410.value() and ticks_diff(ticks_ms(), t0) < max_on_ms:
                sleep_ms(50)
            ramp(PWM_MAX, 0, config["crescendo_duration"])
            set_all(0)
            led.value(1)
            sleep_ms(config["sleep_duration"] * 1000)
        else:
            sleep_ms(50)

_thread.start_new_thread(sound, ())

# ---Access Point---
ap = network.WLAN(network.AP_IF)
ap.active(True)
ap.config(essid=WIFI_SSID, password=WIFI_PASS, authmode=network.AUTH_WPA_WPA2_PSK)
ip = ap.ifconfig()[0]
print("AP at http://%s" % ip)

# ---DNS captive portal---
def dns_server(ip):
    dns = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    dns.bind(('0.0.0.0', 53))
    while True:
        try:
            data, addr = dns.recvfrom(512)
            if len(data) < 12: continue
            resp = (data[0:2] + b'\x81\x80' + data[4:6] + data[4:6]
                    + b'\x00\x00\x00\x00' + data[12:]
                    + b'\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x3c\x00\x04'
                    + bytes(map(int, ip.split('.'))))
            dns.sendto(resp, addr)
        except:
            pass

_thread.start_new_thread(dns_server, (ip,))

# ---Minimal HTML---
def render(msg=""):
    return ("<!DOCTYPE html><html><head><meta name=viewport content='width=device-width,initial-scale=1'>"
            "<title>acouphenia</title></head><body>"
            "<h2>acouphenia config</h2>"
            "<p style='color:green'>%s</p>"
            "<form method=POST action=/save>"
            "crescendo (s): <input name=crescendo_duration value=%d><br><br>"
            "drone max (s): <input name=drone_duration value=%d><br><br>"
            "sleep (s): <input name=sleep_duration value=%d><br><br>"
            "<button type=submit>save &amp; reboot</button>"
            "</form></body></html>") % (
        msg, config["crescendo_duration"],
        config["drone_duration"], config["sleep_duration"])

# ---HTTP server---
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(('0.0.0.0', 80))
s.listen(1)

def parse_form(body):
    out = {}
    for item in body.split('&'):
        if '=' in item:
            k, v = item.split('=', 1)
            out[k] = v
    return out

while True:
    try:
        client, addr = s.accept()
        req = client.recv(2048).decode("utf-8", "ignore")
        if not req:
            client.close(); continue

        line = req.split("\r\n", 1)[0].split(" ")
        method, path = line[0], line[1]
        msg = ""
        reboot_needed = False

        if method == "POST" and path.startswith("/save"):
            try:
                _, body = req.split("\r\n\r\n", 1)
                clen = 0
                for h in req.split("\r\n"):
                    if h.lower().startswith("content-length:"):
                        clen = int(h.split(":")[1].strip())
                while len(body) < clen:
                    body += client.recv(1024).decode("utf-8", "ignore")
                form = parse_form(body)
                for k in config:
                    if k in form:
                        config[k] = int(form[k])
                with open(CONFIG_FILE, 'w') as f:
                    f.write(json.dumps(config))
                msg = "saved, rebooting..."
                reboot_needed = True
            except Exception as e:
                msg = str(e)

        html = render(msg)
        client.send("HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nConnection: close\r\n\r\n")
        client.sendall(html.encode())
        client.close()

        if reboot_needed:
            sleep_ms(1000)
            reset()

    except Exception as e:
        try: client.close()
        except: pass
