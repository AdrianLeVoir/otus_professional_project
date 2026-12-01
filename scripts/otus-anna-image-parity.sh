#!/usr/bin/env bash
# Read-only image content parity across Docker manifest/config representations.
set -Eeuo pipefail
SSH=(ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=9)
digest(){ python3 -c 'import json,sys,hashlib; a=json.load(sys.stdin); assert len(a)==2; print("\n".join(hashlib.sha256(json.dumps({k:x[k] for k in ("Config","RootFS","Architecture","Os")},sort_keys=True,separators=(",",":")).encode()).hexdigest() for x in a))'; }
"${SSH[@]}" -J nyx methida 'set -e; test "$(docker inspect anna-prod-web-1 --format "{{.Image}}")" = "$(docker image inspect anna-prod-web:latest --format "{{.Id}}")"; test "$(docker inspect anna-prod-api-1 --format "{{.Image}}")" = "$(docker image inspect anna-prod-api:latest --format "{{.Id}}")"'
a=$("${SSH[@]}" -J nyx methida 'docker image inspect anna-prod-web:latest anna-prod-api:latest' | digest)
b=$("${SSH[@]}" nyx 'docker image inspect anna-prod-web:latest anna-prod-api:latest' | digest)
[[ "$a" == "$b" && $(wc -l <<< "$a") == 2 ]]
echo ANNA_WEB_API_RUNTIME_IMAGE_PARITY=PASS
