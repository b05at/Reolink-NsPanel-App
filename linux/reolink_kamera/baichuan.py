"""Gegensprechen über Reolinks Baichuan-Protokoll (TCP 9000), wie die Reolink-App.

Portiert aus ks-reolink-doorbell-intercom (Apache-2.0, Copyright 2026 patrick11994):
BcCrypto, BcMessage, BaichuanClient.login, BaichuanTalk und ImaAdpcm. Änderung gegenüber
dem Original: einfacher IMA-ADPCM-Encoder statt Trellis (in Python sonst zu langsam).
Protokollwissen dort aus reolink_aio (MIT) und neolink (AGPL-3.0, kein Code übernommen).
"""
import collections
import hashlib
import re
import socket
import struct
import threading
import time

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms

try:   # neuere python3-cryptography: CFB liegt unter "decrepit"
    from cryptography.hazmat.decrepit.ciphers.modes import CFB
except ImportError:   # ältere Versionen (z. B. Debian 12)
    from cryptography.hazmat.primitives.ciphers.modes import CFB

# ------------------------------------------------------------ Verschlüsselung

XML_KEY = bytes([0x1F, 0x2D, 0x3C, 0x4B, 0x5A, 0x69, 0x78, 0xFF])
AES_IV = b"0123456789abcdef"


def bc_xor(data, offset):
    offset &= 0xFF
    return bytes(b ^ XML_KEY[(offset + i) % 8] ^ offset for i, b in enumerate(data))


def md5_modern(text):
    return hashlib.md5(text.encode("utf-8")).hexdigest()[:31].upper()


def aes_key(nonce, password):
    return md5_modern(nonce + "-" + password)[:16].encode("ascii")


def aes(key, data, encrypt):
    if not data:
        return data
    c = Cipher(algorithms.AES(key), CFB(AES_IV))
    op = c.encryptor() if encrypt else c.decryptor()
    return op.update(data) + op.finalize()


# ------------------------------------------------------------ Nachrichten

MAGIC = 0x0ABCDEF0
CLASS_MODERN, CLASS_LEGACY, CLASS_MODERN_20, CLASS_ZERO = 0x6414, 0x6514, 0x6614, 0x0000
MAX_BODY = 1024 * 1024

CMD_LOGIN, CMD_TALK_ABILITY, CMD_TALK_RESET, CMD_TALK_CONFIG, CMD_TALK = 1, 10, 11, 201, 202
CHANNEL_HOST = 250
MEDIA_ADPCM, MEDIA_ADPCM_DATA = 0x62773130, 0x0100
RATE = 16000


class Message:
    __slots__ = ("command", "msg_id", "status", "msg_class", "header_len", "body", "payload")

    def __init__(self, command, msg_id, status, msg_class, header_len, body, payload):
        self.command, self.msg_id, self.status = command, msg_id, status
        self.msg_class, self.header_len, self.body, self.payload = msg_class, header_len, body, payload


def encode_modern(command, msg_id, extension, body):
    return struct.pack("<IIIIHHI", MAGIC, command, len(extension) + len(body), msg_id, 0, CLASS_MODERN,
                       len(extension)) + extension + body


def encode_nonce_request(msg_id):
    return struct.pack("<IIIIHH", MAGIC, 1, 0, msg_id, 0xDC12, CLASS_LEGACY)


class LoginRefused(IOError):
    pass


class _Reader:
    def __init__(self, sock):
        self.sock = sock

    def exact(self, n):
        buf = bytearray()
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise IOError("Verbindung von der Kamera geschlossen")
            buf += chunk
        return bytes(buf)

    def message(self):
        magic = struct.unpack("<I", self.exact(4))[0]
        skipped = 0
        while magic != MAGIC:
            skipped += 1
            if skipped > 65536:
                raise IOError("keine Baichuan-Nachricht")
            magic = (magic >> 8) | (self.exact(1)[0] << 24)
        command, length, msg_id, status, msg_class = struct.unpack("<IIIHH", self.exact(16))
        header_len, payload_off = 20, 0
        if msg_class in (CLASS_MODERN, CLASS_ZERO):
            header_len = 24
            payload_off = struct.unpack("<I", self.exact(4))[0]
        elif msg_class not in (CLASS_MODERN_20, CLASS_LEGACY):
            raise IOError("unbekannte Baichuan-Nachrichtenklasse %x" % msg_class)
        if length < 0 or length > MAX_BODY:
            raise IOError("ungültige Länge %d" % length)
        if not (0 < payload_off <= length):
            payload_off = length
        body = self.exact(payload_off)
        payload = self.exact(length - payload_off)
        return Message(command, msg_id, status, msg_class, header_len, body, payload)


