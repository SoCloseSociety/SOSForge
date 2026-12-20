# PHIVOLCS is down, it is upstream, and the fix is a one-certificate swap

Lane T, 2026-12-20. Written for **lane B1**, which owns
`backend/app/sources/phivolcs.py`. Nothing here was applied: this is a
diagnosis with its fix proven against the live server.

Production state at the time of writing (`GET https://sosforge.soclose.co/api/sources`,
read-only, 2026-12-20): 33 sources, 1 down.

```
DOWN phivolcs | ConnectError: [SSL: CERTIFICATE_VERIFY_FAILED]
               certificate verify failed: unable to get local issuer certificate
```

## What is actually wrong

The diagnosis in the round-3 brief ("PHIVOLCS serves an incomplete certificate
chain, leaf only, so Python/certifi cannot build it") is **correct but one step
short of the cause**, and the missing step changes the fix from "defensible" to
"obvious".

`phivolcs.py` **already** does the right thing. Lines 133-178 embed the
intermediate the server omits and keep verification fully on:

```python
GLOBALSIGN_RSA_OV_SSL_CA_2018 = """..."""

def build_ssl_context() -> ssl.SSLContext:
    context = ssl.create_default_context(cafile=certifi.where())
    context.load_verify_locations(cadata=GLOBALSIGN_RSA_OV_SSL_CA_2018)
    return context
```

Its own comment predicted exactly today:

> "if PHIVOLCS moves to another CA the handshake fails closed and the source
> goes red, which is the honest failure for this product."

**That is what happened. PHIVOLCS rotated its certificate to a different
issuing CA.** Measured from this machine on 2026-12-20:

```
$ echo | openssl s_client -connect earthquake.phivolcs.dost.gov.ph:443 \
      -servername earthquake.phivolcs.dost.gov.ph | openssl x509 -noout -issuer -subject -dates

issuer=C=BE, O=GlobalSign nv-sa, CN=GlobalSign GCC R46 OV TLS CA 2025
subject=C=PH, ST=Metro Manila, L=Quezon City,
        O=Philippine Institute of Volcanology and Seismology (PHIVOLCS),
        CN=*.phivolcs.dost.gov.ph
notBefore=Nov 19 03:01:09 2026 GMT
notAfter=Jun  6 03:01:09 2027 GMT
```

The leaf is issued by **GlobalSign GCC R46 OV TLS CA 2025**. The bundled
intermediate is **GlobalSign RSA OV SSL CA 2018**. They do not chain. The new
leaf was issued **2026-11-19**, which dates the regression.

Two things remain true from the original diagnosis, verified here:

- The chain really is leaf-only. `openssl s_client` reports one certificate at
  index 0 and `Verify return code: 21 (unable to verify the first certificate)`.
  Python does not chase the AIA extension, by design; it is not a bug in httpx
  or certifi.
- The server does name the right intermediate in its AIA extension:
  `CA Issuers - URI:http://secure.globalsign.com/cacert/gsgccr46ovtlsca2025.crt`.

### Why 16 of 1110 polls still succeeded

A broken chain would fail every time. The 16 successes are consistent with a
front-end pool where some members are configured with the full chain and most
are not. It also means the failure is partly intermittent, which is why it did
not read as a hard outage sooner.

### What the bare-`curl` 403 was, and was not

Running `curl https://earthquake.phivolcs.dost.gov.ph/` from a Mac returns
**403**, which looked like a WAF blocking us behind the TLS problem. It is not
a second blocker. It is `curl`'s default User-Agent being refused. With the
product's own headers the same request returns 200 (below).

A direct test from the production egress was **blocked by this session's
permission guard**, so the 403's behaviour from the VPS is inferred, not
measured. The inference is well supported: production logged 16 outright
successes with these same headers, so nothing on that path is WAF-blocked when
TLS completes.

## The fix, proven

Swap the bundled intermediate for the one the AIA names. The new anchor,
`GlobalSign Root R46`, is **already in certifi** (checked, 2026-12-20), so
nothing else changes and verification stays fully on.

```
$ curl -sS -o gsgccr46ovtlsca2025.crt \
    http://secure.globalsign.com/cacert/gsgccr46ovtlsca2025.crt
$ openssl x509 -inform DER -in gsgccr46ovtlsca2025.crt -out gsgccr46ovtlsca2025.pem

subject=C=BE, O=GlobalSign nv-sa, CN=GlobalSign GCC R46 OV TLS CA 2025
issuer=C=BE, O=GlobalSign nv-sa, CN=GlobalSign Root R46
notBefore=Sep 17 02:55:56 2025 GMT
notAfter=Jun 23 00:00:00 2029 GMT
```

Handshake, with certifi plus that one certificate and nothing weakened:

```
TLS OK, verification fully on. cipher: TLS_AES_256_GCM_SHA384
```

And the whole fetch, with `phivolcs.py`'s own `USER_AGENT`, `Accept` and
`Accept-Encoding`:

```
status 200   bytes 1950107   bulletin links 1094
```

**That is the source fully restored.** 1.95 MB of the page, 1094 bulletin
links, which is the shape the normalizer expects.

## Recommendation, with the trade-off stated plainly

**Recommended: swap the certificate. Keep BOTH, at least through the
rotation.** `load_verify_locations(cadata=...)` accepts a concatenation, so
embed the 2025 intermediate next to the 2018 one. Cost: about 25 lines of
public CA material. Benefit: the source comes back, verification stays on, and
a host still presenting the old leaf (the pool is inconsistent) keeps working.
Drop the 2018 certificate once `/api/sources` has shown `phivolcs` green for a
few days.

**Not recommended, and it should not be reached for: `verify=False`.** It is
one line and it would also "work". It would also accept any certificate from
anyone for a feed this product presents as authoritative about where the ground
is shaking, over a path with no other integrity guarantee. That is not a
trade-off worth making for a source whose whole value is being the official
Philippine bulletin. Bundling a public intermediate adds no trust that certifi
does not already extend to GlobalSign's roots; disabling verification removes
all of it. The two are not the same kind of change and should not be weighed as
if they were.

**The real remaining weakness is that this recurs.** The 2018 certificate was
embedded for the same reason, and it went stale silently. Two cheap guards,
either of which would have caught it:

1. Make the handshake failure name the cause. Catching `ssl.SSLCertVerificationError`
   and reporting `last_error` as "PHIVOLCS chain incomplete and the bundled
   intermediate (<CN>) does not match the leaf's issuer (<CN>)" turns a generic
   `CERTIFICATE_VERIFY_FAILED` into a one-line diagnosis in `/api/sources`.
2. Have `make smoke` or the audit assert that the bundled intermediate's
   subject still equals the live leaf's issuer. That check is three lines and
   it fires *before* the certificate expires rather than after.

The leaf expires **2027-06-06**, so this will happen again inside six months.

## Also found, same agency, for the licence register

`https://volcano.phivolcs.dost.gov.ph/user/policy` has the **same class of
defect** (TLS failure, "unable to verify the first certificate"). The identical
document is served with a valid chain from `https://wovodat.phivolcs.dost.gov.ph/user/policy`.
That document matters commercially, not just operationally -- see
`tasks/spec-licences-sources.md`, row 26: PHIVOLCS's own published data policy
says "Redistribution or charging for access to DOST-PHIVOLCS data is
prohibited."
