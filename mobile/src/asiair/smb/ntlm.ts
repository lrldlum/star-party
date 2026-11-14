// NTLMSSP for the two logins an ASIAIR share accepts: anonymous (null session)
// and "guest" with an empty password (NTLMv2). Wrapped in SPNEGO for SMB2.

import { hmacMd5, md4 } from "./hash";
import { ascii, concat, fromAscii, msToFiletime, randomBytes, u16, u32, utf16le, Writer } from "./bytes";

const SIG = ascii("NTLMSSP\0");
const F_UNICODE = 0x00000001;
const F_REQUEST_TARGET = 0x00000004;
const F_NTLM = 0x00000200;
const F_ANONYMOUS = 0x00000800;
const F_ALWAYS_SIGN = 0x00008000;
const F_EXTENDED = 0x00080000;
const F_TARGET_INFO = 0x00800000;
const F_128 = 0x20000000;
const F_56 = 0x80000000;
const BASE_FLAGS = (F_UNICODE | F_REQUEST_TARGET | F_NTLM | F_ALWAYS_SIGN | F_EXTENDED | F_TARGET_INFO | F_128 | F_56) >>> 0;

export type Credentials = { kind: "anonymous" } | { kind: "user"; user: string; password: string; domain?: string };

export function negotiateMessage(): Uint8Array {
  return new Writer(40).bytes(SIG).u32(1).u32(BASE_FLAGS).zeros(16).done();
}

export type Challenge = { flags: number; serverChallenge: Uint8Array; targetInfo: Uint8Array; timestamp?: Uint8Array };

export function parseChallenge(msg: Uint8Array): Challenge {
  if (fromAscii(msg, 0, 8) !== "NTLMSSP\0" || u32(msg, 8) !== 2) throw new Error("Not an NTLM challenge");
  const flags = u32(msg, 20);
  const serverChallenge = msg.slice(24, 32);
  let targetInfo = new Uint8Array(0);
  if (msg.length >= 48) {
    const len = u16(msg, 40);
    const off = u32(msg, 44);
    targetInfo = msg.slice(off, off + len);
  }
  // MsvAvTimestamp (id 7) if the server sent one.
  let timestamp: Uint8Array | undefined;
  for (let o = 0; o + 4 <= targetInfo.length; ) {
    const id = u16(targetInfo, o);
    const len = u16(targetInfo, o + 2);
    if (id === 0) break;
    if (id === 7 && len === 8) timestamp = targetInfo.slice(o + 4, o + 12);
    o += 4 + len;
  }
  return { flags, serverChallenge, targetInfo, timestamp };
}

export function authenticateMessage(ch: Challenge, cred: Credentials): Uint8Array {
  let lm: Uint8Array;
  let nt: Uint8Array;
  let domain: Uint8Array = new Uint8Array(0);
  let user: Uint8Array = new Uint8Array(0);
  let flags = (BASE_FLAGS & ch.flags) | F_UNICODE | F_NTLM;
  if (cred.kind === "anonymous") {
    lm = new Uint8Array(1);
    nt = new Uint8Array(0);
    flags |= F_ANONYMOUS;
  } else {
    domain = utf16le(cred.domain ?? "");
    user = utf16le(cred.user);
    const ntHash = md4(utf16le(cred.password));
    const ntowf = hmacMd5(ntHash, utf16le(cred.user.toUpperCase() + (cred.domain ?? "")));
    const clientChallenge = randomBytes(8);
    const ts = ch.timestamp ?? msToFiletime(Date.now());
    const temp = concat([
      new Uint8Array([1, 1, 0, 0, 0, 0, 0, 0]),
      ts,
      clientChallenge,
      new Uint8Array(4),
      ch.targetInfo,
      new Uint8Array(4),
    ]);
    const proof = hmacMd5(ntowf, concat([ch.serverChallenge, temp]));
    nt = concat([proof, temp]);
    lm = new Uint8Array(24);
  }
  flags = flags >>> 0;
  const workstation = utf16le("STARPARTY");
  const headerLen = 64;
  const fields = [lm, nt, domain, user, workstation, new Uint8Array(0)];
  const w = new Writer(headerLen + 512).bytes(SIG).u32(3);
  let off = headerLen;
  for (const f of fields) {
    w.u16(f.length).u16(f.length).u32(off);
    off += f.length;
  }
  w.u32(flags);
  for (const f of fields) w.bytes(f);
  return w.done();
}

// ---- SPNEGO (just enough DER for NegTokenInit / NegTokenResp) ----

function derLen(n: number): Uint8Array {
  if (n < 0x80) return new Uint8Array([n]);
  if (n < 0x100) return new Uint8Array([0x81, n]);
  return new Uint8Array([0x82, n >> 8, n & 0xff]);
}

function tlv(tag: number, body: Uint8Array): Uint8Array {
  return concat([new Uint8Array([tag]), derLen(body.length), body]);
}

const OID_SPNEGO = new Uint8Array([0x06, 0x06, 0x2b, 0x06, 0x01, 0x05, 0x05, 0x02]);
const OID_NTLM = new Uint8Array([0x06, 0x0a, 0x2b, 0x06, 0x01, 0x04, 0x01, 0x82, 0x37, 0x02, 0x02, 0x0a]);

export function spnegoInit(ntlmToken: Uint8Array): Uint8Array {
  const mechTypes = tlv(0xa0, tlv(0x30, OID_NTLM));
  const mechToken = tlv(0xa2, tlv(0x04, ntlmToken));
  const negTokenInit = tlv(0xa0, tlv(0x30, concat([mechTypes, mechToken])));
  return tlv(0x60, concat([OID_SPNEGO, negTokenInit]));
}

export function spnegoResp(ntlmToken: Uint8Array): Uint8Array {
  return tlv(0xa1, tlv(0x30, tlv(0xa2, tlv(0x04, ntlmToken))));
}

/** Pull the NTLMSSP message out of whatever wrapping the server used. */
export function extractNtlm(blob: Uint8Array): Uint8Array | null {
  outer: for (let i = 0; i + 8 <= blob.length; i++) {
    for (let j = 0; j < 8; j++) if (blob[i + j] !== SIG[j]) continue outer;
    return blob.slice(i);
  }
  return null;
}
