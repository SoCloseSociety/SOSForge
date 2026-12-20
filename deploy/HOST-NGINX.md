# The host vhost: two CSP headers, and the command to fix it

Lane T, 2026-12-20. **Nothing in here was applied.** It is a change for the
owner to run, written out exactly, with the reason and the blast radius.

Why this lives in `deploy/` and not in `tasks/`: lane T's file ownership this
round covers `deploy/` outright but only `tasks/spec-licences*` under `tasks/`.
The host vhost is a deployment artefact, so this is its correct home anyway.

## What is served today

`https://sosforge.soclose.co/` sends **two** `Content-Security-Policy`
headers. Measured read-only, 2026-12-20:

```
$ curl -sS -D- -o /dev/null https://sosforge.soclose.co/ | grep -i content-security-policy

content-security-policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline';
  img-src 'self' data: blob: https:; connect-src 'self' ws: wss: https://tiles.openfreemap.org;
  worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'self'; form-action 'self'

content-security-policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline';
  img-src 'self' data: blob: https:; connect-src 'self' wss: https://tiles.openfreemap.org
  https://basemaps.cartocdn.com https://*.basemaps.cartocdn.com;
  worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'self'
```

The first comes from the container (`deploy/nginx.conf:96`, versioned in this
repo). The second comes from the host vhost
(`/etc/nginx/sites-available/sosforge.soclose.co:31`), which is not versioned
anywhere.

**Browsers enforce the intersection of multiple CSP headers**, so today's
effective policy is correct, and it is correct by accident:

- `connect-src` intersects to `'self' wss: https://tiles.openfreemap.org`. The
  host's `basemaps.cartocdn.com` entries are **blocked by the container's
  policy**, which is what saves us -- CLAUDE.md records CARTO's free raster
  tiles as abandoned in 2026-09 ("API KEY REQUIRED"). The container's bare
  `ws:` is likewise blocked by the host's policy, which is right for a TLS-only
  site.
- `form-action` is only declared by the container. CSP's `form-action` does not
  fall back to `default-src`, so the host policy imposes no restriction there
  and the container's `'self'` is what is enforced. It survives, but only
  because the container still sends it.

So: the map works, forms are restricted, and nothing is broken right now. The
problem is structural. **One of the two copies is a stale, unversioned
duplicate of the other, and it has already drifted twice** -- it kept a dead
CDN for three months and never learnt `form-action`. It will drift again, and
next time the drift may land in the direction that breaks the map instead of
the direction that happens to be harmless.

## Nothing to fix on our side

`deploy/nginx.conf` is already correct: no `cartocdn`, `form-action 'self'`
present, the tile host named. Checked across every file this lane owns --
`grep -rn cartocdn deploy/ .github/ Makefile .env.example docker-compose.yml`
returns nothing. The whole defect is host-side.

## Blast radius: read this before touching the host nginx

That nginx serves **15 vhosts**, i.e. most of the fleet's public surface:

```
000-catchall          edunovafrance.com      ellisflowersamui.com   elnino
esf.soclose.co        estateforge.soclose.co idab.soclose.co        leadsforge.soclose.co
neowatch.soclose.co   olivier.soclose.co     pariessportif          samuivisatech.com
sosforge.soclose.co   visatech.soclose.co    vps2.soclose.co
```

A bad edit plus a reload takes all of them down, not just SOSForge. Hence: back
up first, `nginx -t` before reloading, and `reload` rather than `restart`.

## The recommended change: delete the host's CSP line

Make the container the single source of truth. The policy then lives in
`deploy/nginx.conf`, in git, reviewed, and deployed atomically with the
frontend that depends on it -- so it cannot diverge from the app whose tile
host it has to name.

**Trade-off, stated plainly.** If the container ever stops sending a CSP, the
site has none; the host is no longer a backstop. Against that: the backstop is
what caused the problem, the container header is version-controlled and the
host one is not, and the only pages that would lose a CSP in the failure case
are nginx's own static error pages, which run no script. The alternative --
keeping two copies byte-identical -- is the state we are already in, and it has
not held once.

Run as root on the helper VPS (`212.227.202.92`):

```bash
# 0. Be sure exactly one line matches, before changing anything.
grep -c 'add_header Content-Security-Policy' /etc/nginx/sites-available/sosforge.soclose.co
#    expected: 1

# 1. Timestamped backup, kept outside sites-enabled so nginx never reads it.
cp -a /etc/nginx/sites-available/sosforge.soclose.co \
      /root/sosforge.soclose.co.bak.$(date +%Y%m%d-%H%M%S)

# 2. Remove the host's CSP line, and ONLY that line. The comment above it
#    ("Le site ne charge que son propre code, les tuiles CARTO...") is also
#    stale -- it names CARTO -- so it goes with it.
sed -i -e '/^\s*# Le site ne charge que son propre code/d' \
       -e '/^\s*add_header Content-Security-Policy/d' \
       /etc/nginx/sites-available/sosforge.soclose.co

# 3. Prove the whole configuration still parses. 15 vhosts depend on this.
nginx -t

# 4. Only if step 3 said "test is successful". Reload, never restart.
systemctl reload nginx

# 5. Verify: exactly ONE CSP header, and it is the container's.
curl -sS -D- -o /dev/null https://sosforge.soclose.co/ | grep -ci content-security-policy
#    expected: 1
curl -sS -D- -o /dev/null https://sosforge.soclose.co/ | grep -i content-security-policy
#    expected: the one naming tiles.openfreemap.org AND form-action 'self',
#    with no cartocdn
```

Rollback, if step 3 or step 5 disappoints:

```bash
cp -a /root/sosforge.soclose.co.bak.<timestamp> \
      /etc/nginx/sites-available/sosforge.soclose.co
nginx -t && systemctl reload nginx
```

## If you would rather keep a host-side CSP

Then it must be byte-identical to `deploy/nginx.conf:96`, or the intersection
starts deciding policy by accident again. Replace line 31 with exactly this,
and re-sync it by hand every time `deploy/nginx.conf` changes:

```
    add_header Content-Security-Policy "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https:; connect-src 'self' ws: wss: https://tiles.openfreemap.org; worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'self'; form-action 'self'" always;
```

This is the weaker option and it is offered only because it is the owner's
call, not this lane's. "Re-sync it by hand every time" is precisely the
instruction that was not followed between 2026-09 and today.

## One other thing worth knowing about that host

`/etc/docker/daemon.json` on this machine sets the json-file log driver
defaults:

```json
{"log-driver":"json-file","log-opts":{"max-size":"10m","max-file":"3"}}
```

Until 2026-12-20 the compose `api` service had no `logging:` block of its own
and was bounded only by that host file -- a file this repo does not own, does
not version and does not check, on a host shared with nine other products.
`docker-compose.yml` now declares the same 3 x 10 MB on `api` explicitly, so a
rebuilt or migrated host without that daemon.json no longer means an unbounded
log from the chattiest service in the stack.
