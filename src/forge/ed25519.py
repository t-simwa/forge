from __future__ import annotations

import hashlib

P = 2**255 - 19
L = 2**252 + 27742317777372353535851937790883648493
D = (-121665 * pow(121666, P - 2, P)) % P
SQRT_M1 = pow(2, (P - 1) // 4, P)
SEED_BYTES = 32
PUBLIC_KEY_BYTES = 32
SIGNATURE_BYTES = 64

Point = tuple[int, int, int, int]
IDENTITY: Point = (0, 1, 1, 0)


def _recover_x(y: int, sign: int) -> int | None:
    if y >= P:
        return None
    x2 = (y * y - 1) * pow(D * y * y + 1, P - 2, P) % P
    if x2 == 0:
        return 0 if sign == 0 else None
    x = pow(x2, (P + 3) // 8, P)
    if (x * x - x2) % P != 0:
        x = x * SQRT_M1 % P
    if (x * x - x2) % P != 0:
        return None
    if (x & 1) != sign:
        x = P - x
    return x


def _base_point() -> Point:
    y = 4 * pow(5, P - 2, P) % P
    x = _recover_x(y, 0)
    if x is None:
        raise ValueError("unable to derive Ed25519 base point")
    return (x, y, 1, x * y % P)


BASE = _base_point()


def _point_add(left: Point, right: Point) -> Point:
    x1, y1, z1, t1 = left
    x2, y2, z2, t2 = right
    a = (y1 - x1) * (y2 - x2) % P
    b = (y1 + x1) * (y2 + x2) % P
    c = t1 * 2 * D * t2 % P
    dd = z1 * 2 * z2 % P
    e = (b - a) % P
    f = (dd - c) % P
    g = (dd + c) % P
    h = (b + a) % P
    return (e * f % P, g * h % P, f * g % P, e * h % P)


def _scalar_mult(scalar: int, point: Point) -> Point:
    result = IDENTITY
    addend = point
    while scalar > 0:
        if scalar & 1:
            result = _point_add(result, addend)
        addend = _point_add(addend, addend)
        scalar >>= 1
    return result


def _point_equal(left: Point, right: Point) -> bool:
    x1, y1, z1, _t1 = left
    x2, y2, z2, _t2 = right
    return (x1 * z2 - x2 * z1) % P == 0 and (y1 * z2 - y2 * z1) % P == 0


def _point_encode(point: Point) -> bytes:
    x, y, z, _t = point
    z_inv = pow(z, P - 2, P)
    x = x * z_inv % P
    y = y * z_inv % P
    encoded = bytearray(y.to_bytes(32, "little"))
    if x & 1:
        encoded[31] |= 0x80
    return bytes(encoded)


def _point_decode(encoded: bytes) -> Point | None:
    if len(encoded) != PUBLIC_KEY_BYTES:
        return None
    sign = encoded[31] >> 7
    y = int.from_bytes(encoded, "little") & ((1 << 255) - 1)
    x = _recover_x(y, sign)
    if x is None:
        return None
    if x == 0 and sign:
        return None
    if (-x * x + y * y - 1 - D * x * x * y * y) % P != 0:
        return None
    return (x, y, 1, x * y % P)


def is_valid_public_key(public_key: bytes) -> bool:
    point = _point_decode(public_key)
    if point is None:
        return False
    return not _point_equal(_scalar_mult(8, point), IDENTITY)


def _clamp_scalar(digest_value: bytes) -> int:
    scalar = int.from_bytes(digest_value[:32], "little")
    scalar &= (1 << 254) - 8
    scalar |= 1 << 254
    return scalar


def public_key_from_seed(seed: bytes) -> bytes:
    if len(seed) != SEED_BYTES:
        raise ValueError("Ed25519 seed must be 32 bytes")
    digest_value = hashlib.sha512(seed).digest()
    scalar = _clamp_scalar(digest_value)
    return _point_encode(_scalar_mult(scalar, BASE))


def key_id(public_key: bytes) -> str:
    if len(public_key) != PUBLIC_KEY_BYTES:
        raise ValueError("Ed25519 public key must be 32 bytes")
    return hashlib.sha256(public_key).hexdigest()[:16]


def sign(message: bytes, seed: bytes) -> bytes:
    if len(seed) != SEED_BYTES:
        raise ValueError("Ed25519 seed must be 32 bytes")
    digest_value = hashlib.sha512(seed).digest()
    scalar = _clamp_scalar(digest_value)
    prefix = digest_value[32:]
    public = _point_encode(_scalar_mult(scalar, BASE))
    r = int.from_bytes(hashlib.sha512(prefix + message).digest(), "little") % L
    r_encoded = _point_encode(_scalar_mult(r, BASE))
    k = int.from_bytes(hashlib.sha512(r_encoded + public + message).digest(), "little") % L
    s = (r + k * scalar) % L
    return r_encoded + s.to_bytes(32, "little")


def verify(message: bytes, signature: bytes, public_key: bytes) -> bool:
    if len(signature) != SIGNATURE_BYTES or len(public_key) != PUBLIC_KEY_BYTES:
        return False
    r_encoded = signature[:32]
    s = int.from_bytes(signature[32:], "little")
    if s >= L:
        return False
    public_point = _point_decode(public_key)
    r_point = _point_decode(r_encoded)
    if public_point is None or r_point is None:
        return False
    if _point_equal(_scalar_mult(8, public_point), IDENTITY):
        return False
    k = int.from_bytes(hashlib.sha512(r_encoded + public_key + message).digest(), "little") % L
    left = _scalar_mult(s, BASE)
    right = _point_add(r_point, _scalar_mult(k, public_point))
    return _point_equal(left, right)