class Session:
    """Eine angemeldete Baichuan-Sitzung (Socket, AES-Schlüssel, Nachrichten-IDs)."""

    def __init__(self, host, port, user, password, timeout=5.0):
        self.counter = 0
        self.key = None
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.reader = _Reader(self.sock)
        self.send_lock = threading.Lock()
        try:
            self._login(user, password)
        except Exception:
            self.close()
            raise

    def next_id(self, channel):
        self.counter = (self.counter + 1) & 0xFFFFFF
        return (channel & 0xFF) | (self.counter << 8)

    def _await(self, command, msg_id):
        while True:
            m = self.reader.message()
            if m.command == command and m.msg_id == msg_id:
                return m

    def _decode(self, m, expect_xor):
        if not m.body:
            return ""
        xor = expect_xor or (m.header_len == 20 and m.status in (0xDD01, 0xDD12))
        plain = bc_xor(m.body, m.msg_id & 0xFF) if xor else aes(self.key, m.body, False)
        return plain.decode("utf-8", "replace")

    def _login(self, user, password):
        nid = self.next_id(CHANNEL_HOST)
        self.send(encode_nonce_request(nid))
        reply = self._decode(self._await(CMD_LOGIN, nid), True)
        sig = re.search(r"<sigVer>([^<]+)</sigVer>", reply)
        if sig and sig.group(1) == "v3":
            raise LoginRefused("die Kamera ist als Reolink-„Konto-Gerät“ eingerichtet, das sperrt die lokale Anmeldung")
        nonce = re.search(r"<nonce>([^<]+)</nonce>", reply)
        if not nonce:
            raise IOError("keine Nonce in der Login-Antwort")
        nonce = nonce.group(1)
        self.key = aes_key(nonce, password)
        xml = ('<?xml version="1.0" encoding="UTF-8" ?>\n<body>\n<LoginUser version="1.1">\n'
               "<userName>%s</userName>\n<password>%s</password>\n<userVer>1</userVer>\n</LoginUser>\n"
               '<LoginNet version="1.1">\n<type>LAN</type>\n<udpPort>0</udpPort>\n</LoginNet>\n</body>\n'
               % (md5_modern(user + nonce), md5_modern(password + nonce)))
        lid = self.next_id(CHANNEL_HOST)
        self.send(encode_modern(CMD_LOGIN, lid, b"", bc_xor(xml.encode("utf-8"), CHANNEL_HOST)))
        r = self._await(CMD_LOGIN, lid)
        if r.header_len == 24 and r.status == 401:
            raise LoginRefused("Benutzername oder Passwort abgelehnt")
        if r.header_len == 24 and r.status != 200:
            raise IOError("Anmeldung fehlgeschlagen (Status %d)" % r.status)

    def send(self, data):
        with self.send_lock:
            self.sock.sendall(data)

    def extension(self, binary, channel):
        xml = ('<?xml version="1.0" encoding="UTF-8" ?>\n<Extension version="1.1">\n'
               + ("<binaryData>1</binaryData>\n" if binary else "")
               + "<channelId>%d</channelId>\n</Extension>\n" % channel)
        return aes(self.key, xml.encode("utf-8"), True)

    def request(self, channel, command, ext, body):
        mid = self.next_id(channel)
        self.send(encode_modern(command, mid, ext, body))
        while True:
            m = self.reader.message()
            if m.command == command and m.msg_id == mid:
                if m.body:
                    m.body = aes(self.key, m.body, False)
                return m

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


# ------------------------------------------------------------ IMA-ADPCM

STEPS = [7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97,
         107, 118, 130, 143, 157, 173, 190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796,
         876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871,
         5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623,
         27086, 29794, 32767]
INDEX_CHANGE = [-1, -1, -1, -1, 2, 4, 6, 8]


