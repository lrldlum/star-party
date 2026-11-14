// MD4, MD5 and HMAC-MD5 in plain TypeScript. Only used for the NTLMv2 "guest"
// login (empty password). Nothing here protects a secret.

function rotl(x: number, n: number) {
  return (x << n) | (x >>> (32 - n));
}

function pad(msg: Uint8Array): { words: Uint32Array; blocks: number } {
  const bitLen = msg.length * 8;
  const total = ((msg.length + 8) >> 6) + 1;
  const bytes = new Uint8Array(total * 64);
  bytes.set(msg);
  bytes[msg.length] = 0x80;
  const lo = bitLen >>> 0;
  const hi = Math.floor(bitLen / 0x100000000);
  const end = total * 64 - 8;
  for (let i = 0; i < 4; i++) {
    bytes[end + i] = (lo >>> (8 * i)) & 0xff;
    bytes[end + 4 + i] = (hi >>> (8 * i)) & 0xff;
  }
  const words = new Uint32Array(total * 16);
  for (let i = 0; i < words.length; i++) {
    words[i] = bytes[i * 4] | (bytes[i * 4 + 1] << 8) | (bytes[i * 4 + 2] << 16) | (bytes[i * 4 + 3] << 24);
  }
  return { words, blocks: total };
}

function out(state: number[]): Uint8Array {
  const o = new Uint8Array(16);
  state.forEach((v, i) => {
    for (let j = 0; j < 4; j++) o[i * 4 + j] = (v >>> (8 * j)) & 0xff;
  });
  return o;
}

export function md4(msg: Uint8Array): Uint8Array {
  const { words, blocks } = pad(msg);
  let a = 0x67452301, b = 0xefcdab89, c = 0x98badcfe, d = 0x10325476;
  const F = (x: number, y: number, z: number) => (x & y) | (~x & z);
  const G = (x: number, y: number, z: number) => (x & y) | (x & z) | (y & z);
  const H = (x: number, y: number, z: number) => x ^ y ^ z;
  for (let blk = 0; blk < blocks; blk++) {
    const X = words.subarray(blk * 16, blk * 16 + 16);
    const [aa, bb, cc, dd] = [a, b, c, d];
    for (const i of [0, 4, 8, 12]) {
      a = rotl((a + F(b, c, d) + X[i]) | 0, 3);
      d = rotl((d + F(a, b, c) + X[i + 1]) | 0, 7);
      c = rotl((c + F(d, a, b) + X[i + 2]) | 0, 11);
      b = rotl((b + F(c, d, a) + X[i + 3]) | 0, 19);
    }
    for (const i of [0, 1, 2, 3]) {
      a = rotl((a + G(b, c, d) + X[i] + 0x5a827999) | 0, 3);
      d = rotl((d + G(a, b, c) + X[i + 4] + 0x5a827999) | 0, 5);
      c = rotl((c + G(d, a, b) + X[i + 8] + 0x5a827999) | 0, 9);
      b = rotl((b + G(c, d, a) + X[i + 12] + 0x5a827999) | 0, 13);
    }
    for (const i of [0, 2, 1, 3]) {
      a = rotl((a + H(b, c, d) + X[i] + 0x6ed9eba1) | 0, 3);
      d = rotl((d + H(a, b, c) + X[i + 8] + 0x6ed9eba1) | 0, 9);
      c = rotl((c + H(d, a, b) + X[i + 4] + 0x6ed9eba1) | 0, 11);
      b = rotl((b + H(c, d, a) + X[i + 12] + 0x6ed9eba1) | 0, 15);
    }
    a = (a + aa) | 0; b = (b + bb) | 0; c = (c + cc) | 0; d = (d + dd) | 0;
  }
  return out([a, b, c, d]);
}

const S = [7, 12, 17, 22, 5, 9, 14, 20, 4, 11, 16, 23, 6, 10, 15, 21];
const K = Array.from({ length: 64 }, (_, i) => Math.floor(Math.abs(Math.sin(i + 1)) * 0x100000000) | 0);

export function md5(msg: Uint8Array): Uint8Array {
  const { words, blocks } = pad(msg);
  let a0 = 0x67452301, b0 = 0xefcdab89 | 0, c0 = 0x98badcfe | 0, d0 = 0x10325476;
  for (let blk = 0; blk < blocks; blk++) {
    const M = words.subarray(blk * 16, blk * 16 + 16);
    let A = a0, B = b0, C = c0, D = d0;
    for (let i = 0; i < 64; i++) {
      let f: number, g: number;
      if (i < 16) { f = (B & C) | (~B & D); g = i; }
      else if (i < 32) { f = (D & B) | (~D & C); g = (5 * i + 1) % 16; }
      else if (i < 48) { f = B ^ C ^ D; g = (3 * i + 5) % 16; }
      else { f = C ^ (B | ~D); g = (7 * i) % 16; }
      const s = S[(i >> 4) * 4 + (i % 4)];
      const tmp = D;
      D = C;
      C = B;
      B = (B + rotl((A + f + K[i] + M[g]) | 0, s)) | 0;
      A = tmp;
    }
    a0 = (a0 + A) | 0; b0 = (b0 + B) | 0; c0 = (c0 + C) | 0; d0 = (d0 + D) | 0;
  }
  return out([a0, b0, c0, d0]);
}

export function hmacMd5(key: Uint8Array, msg: Uint8Array): Uint8Array {
  let k = key.length > 64 ? md5(key) : key;
  const block = new Uint8Array(64);
  block.set(k);
  const ipad = new Uint8Array(64 + msg.length);
  const opad = new Uint8Array(64 + 16);
  for (let i = 0; i < 64; i++) {
    ipad[i] = block[i] ^ 0x36;
    opad[i] = block[i] ^ 0x5c;
  }
  ipad.set(msg, 64);
  opad.set(md5(ipad), 64);
  return md5(opad);
}
