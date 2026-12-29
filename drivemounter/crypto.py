# Made with Open Code (AI) for the world
"""Self-contained encryption for DriveMounter export files.

Pure standard-library implementation of AES-256-GCM with a
PBKDF2-HMAC-SHA256 key derivation - no third-party module is needed,
so the exports work on every Linux system that can run DriveMounter
at all. The format is authenticated: a wrong password or a modified
file is detected (and refused) instead of producing garbage.

File layout (binary, little endian where noted):

    bytes 0-3    magic  b"DMX1"
    byte  4      format version (0x01)
    bytes 5-20   PBKDF2 salt (16 bytes)
    bytes 21-24  PBKDF2 iteration count (uint32 big endian)
    bytes 25-36  GCM nonce / IV (12 bytes)
    rest         ciphertext; the last 16 bytes are the GCM tag

The plaintext is UTF-8 JSON (see transfer.py). The additional
authenticated data (AAD) binds every file to DriveMounter, so a
valid file of another purpose cannot be replayed here.
"""

import hashlib
import hmac
import json
import os
import struct

MAGIC = b"DMX1"
FORMAT_VERSION = 1
SALT_BYTES = 16
NONCE_BYTES = 12
TAG_BYTES = 16
KEY_BYTES = 32
AAD = b"DriveMounter transfer v1"
PBKDF2_ITERATIONS = 200000
PBKDF2_MIN_ITERATIONS = 10000  # imports below this are refused (too weak)
# A manipulated file header could claim an absurd iteration count and
# hang the import forever - everything above the maximum is refused.
PBKDF2_MAX_ITERATIONS = 10000000


# ------------------------------------------------------------------
# AES-256 core (FIPS-197). Only the forward cipher is needed: GCM
# encrypts AND decrypts through the CTR mode, which never uses the
# inverse cipher.
# ------------------------------------------------------------------

def _gmul(a, b):
    """Multiplication in GF(2^8) with the AES reduction polynomial."""
    result = 0
    for _ in range(8):
        if b & 1:
            result ^= a
        high = a & 0x80
        a = (a << 1) & 0xFF
        if high:
            a ^= 0x1B
        b >>= 1
    return result


def _build_sbox():
    """Generates the AES S-box from scratch (no magic tables to mistype)."""
    inverse = [0] * 256
    for a in range(1, 256):
        for b in range(1, 256):
            if _gmul(a, b) == 1:
                inverse[a] = b
                break
    sbox = [0] * 256
    for value in range(256):
        x = inverse[value]
        s = x ^ 0x63
        for _ in range(4):
            x = ((x << 1) | (x >> 7)) & 0xFF
            s ^= x
        sbox[value] = s
    return sbox


SBOX = _build_sbox()
# x^i in GF(2^8), used by the key schedule as round constants.
RCON = []
value = 1
for _ in range(30):
    RCON.append(value)
    value = _gmul(value, 2)


