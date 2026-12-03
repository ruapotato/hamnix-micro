#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 David Hamner
"""vectors.py OUT.json -- the known-answer vectors of lib/crypto, each RFC
vector first checked against Python's `cryptography` (OpenSSL), and a few
more made with it (an OpenSSH chacha20-poly1305 packet, a long Ed25519
message, Poly1305 at every length up to 40).  tests/crypto/genkat.py turns
the file into lib/crypto/kat.ad."""
import hashlib, struct
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms
from cryptography.hazmat.primitives.poly1305 import Poly1305
from cryptography.hazmat.primitives import serialization as ser
H=bytes.fromhex
def raw(k): return k.public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)
def x25519(k,u): return X25519PrivateKey.from_private_bytes(k).exchange(X25519PublicKey.from_public_bytes(u))
# RFC 7748 5.2
v1=x25519(H("a546e36bf0527c9d3b16154b82465edd62144c0ac1fc5a18506a2244ba449ac4"),H("e6db6867583030db3594c1a424b15f7c726624ec26b3353b10a903a6d0ab1c4c"))
assert v1.hex()=="c3da55379de9c6908e94ea4df28d084f32eccf03491c71f754b4075577a28552", v1.hex()
v2=x25519(H("4b66e9d4d1b4673c5ad22691957d6af5c11b6421e0ea01d42ca4169e7918ba0d"),H("e5210f12786811d3f4b7959d0538ae2c31dbe7106fc03c3efc4cd549c715a493"))
assert v2.hex()=="95cbde9476e8907d7aade45cb4b873f88b595a68799fa152e6f8f7647aac7957", v2.hex()
a=X25519PrivateKey.from_private_bytes(H("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a"))
assert raw(a.public_key()).hex()=="8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a"
b=X25519PrivateKey.from_private_bytes(H("5dab087e624a8a4b79e17f8b83800ee66f3bb1292618b6fd1c2f8b27ff88e0eb"))
assert raw(b.public_key()).hex()=="de9edb7d7b7dc1b4d35b61c2ece435373f8343c85b78674dadfc7e146f882b4f"
assert a.exchange(b.public_key()).hex()=="4a5d9d5ba4ce2de1728e3bf480350f25e07e21c947d19e3376f09b3c1e161742"
# RFC 8032 7.1 tests 1-3
t=[("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60","","e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b"),
   ("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb","72","92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00"),
   ("c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7","af82","6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a")]
ed=[]
for sk,m,sig in t:
    k=Ed25519PrivateKey.from_private_bytes(H(sk))
    s=k.sign(H(m)); assert s.hex()==sig
    ed.append((sk,raw(k.public_key()).hex(),m,sig))
# a longer one of our own
k=Ed25519PrivateKey.from_private_bytes(hashlib.sha256(b"hamnix kat").digest())
m=bytes(range(256))*2+b"x"
ed.append((hashlib.sha256(b"hamnix kat").hexdigest(), raw(k.public_key()).hex(), m.hex(), k.sign(m).hex()))
# RFC 8439 2.3.2 block, 2.5.2 poly
key=bytes(range(32))
blk=Cipher(algorithms.ChaCha20(key, struct.pack("<I",1)+H("000000090000004a00000000")),None).encryptor().update(bytes(64))
assert blk.hex().startswith("10f1e7e4d13b5915500fdd1fa32071c4"), blk.hex()
pk=H("85d6be7857556d337f4452fe42d506a80103808afb0db2fd4abff6af4149f51b")
tag=Poly1305.generate_tag(pk,b"Cryptographic Forum Research Group")
assert tag.hex()=="a8061dc1305136c6c22b8baf0c0127a9"
# poly1305 edge: lengths 0..40 with a fixed key, as one hash over all tags
pk2=hashlib.sha256(b"pk2").digest()
acc=b"".join(Poly1305.generate_tag(pk2,bytes((i*7)&255 for i in range(n))) for n in range(0,41))
polyall=hashlib.sha256(acc).hexdigest()
# chacha20-poly1305@openssh.com packet
K=hashlib.sha512(b"ssh key").digest()
seq=0x01020304
payload=bytes((i*13+5)&255 for i in range(57))
pkt=struct.pack(">I",len(payload))+payload
def cc(key,ctr,seq,data):
    return Cipher(algorithms.ChaCha20(key, struct.pack("<Q",ctr)+struct.pack(">Q",seq)),None).encryptor().update(data)
enc=cc(K[32:],0,seq,pkt[:4])+cc(K[:32],1,seq,pkt[4:])
polykey=cc(K[:32],0,seq,bytes(32))
sshpkt=enc+Poly1305.generate_tag(polykey,enc)
sha=[("616263","ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"),
     ("", hashlib.sha256(b"").hexdigest()),
     (b"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq".hex(),"248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1")]
for m,h in sha: assert hashlib.sha256(H(m)).hexdigest()==h
s5=[("616263",hashlib.sha512(b"abc").hexdigest()),("",hashlib.sha512(b"").hexdigest()),
    (b"abcdefghbcdefghicdefghijdefghijkefghijklfghijklmghijklmnhijklmnoijklmnopjklmnopqklmnopqrlmnopqrsmnopqrstnopqrstu".hex(),"8e959b75dae313da8cf4f72814fc143f8f7779c6eb9f7fa17299aeadb6889018501d289e4900f7e4331b99dec4b5433ac7d329eeb6dd26545e96e55b874be909")]
for m,h in s5: assert hashlib.sha512(H(m)).hexdigest()==h
long1000=bytes((i*31+7)&255 for i in range(1000))
sha256_1000=hashlib.sha256(long1000).hexdigest(); sha512_1000=hashlib.sha512(long1000).hexdigest()
# x25519 iterated once from 9
k=u=(9).to_bytes(32,'little')
r=x25519(k,u); assert r.hex()=="422c8e7a6227d7bca1350b3e2bb7279f7897b87bb6854b783c60e80311ae3079"
import json
json.dump(dict(sha=sha,s5=s5,sha256_1000=sha256_1000,sha512_1000=sha512_1000,ed=ed,blk=blk.hex(),polyall=polyall,
  K=K.hex(),seq=seq,payload=payload.hex(),sshpkt=sshpkt.hex()),open(__import__("sys").argv[1],"w"))
print("vectors ok")