class ImaAdpcm:
    """IMA-ADPCM-Blockencoder (DVI4), Blöcke wie im Original: 4 Byte Kopf + Codes, hohes Nibble zuerst."""

    def __init__(self):
        self.index = 0

    def encode_block(self, pcm, code_bytes):
        """pcm: Liste mit 2*code_bytes+1 Samples (das erste steht im Kopf)."""
        predicted = pcm[0]
        index = self.index
        block = bytearray(4 + code_bytes)
        struct.pack_into("<hBB", block, 0, predicted, index, 0)
        steps = STEPS
        for i in range(2 * code_bytes):
            step = steps[index]
            diff = pcm[1 + i] - predicted
            code = 0
            if diff < 0:
                code = 8
                diff = -diff
            delta = step >> 3
            if diff >= step:
                code |= 4
                diff -= step
                delta += step
            half = step >> 1
            if diff >= half:
                code |= 2
                diff -= half
                delta += half
            quarter = step >> 2
            if diff >= quarter:
                code |= 1
                delta += quarter
            predicted = predicted - delta if code & 8 else predicted + delta
            predicted = -32768 if predicted < -32768 else 32767 if predicted > 32767 else predicted
            index += INDEX_CHANGE[code & 7]
            index = 0 if index < 0 else 88 if index > 88 else index
            # hohes Nibble zuerst (wie die Reolink-App)
            if i & 1 == 0:
                block[4 + i // 2] = code << 4
            else:
                block[4 + i // 2] |= code
        self.index = index
        return bytes(block)


def decode_block_high_first(block):
    """Zum Testen: dekodiert einen Block mit hohem Nibble zuerst."""
    predicted, index = struct.unpack_from("<hB", block, 0)
    out = [predicted]
    for i in range(2 * (len(block) - 4)):
        b = block[4 + i // 2]
        code = (b >> 4) if i & 1 == 0 else (b & 0x0F)
        step = STEPS[index]
        diff = step >> 3
        if code & 4:
            diff += step
        if code & 2:
            diff += step >> 1
        if code & 1:
            diff += step >> 2
        predicted = max(-32768, min(32767, predicted - diff if code & 8 else predicted + diff))
        index = max(0, min(88, index + INDEX_CHANGE[code & 7]))
        out.append(predicted)
    return out


def media_packet(block):
    return struct.pack("<IHHHH", MEDIA_ADPCM, len(block) + 4, len(block) + 4, MEDIA_ADPCM_DATA, 2) + block


# ------------------------------------------------------------ Talk

class TalkFormat:
    def __init__(self, rate, length, duplex, mode):
        self.rate, self.length, self.duplex, self.mode = rate, length, duplex, mode

    @staticmethod
    def parse(ability):
        if ability.status != 200 or not ability.body:
            return None
        xml = ability.body.decode("utf-8", "replace")
        if "<!DOCTYPE" in xml or "<audioConfig>" not in xml:
            return None
        start = xml.index("<audioConfig>")
        end = xml.find("</audioConfig>", start)
        audio = xml[start:end if end > start else len(xml)]

        def val(text, tag):
            m = re.search(r"<%s>([^<]*)</%s>" % (tag, tag), text)
            return m.group(1).strip() if m else None

        def num(t):
            try:
                return int(t)
            except (TypeError, ValueError):
                return -1
        rate, length = num(val(audio, "sampleRate")), num(val(audio, "lengthPerEncoder"))
        if val(audio, "audioType") != "adpcm" or rate != RATE or length < 2 or length > 4096 or length % 2:
            return None
        track = val(audio, "soundTrack")
        if track and track != "mono":
            return None
        return TalkFormat(rate, length, val(xml, "duplex") or "FDX", val(xml, "audioStreamMode") or "followVideoStream")

    def talk_config(self, channel):
        return ('<?xml version="1.0" encoding="UTF-8" ?>\n<body>\n<TalkConfig version="1.1">\n'
                "<channelId>%d</channelId>\n<duplex>%s</duplex>\n<audioStreamMode>%s</audioStreamMode>\n"
                "<audioConfig>\n<audioType>adpcm</audioType>\n<sampleRate>%d</sampleRate>\n"
                "<samplePrecision>16</samplePrecision>\n<lengthPerEncoder>%d</lengthPerEncoder>\n"
                "<soundTrack>mono</soundTrack>\n</audioConfig>\n</TalkConfig>\n</body>\n"
                % (channel, self.duplex, self.mode, self.rate, self.length))


def probe(host, user, password, port=9000, channel=0):
    """'adpcm 16000 Hz' wenn die Kamera über Baichuan sprechen kann, sonst None (IOError: nicht erreichbar)."""
    s = Session(host, port, user, password)
    try:
        f = TalkFormat.parse(s.request(channel, CMD_TALK_ABILITY, s.extension(False, channel), b""))
        return None if f is None else "adpcm %d Hz" % f.rate
    finally:
        s.close()


class Talk:
    """Sprech-Sitzung: write() nimmt 16-kHz-Mono-Samples (Liste von int), gesendet wird in Echtzeit."""

    QUIET_PEAK = 1000

    def __init__(self, host, user, password, on_state, port=9000, channel=0):
        self.host, self.user, self.password, self.port, self.channel = host, user, password, port, channel
        self.on_state = on_state
        self._buf = collections.deque()
        self._lock = threading.Lock()
        self._max = RATE * 200 // 1000 + 1025
        self._running = False
        self._ended = False
        self._session = None
        self._thread = None

    def start(self):
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run, name="reolink-talk", daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        s = self._session
        t = self._thread
        if t and t is not threading.current_thread():
            t.join(1.5)
        if s:
            s.close()

    def write(self, samples):
        with self._lock:
            self._buf.extend(samples)
            while len(self._buf) > self._max:   # zu weit hinten: Ältestes verwerfen
                self._buf.popleft()

    def clear(self):
        with self._lock:
            self._buf.clear()

    def _next(self, n):
        with self._lock:
            out = [self._buf.popleft() for _ in range(min(n, len(self._buf)))]
        if len(out) < n:
            out.extend([0] * (n - len(out)))   # Stille, solange das Mikrofon nichts liefert
        return out

    def _end(self, state):
        if self._running and not self._ended:
            self._ended = True
            self.on_state(state)

    def _run(self):
        s = None
        try:
            self.on_state("connecting")
            s = Session(self.host, self.port, self.user, self.password)
            self._session = s
            if not self._running:
                return
            ch = self.channel
            fmt = TalkFormat.parse(s.request(ch, CMD_TALK_ABILITY, s.extension(False, ch), b""))
            if fmt is None:
                self.on_state("talk refused: keine ADPCM-Sprachfunktion über Baichuan")
                return
            config = aes(s.key, fmt.talk_config(ch).encode("utf-8"), True)
            answer = s.request(ch, CMD_TALK_CONFIG, s.extension(False, ch), config)
            if answer.status == 422:   # jemand anderes spricht / alte Sitzung: zurücksetzen und erneut
                s.send(encode_modern(CMD_TALK_RESET, s.next_id(ch), s.extension(False, ch), b""))
                answer = s.request(ch, CMD_TALK_CONFIG, s.extension(False, ch), config)
            if answer.status != 200:
                self.on_state("talk refused: TalkConfig antwortet %d" % answer.status)
                return
            s.sock.settimeout(5.0)
            threading.Thread(target=self._drain, args=(s,), daemon=True).start()
            self.on_state("open")
            self._stream(s, fmt)
        except LoginRefused as e:
            self._end("talk failed: %s" % e)
        except Exception as e:   # noqa: BLE001 – jede Störung beendet das Gespräch sauber
            self._end("talk failed: %s" % (e or e.__class__.__name__))
        finally:
            if s:
                try:
                    s.send(encode_modern(CMD_TALK_RESET, s.next_id(self.channel), s.extension(False, self.channel), b""))
                except Exception:   # noqa: BLE001
                    pass
                s.close()
            self._session = None

    def _stream(self, s, fmt):
        code_bytes = fmt.length // 2
        per_block = 2 * code_bytes + 1
        block_time = per_block / float(fmt.rate)
        enc = ImaAdpcm()
        ext = s.extension(True, self.channel)
        talk_id = s.next_id(self.channel)
        # Was das Mikrofon während des Aufbaus hörte, nur behalten, wenn jemand sprach
        with self._lock:
            if self._buf and max(abs(x) for x in self._buf) < self.QUIET_PEAK:
                self._buf.clear()
        nxt = time.monotonic()
        while self._running:
            block = enc.encode_block(self._next(per_block), code_bytes)
            s.send(encode_modern(CMD_TALK, talk_id, ext, media_packet(block)))
            nxt += block_time
            wait = nxt - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            elif -wait > 0.2:
                nxt = time.monotonic()   # mehr als 200 ms hinten: neu synchronisieren

    def _drain(self, s):
        try:
            while self._running:
                s.reader.message()
        except socket.timeout:
            self._end("talk ended: die Kamera antwortet nicht mehr")
            s.close()
        except (IOError, OSError) as e:
            self._end("talk ended: %s" % (e or "Verbindung geschlossen"))