class AES256(object):
    """AES-256 block cipher (forward direction only, see above)."""

    def __init__(self, key):
        if len(key) != KEY_BYTES:
            raise ValueError("AES-256 needs a 32 byte key.")
        self._words = self._expand_key(key)

    @staticmethod
    def _expand_key(key):
        words = [list(key[4 * i:4 * i + 4]) for i in range(8)]
        for i in range(8, 60):  # AES-256: 60 round key words
            temp = list(words[i - 1])
            if i % 8 == 0:
                temp = temp[1:] + temp[:1]  # RotWord
                temp = [SBOX[b] for b in temp]  # SubWord
                temp[0] ^= RCON[i // 8 - 1]
            elif i % 8 == 4:
                temp = [SBOX[b] for b in temp]  # SubWord
            words.append([words[i - 8][j] ^ temp[j] for j in range(4)])
        return words

    def _add_round_key(self, state, round_index):
        for column in range(4):
            word = self._words[4 * round_index + column]
            state[column] = [state[column][row] ^ word[row] for row in range(4)]

    def encrypt_block(self, block):
        """Encrypts one 16 byte block, returns 16 bytes."""
        if len(block) != 16:
            raise ValueError("AES blocks are 16 bytes.")
        # state[column][row] - AES stores columns, input fills them first.
        state = [list(block[4 * column:4 * column + 4]) for column in range(4)]
        self._add_round_key(state, 0)
        for round_index in range(1, 14):
            # SubBytes
            state = [[SBOX[byte] for byte in column] for column in state]
            # ShiftRows: row r moves left by r positions. The state is
            # column-major, so the result is built row-major first and
            # transposed back afterwards.
            state = [
                [state[(column + row) % 4][row] for column in range(4)]
                for row in range(4)
            ]
            state = [[state[row][column] for row in range(4)] for column in range(4)]
            # MixColumns (a is a COPY: the originals are being overwritten)
            for column in state:
                a = list(column)
                column[0] = _gmul(a[0], 2) ^ _gmul(a[1], 3) ^ a[2] ^ a[3]
                column[1] = a[0] ^ _gmul(a[1], 2) ^ _gmul(a[2], 3) ^ a[3]
                column[2] = a[0] ^ a[1] ^ _gmul(a[2], 2) ^ _gmul(a[3], 3)
                column[3] = _gmul(a[0], 3) ^ a[1] ^ a[2] ^ _gmul(a[3], 2)
            self._add_round_key(state, round_index)
        # Final round: no MixColumns.
        state = [[SBOX[byte] for byte in column] for column in state]
        state = [[state[(column + row) % 4][row] for column in range(4)] for row in range(4)]
        state = [[state[row][column] for row in range(4)] for column in range(4)]
        self._add_round_key(state, 14)
        out = bytearray(16)
        for column in range(4):
            for row in range(4):
                out[4 * column + row] = state[column][row]
        return bytes(out)


# ------------------------------------------------------------------
# GCM (NIST SP 800-38D, 96 bit IV variant)
# ------------------------------------------------------------------

def _gf128_mul(x, y):
    """Block multiplication in GF(2^128) for GHASH."""
    polynomial = 0xE1 << 120
    result = 0
    v = y
    for i in range(128):
        if (x >> (127 - i)) & 1:
            result ^= v
        if v & 1:
            v = (v >> 1) ^ polynomial
        else:
            v >>= 1
    return result


def _ghash(h, aad, ciphertext):
    accumulator = 0

    def feed(data):
        nonlocal accumulator
        for start in range(0, len(data), 16):
            chunk = data[start:start + 16]
            if len(chunk) < 16:
                chunk = chunk + b"\x00" * (16 - len(chunk))
            accumulator = _gf128_mul(accumulator ^ int.from_bytes(chunk, "big"), h)

    feed(aad)
    feed(ciphertext)
    lengths = ((len(aad) * 8) << 64) | (len(ciphertext) * 8)
    return _gf128_mul(accumulator ^ lengths, h)


def _ctr_xor(cipher, j0, data):
    """CTR mode starting AFTER the J0 block (GCM uses J0 for the tag)."""
    out = bytearray()
    counter = int.from_bytes(j0[12:16], "big")
    for start in range(0, len(data), 16):
        counter = (counter + 1) & 0xFFFFFFFF
        block = j0[:12] + counter.to_bytes(4, "big")
        keystream = cipher.encrypt_block(block)
        chunk = data[start:start + 16]
        out.extend(chunk[a] ^ keystream[a] for a in range(len(chunk)))
    return bytes(out)


def _gcm_tag(cipher, h, j0, aad, ciphertext):
    value = _ghash(h, aad, ciphertext) ^ int.from_bytes(cipher.encrypt_block(j0), "big")
    return value.to_bytes(16, "big")


def _derive_key(password, salt, iterations):
    if isinstance(password, str):
        password = password.encode("utf-8")
    return hashlib.pbkdf2_hmac("sha256", password, salt, iterations, dklen=KEY_BYTES)


def seal(plaintext, password, salt=None, nonce=None, iterations=PBKDF2_ITERATIONS):
    """Encrypts bytes with AES-256-GCM. Returns the file body (after magic).

    salt/nonce/iterations exist as arguments so the unit tests can run
    with fixed values and known-answer vectors.
    """
    if iterations < 1000:
        raise ValueError("Refusing to run with a near-zero iteration count.")
    salt = os.urandom(SALT_BYTES) if salt is None else salt
    nonce = os.urandom(NONCE_BYTES) if nonce is None else nonce
    if len(salt) != SALT_BYTES or len(nonce) != NONCE_BYTES:
        raise ValueError("Unexpected salt/nonce length.")
    key = _derive_key(password, salt, iterations)
    cipher = AES256(key)
    h = int.from_bytes(cipher.encrypt_block(b"\x00" * 16), "big")
    j0 = nonce + b"\x00\x00\x00\x01"
    ciphertext = _ctr_xor(cipher, j0, plaintext)
    tag = _gcm_tag(cipher, h, j0, AAD, ciphertext)
    return salt, nonce, iterations, ciphertext + tag


def unseal(blob, password, aad=AAD):
    """Decrypts a full export file (bytes). Returns the plaintext bytes.

    Raises ValueError with a readable message on any problem: wrong
    password, modified file, wrong format. The tag is verified BEFORE
    anything is returned (authenticated encryption).
    """
    if len(blob) < 4 + 1 + SALT_BYTES + 4 + NONCE_BYTES + TAG_BYTES:
        raise ValueError("The file is too short to be a DriveMounter export.")
    if blob[:4] != MAGIC:
        raise ValueError("This is not a DriveMounter export file.")
    if blob[4] != FORMAT_VERSION:
        raise ValueError("Unsupported export file version: %d." % blob[4])
    offset = 5
    salt = blob[offset:offset + SALT_BYTES]
    offset += SALT_BYTES
    iterations = struct.unpack(">I", blob[offset:offset + 4])[0]
    offset += 4
    if not PBKDF2_MIN_ITERATIONS <= iterations <= PBKDF2_MAX_ITERATIONS:
        raise ValueError("The file's key derivation strength is out of the accepted range.")
    nonce = blob[offset:offset + NONCE_BYTES]
    offset += NONCE_BYTES
    body = blob[offset:]
    ciphertext, tag = body[:-TAG_BYTES], body[-TAG_BYTES:]
    key = _derive_key(password, salt, iterations)
    cipher = AES256(key)
    h = int.from_bytes(cipher.encrypt_block(b"\x00" * 16), "big")
    j0 = nonce + b"\x00\x00\x00\x01"
    expected = _gcm_tag(cipher, h, j0, aad, ciphertext)
    if not hmac.compare_digest(expected, tag):
        raise ValueError("Wrong password or damaged file (signature check failed).")
    return _ctr_xor(cipher, j0, ciphertext)


def seal_json(payload, password, path, iterations=PBKDF2_ITERATIONS):
    """Convenience wrapper: JSON payload -> encrypted file on disk."""
    plaintext = json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True).encode("utf-8")
    salt, nonce, used_iterations, body = seal(plaintext, password, iterations=iterations)
    blob = MAGIC + bytes([FORMAT_VERSION]) + salt + struct.pack(">I", used_iterations) + nonce + body
    with open(path, "wb") as handle:
        handle.write(blob)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def unseal_json(path, password, aad=AAD):
    """Convenience wrapper: encrypted file on disk -> JSON payload."""
    with open(path, "rb") as handle:
        blob = handle.read()
    return json.loads(unseal(blob, password, aad).decode("utf-8"))
