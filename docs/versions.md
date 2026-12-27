# Versions

Every version this platform is built and verified against. All of them were
checked on the reference workstation on **2026-09-15/16**; the commands to
re-verify are at the bottom.

A pin here is not a preference. In several cases below the *wrong* version is
the one that wins `$PATH` on the reference machine, and in at least two of them
the failure is silent.

---

## Toolchain

| Tool | Pinned | Verified | Where it is enforced |
|---|---|---|---|
| Terraform | **1.16.2** | `terraform version` | `~/.local/bin/terraform`; roots require `>= 1.9.0` |
| OpenTofu | **1.12.6** | `tofu version` | drop-in alternative; not used by default |
| tflint | **0.64.0** | `tflint --version` | `make lint` |
| checkov | **3.3.17** | `checkov --version` | `make security`, CI |
| trivy | **0.74.0** | `trivy --version` | `make security`, `push-images.sh` |
| kubectl | **1.36.3** | `kubectl version --client` | `/opt/homebrew/bin/kubectl` |
| Python | **3.11** | `.python-version` | `requires-python = ">=3.11"` |
| uv | **0.11.7** | `uv --version` | pinned image in the Dockerfiles |
| Node | **24.22.3** (24 LTS, floor 24.22.1; see §1) | `node --version` in the image | `NODE_VERSION`, asserted against the `NODE_IMAGE` digest at build |
| gcloud SDK | **483.0.0** | `gcloud version` | `prerequisites.sh` |
| shellcheck | **0.11.0** | `shellcheck --version` | `make lint`, CI |
| jq | **1.7.1** | `jq --version` | `prerequisites.sh` |
| bash | **3.2.57** (macOS) | `bash --version` | see §4 |

### Terraform providers

| Provider | Constraint | Locked build |
|---|---|---|
| `hashicorp/google` | `~> 6.0` | **6.50.0** |
| `hashicorp/google-beta` | `~> 6.0` | **6.50.0** |
| `hashicorp/random` | `~> 3.0` | **3.9.1** |

Constraints live in each root's `versions.tf`; the **exact** build is pinned by
`.terraform.lock.hcl`, which is committed. A lock file that is not committed
means two operators can apply the same configuration through two different
provider builds and get two different results.

### Container bases (digest-pinned in `images/*/Dockerfile`)

| Image | Tag | Digest (truncated) |
|---|---|---|
| Python | `python:3.11-slim-bookworm` | `sha256:528257d4...` |
| Node | `node:24-bookworm-slim` (Node 24.22.3, npm 11.19.1) | `sha256:dc26ae92...` |
| uv | `ghcr.io/astral-sh/uv:0.11.7` | `sha256:240fb85a...` |
| Playwright | `playwright==1.63.0` (pip) | — |
| Claude Code CLI | `@anthropic-ai/claude-code@2.1.358` (2026-12-24; `claude-opus-5-6` needs 2.1.354 or newer, and 2.1.330 would refuse it) | — |
| Codex CLI | `@openai/codex@0.154.0` | — |

Every `FROM` carries a digest, so a rebuild in six months produces the same
toolchain rather than whatever the tag points at that day.

### Model pins (one per model class)

The model each class runs is stated once, in `terraform/infra/locals.tf`
`runner_models` ([design/model-per-step.md](design/model-per-step.md) §4.2);
`tests/unit/scripts/test_model_pins.py` holds every class-pin literal under
`apps/` equal to it.

| Class | Pinned ID | Since |
|---|---|---|
| `opus` | `claude-opus-5-6` | 2026-12-26 (was `claude-opus-5-5`) |
| `fable` | `claude-fable-5-2` | 2026-11-23 (was `claude-fable-5-1`) |
| `sonnet` | `claude-sonnet-5-6` | 2026-12-26 (was `claude-sonnet-5-5`) |
| `haiku` | `claude-haiku-5-5` | 2026-11-06 |

### Agent image toolbox

What an agent in `agent-runtime-base` can run besides the language toolchains
above (`git`, `jq`, `rg`, `fd`, `curl`, `wget`, `make`, `build-essential` come
from Debian's apt and move with `apt-get upgrade`). Each row is a vendor's
prebuilt linux/amd64 release, pinned and sha256-verified in
`images/agent-runtime-base/Dockerfile`, which records where every checksum
came from. `tests/unit/scripts/test_agent_toolbox_image.py` fails when this
table and the Dockerfile disagree.

The versions were chosen **against the promote gate**, not by recency: on
2026-10-01 each artifact was scanned with trivy 0.74.0 using the release's own
filter (fixable HIGH/CRITICAL). That is why two of them differ from the
operator pins in the table at the top. tofu, tflint and trivy were re-scanned
on 2026-10-06 with trivy 0.75.0 (DB updated 2026-10-05T19:07Z), and
tofu and tflint again on 2026-10-09 (DB updated 2026-10-08T19:05Z): no newer
release of either, and the same findings.

| Tool | In the image | Default build | Why this version |
|---|---|---|---|
| `gh` | **2.108.0** | yes | newest; go1.27.5 and x/net 0.64.0 fix CVE-2026-97044, -97048, -97049, -97050 and -97053 (2.105.0 was go1.27.4, x/net 0.62.0; 2026-12-24); go1.27.4 fixed CVE-2026-97054 (2.103.3 was go1.27.3; 2026-11-20); go1.27.3 and x/net 0.60.0 had fixed CVE-2026-78667 and -78669 (2026-10-31) |
| `gcloud` | **596.0.2** | yes | newest (2026-12-24); its `gcloud-crc32c` and `gke-gcloud-auth-plugin` are go1.27.5, which fixes CVE-2026-97044 (stdlib), -97048, -97049, -97050 and -97053 in them (595.0.0's were go1.27.4); the plugin's x/net v0.63.0 still carries CVE-2026-97044 (fixed in 0.64.0), unfixed upstream: that one finding is accepted by the owner on 2026-12-25 until 2026-12-31 (re-measured 2026-12-25: 596.0.2 is still the newest; see below the table); 596.0.2's launcher accepts Python 3.11 to 3.14; before that 595.0.0 (2026-12-10): its bundled Python 3.14 is removed (7 fixable HIGHs in its site-packages) and gcloud runs on the image's 3.11 (595.0.0's launcher accepts 3.10 to 3.14); its `gcloud-crc32c` is go1.27.4 and its `gke-gcloud-auth-plugin` (also 595.0.0) go1.27.4 with x/net v0.62.0, which fix CVE-2026-111943, -97054 and -78661 in them (591.0.0's `gcloud-crc32c` was go1.27.2; the 592.0.0 plugin was go1.27.3 with x/net v0.61.0); workspace-apply's base is `google-cloud-cli:596.0.2-stable` (595.0.0-stable before 2026-12-24) (see below the table) |
| `kubectl` | **1.37.4** | yes | newest 1.37 release (re-measured 2026-12-25; the owner keeps the 1.37 line, 1.38.0 is not taken); its go1.26.11 and x/net v0.62.0 carry Go CVE-2026-97044, -97048, -97049 and -97053, accepted by the owner on 2026-12-25 until 2026-12-31 (see below the table); 1.37 is the only line that links x/net 0.57.0, which fixes CVE-2026-39821 (1.36.6, 1.35.10 and 1.34.13 link 0.56.0; refused from 2026-11-24); 1.37.4 is go1.26.11 with x/net v0.62.0 and x/text v0.43.0, which fix CVE-2026-78669, -78661 and -56851 (1.37.3 linked x/net v0.57.0 and x/text v0.40.0; 2026-12-10); go1.26.11 fixes CVE-2026-97054 (since 1.37.3), as go1.26.10 fixed CVE-2026-56857, -78667 and -111943; needs a **1.36 or newer** control plane (one minor of skew); operators pin 1.36.3 |
| `terraform` | **1.17.3** | yes | newest (re-measured 2026-12-25); its go1.26.11 and x/net v0.62.0 carry Go CVE-2026-97044, -97048, -97049 and -97053, accepted by the owner on 2026-12-25 until 2026-12-31 (see below the table); go1.26.11 fixes CVE-2026-97054 (1.17.1 and 1.17.2 are go1.26.10; 2026-12-06); x/net 0.62.0 and go-jose 4.1.6 (since 1.17.1) fix CVE-2026-78667, -78669 and -116587 (1.16.7 still has go-jose 4.1.4); operators and CI pin 1.16.2, whose Go 1.26.4 stdlib has 9 fixable HIGHs |
| `checkov` | **3.3.17** | yes | matches CI; isolated `uv tool` env, resolution pinned to 2026-10-01 |
| `shellcheck` | **0.11.0** | yes | matches the operator pin |
| `docker` | **29.10.2** | yes | CLI only, from Docker's bookworm `.deb`; no daemon, no socket; go1.27.5 fixes CVE-2026-97044, -97048, -97049, -97050 and -97053 (29.10.0 was go1.27.4; 2026-12-24); go1.27.4 fixed CVE-2026-97054 (29.9.2 and 29.9.3 are go1.26.10; 2026-11-20), as go1.26.10 fixed CVE-2026-78667 and -78669 |
| `trivy` | **0.77.0** | yes | newest (re-measured 2026-12-25); its go1.27.4 and x/net v0.62.0 carry Go CVE-2026-97044, -97048, -97049, -97050 and -97053, accepted by the owner on 2026-12-25 until 2026-12-31 (see below the table); go1.27.4 fixes CVE-2026-97054 (0.76.2 is go1.27.3; 2026-12-06); x/net 0.62.0; 0.76.2's go-jose 4.1.6 fixed CVE-2026-116587 (0.76.1 had 4.1.5); go1.27.3 and x/net 0.62.0 (0.76.1's go1.27.3 and x/net 0.60.0 fixed CVE-2026-78667 and -78669; 0.74.0 had grpc 1.82.1) |
| `coderabbit` | **0.9.1** | yes | the release the vendor's installer binds Linux to; checksum from its signed `SHA256SUMS`; 91.1 MiB on disk; nothing in it trivy can analyse (2026-10-26). Fetched from `cli.coderabbit.ai`, not the tool mirror; its key is a workspace secret ([worker-images.md](worker-images.md#coderabbit)) |
| `pgvector` | **0.8.7** | yes | a floor, not a pin: PGDG's `postgresql-16-pgvector` beside the test services' PostgreSQL 16, which floats with `APT_REFRESH` as the server does; the build refuses anything older than `PGVECTOR_MIN_VERSION` (0.8.7-1.pgdg12+2 was bookworm-pgdg's on 2026-11-12) and a package without `vector.control`. A branch's migrations `CREATE EXTENSION vector` against the worker's server (archived issue 2442, the owner, 2026-11-12); trivy does not track PGDG's packages ([test-services.md](test-services.md#the-catalogue-postgresql-16-one-entry)) |
| `tofu` | **1.13.1** | **no** | no release scans clean (2026-10-09): x/mod 0.39.0, grpc 1.83.1 (1.12.7 has eight) |
| `tflint` | **0.64.0** | **no** | no release scans clean (2026-10-09): Go 1.26.3 stdlib, x/crypto, x/mod, grpc |

The last two are installed only with `--build-arg INSTALL_TOFU=1` and
`--build-arg INSTALL_TFLINT=1` respectively. Each install path is complete and
covered by the build's smoke step. Each is off because the gate refuses the
whole image over one tool's dependency. The two arguments are independent, so
turn each on once its own vendor ships a release that scans clean, re-scanning
first; one tool does not wait for the other. The
owner ruled out a `.trivyignore.yaml` waiver for them.

**CVE-2026-111943, accepted for the two Google binaries until 2026-11-25.**
A Go standard library `crypto/x509` advisory (fixed in Go 1.26.10 and 1.27.3)
is accepted in `.trivyignore.yaml` for Google's prebuilt `gcloud-crc32c`
(go1.27.2) and `gke-gcloud-auth-plugin` (go1.27.1 at 591.0.0), which we do not
build; every other vendor Go binary is already fixed at its pin. google-cloud-cli
592.0.0 and 593.0.0, measured on 2026-11-11, still shipped go1.27.2. On
2026-11-18 the newest, 594.0.0, was measured again from Google's component
index: it carries the same `gcloud-crc32c` build (20261016) and
`gke-gcloud-auth-plugin` build (20261030), and no Google build is on go1.27.3
or later for `gcloud-crc32c`. So the acceptance was extended one more week, to
**2026-11-25**, and is re-checked then; the `gcloud` pin stays 591.0.0 because
no newer release fixes it. The owner's rule is the one below: take every fixed
build as it ships, and extend only what upstream still leaves unfixed.

**CVE-2026-97054, accepted for five binaries until 2026-12-04.** A Go
standard library advisory (HIGH; an HTTP/1 server whose `MaxBytesReader`
limit is exceeded; fixed in Go 1.26.11 and 1.27.4) made the release's scan
refuse agent-runtime-base, -nocodex, -browser, -indexer, -lightpanda and
workspace-apply on 2026-11-20. The owner's decision that day: bump Go, accept
the rest. The indexer's Go toolchain moved from 1.27.3 to 1.27.4, which also
fixes gopls and terraform-ls, both compiled from source with it; gh and docker
moved to the first releases built with go1.27.4 (2.105.0 and 29.10.0). No
upstream release of the other five is built with a fixed Go yet (read with
`go version -m` on each newest release after its checksum matched,
2026-11-20): Google's `gcloud-crc32c` (594.0.0: go1.27.2) and
`gke-gcloud-auth-plugin` (594.0.0: go1.27.3), `kubectl` (1.36.6 and 1.37.2:
go1.26.10; the pin moved to 1.37.2 on 2026-11-24 for CVE-2026-39821, still go1.26.10), `terraform` (1.17.2: go1.26.10) and `trivy` (0.76.2: go1.27.3). One
`.trivyignore.yaml` entry accepts the id for exactly those five paths, because
they are client tools that run no HTTP/1 server in our containers. It was
due to expire on 2026-11-27; on 2026-11-25 (the owner's practice from that day:
handle such entries two days before they expire) every newest release was
measured again the same way, checksum first: google-cloud-cli 594.0.1
(`gcloud-crc32c` go1.27.2, `gke-gcloud-auth-plugin` go1.27.3, byte-identical
to the pinned 592.0.0's), `kubectl` 1.37.2 (go1.26.10), `terraform` 1.17.2
(go1.26.10) and `trivy` 0.76.2 (go1.27.3). None is fixed, so the entry now
expires on **2026-12-04** and is re-checked on or before 2026-12-02. The
owner's rule: take every fixed build as it ships (bump the pin, drop its path
from the entry), and extend the rest one week only if upstream is still
unfixed.

**The other acceptances re-measured on 2026-11-25.** CVE-2026-78669 (x/net
http2, `kubectl` 1.37.2's x/net v0.57.0) and CVE-2026-78661 (x/net/html,
`kubectl` 1.37.2 and `gke-gcloud-auth-plugin` 592.0.0 / 594.0.1 at x/net
v0.61.0) have no fixed vendor build, so both move one week, from 2026-11-28 to
**2026-12-05**, and are re-checked on or before 2026-12-03. CVE-2026-56857
(Go `os.Root`, Windows-only, fixed in Go 1.26.9 / 1.27.2) is no longer
accepted: every binary it named is already fixed at its pin (`gcloud-crc32c`
go1.27.2, `gke-gcloud-auth-plugin` go1.27.3, `kubectl` go1.26.10), and trivy
0.76.2 reported it in none of them, so its entry was deleted.

**All four re-measured on 2026-12-06, after they had expired.** CVE-2026-111943
(expired 2026-12-02), CVE-2026-97054 (2026-12-04), CVE-2026-78669 and
CVE-2026-78661 (both 2026-12-05) had lapsed, so the image scan refused the
runtime images. Each vendor's newest release was downloaded, checksum-matched
against its own index, and read from its embedded build info, never executed:
`kubectl` 1.37.3 (dl.k8s.io stable.txt) is go1.26.11 with x/net v0.57.0 and
x/text v0.40.0; `terraform` 1.17.3 (checkpoint-api.hashicorp.com) is go1.26.11
with x/net v0.62.0; `trivy` 0.77.0 (GitHub's latest) is go1.27.4 with x/net
v0.62.0; Google's newest google-cloud-cli is still 594.0.1 (apt index and the
rapid channel's components-2.json, revision 20261121205138), with
`gcloud-crc32c` go1.27.2 and `gke-gcloud-auth-plugin` go1.27.3 with x/net
v0.61.0, and `google-cloud-cli:594.0.1-stable`, the newest tag, carries the
same `gcloud-crc32c` (same SHA256). So `kubectl`, `terraform` and `trivy` are
pinned to those releases, which fix CVE-2026-97054 in them; that entry now
names only the two Google paths and expires on **2026-12-11**.
CVE-2026-111943 (`gcloud-crc32c` only) moves to **2026-12-09**; CVE-2026-78669
(`kubectl` only) and CVE-2026-78661 (`kubectl` and `gke-gcloud-auth-plugin`)
move to **2026-12-12**: each is seven days after its own previous expiry, not
after the day it was measured.

**All four fixed upstream and deleted on 2026-12-10, before they expired.**
CVE-2026-111943 (due 2026-12-09), CVE-2026-97054 (2026-12-11), CVE-2026-78669
and CVE-2026-78661 (2026-12-12) were re-measured under the owner's rule of
2026-11-25. Each vendor's newest release was downloaded, checksum-matched
against its own index and read with `go version -m` (go1.27.5 from go.dev,
checksum matched), never executed; trivy 0.77.0 (DB of 2026-12-10 01:14Z) ran
over the same files. `kubectl` 1.37.4 (dl.k8s.io stable.txt and
stable-1.37.txt) is go1.26.11 with x/net v0.62.0 and x/text v0.43.0 (1.37.3,
the old pin: x/net v0.57.0, x/text v0.40.0). Google's apt index and the rapid
channel's components-2.json (revision 20261204081843) list google-cloud-cli
595.0.0. Its `gcloud-crc32c` is go1.27.4 (591.0.0, the old pin: go1.27.2), and
its `gke-gcloud-auth-plugin` .deb, also 595.0.0, is go1.27.4 with x/net v0.62.0
(592.0.0, the old pin: go1.27.3, x/net v0.61.0). trivy reports none of the
four ids in those builds and no HIGH or CRITICAL in them. Its only kubectl
finding is CVE-2026-128085 (MEDIUM, otel), and 1.37.3 has it too. The unpacked
CLI, with `platform/bundledpythonunix` removed as the Dockerfile removes it,
also has no HIGH or CRITICAL. `google-cloud-cli:595.0.0-stable` (digest
`sha256:74c6a109...`) ships `gcloud-crc32c` on go1.27.4. Its fixable
HIGH/CRITICAL findings outside Debian's packages are one (setuptools, in the
bundled Python that workspace-apply removes), against six in 591.0.0-stable.
So `kubectl` moves to 1.37.4 in both images and in `swarm_install/tools.py`,
and the CLI, the plugin and workspace-apply's base move to 595.0.0. The four
entries are deleted. So is CVE-2026-56851 (x/text, fixed in 0.41.0, accepted
for `kubectl` only until 2026-12-17), because 1.37.4 carries x/text v0.43.0.
No acceptance was extended.

**Go CVE-2026-97044, -97048, -97049, -97050 and -97053, measured on
2026-12-24.** Published after the scan of 2026-12-09, they made the image scan
refuse four of six images: CVE-2026-97044 is fixed in Go 1.26.12 / 1.27.5 and
in golang.org/x/net 0.64.0, -97048, -97049 and -97053 in Go 1.26.12 / 1.27.5,
-97050 in Go 1.27.5. Each vendor's newest release was downloaded,
checksum-matched against its own index and read with `go version -m` (go1.27.5
from go.dev, checksum matched), never executed; trivy 0.77.0 (DB of 2026-12-24
07:22Z, `--scanners vuln --severity HIGH,CRITICAL --ignore-unfixed`) ran over
the same files. Pinned: `gh` 2.108.0 (go1.27.5, x/net v0.64.0: clean),
`docker` 29.10.2 (go1.27.5: clean), google-cloud-cli 596.0.2 (`gcloud-crc32c`
go1.27.5: clean) and workspace-apply's base `google-cloud-cli:596.0.2-stable`
(digest `sha256:b4da8a04...`), and `gke-gcloud-auth-plugin` 596.0.2 (go1.27.5,
which fixes the five in its standard library; its x/net v0.63.0 still carries
CVE-2026-97044). The indexer's Go toolchain moved from 1.27.4 to 1.27.5
(sha256 from go.dev's `?mode=json` list, recomputed over the download): the
1.27.4 tree's ten binaries (`bin/go`, `bin/gofmt` and the eight in
`pkg/tool/linux_amd64`) and the gopls and terraform-ls it linked each carried
all five, and 1.27.5 fixes them, in gopls and terraform-ls too, since both are
compiled from source with it. terraform-ls's x/net moved from 0.62.0 to 0.65.0,
the newest on proxy.golang.org, which fixes x/net CVE-2026-97044. Its go.mod
forces x/crypto 0.58.0 -> 0.61.0 and x/text 0.43.0 -> 0.45.0, and x/text
0.45.0 forces terraform-ls's x/mod 0.42.0 -> 0.43.0 (and x/tools 0.52.0 ->
0.53.0); `go get` refuses the old pins. gopls links no x/net, so its x/mod
0.41.0 and x/text 0.42.0 stay, as do gopls v0.24.0-pre.1 and terraform-ls
0.39.1. Built with the Dockerfile's commands and read with `go version -m`,
the twelve binaries (the ten, gopls and terraform-ls) are go1.27.5 and
scan clean. Not fixed by any release: `kubectl` (1.37.4, the newest
1.37, is go1.26.11 with x/net v0.62.0; 1.38.0, stable.txt, is go1.27.5 with
x/net v0.63.0 and would still be refused on x/net CVE-2026-97044),
`terraform` (1.17.3, still the newest, go1.26.11 with x/net v0.62.0) and
`trivy` (0.77.0, still the newest, go1.27.4 with x/net v0.62.0); their pins
are unchanged. npm 11.19.1's bundled `http-cache-semantics` 4.2.0
(CVE-2026-93750, fixed in 4.3.0) is replaced with exactly 4.3.0 in
agent-runtime-base, as tar, undici, brace-expansion and ip-address are. Under
the owner's rule of 2026-11-25 nothing was accepted or widened in
`.trivyignore.yaml`: what no vendor has fixed is the owner's to decide.

**Accepted by the owner on 2026-12-25, until 2026-12-31, after a re-measure
that day.** The owner accepted, for one week with a forced security review and
a re-measure two days before expiry (2026-12-29) under the standing rule of
2026-11-25, exactly these findings and nothing more: `kubectl` 1.37.4
(`usr/local/bin/kubectl`: CVE-2026-97044, -97048, -97049, -97053), `terraform`
1.17.3 (`usr/local/bin/terraform`: the same four), `trivy` 0.77.0
(`usr/local/bin/trivy`: all five) and `gke-gcloud-auth-plugin` 596.0.2
(`usr/lib/google-cloud-sdk/bin/gke-gcloud-auth-plugin`: CVE-2026-97044, its
golang.org/x/net finding only); `kubectl` stays on the 1.37 line. Re-measured
2026-12-25 before any entry was written, and nothing could be pinned instead:
`dl.k8s.io/release/stable-1.37.txt` is v1.37.4 (GitHub's releases list:
1.37.4 published 2026-12-09, nothing newer on 1.37; stable.txt is v1.38.0);
`checkpoint-api.hashicorp.com/v1/check/terraform` is 1.17.3 and
releases.hashicorp.com's index lists nothing newer; GitHub's latest trivy
release is v0.77.0 (published 2026-12-01); the cloud-sdk `Packages` index's
newest `google-cloud-cli-gke-gcloud-auth-plugin` is 596.0.2-0. Each was
downloaded as the Dockerfiles download it and checksum-matched against the
vendor's own published checksum (`kubectl.sha256`,
`terraform_1.17.3_SHA256SUMS`, `trivy_0.77.0_checksums.txt`, the `Packages`
SHA256), each equal to the Dockerfile's pin, and read with `go version -m`
(go1.27.5 from go.dev, checksum matched), never executed: kubectl go1.26.11 /
x/net v0.62.0, terraform go1.26.11 / x/net v0.62.0, trivy go1.27.4 / x/net
v0.62.0, the plugin go1.27.5 / x/net v0.63.0. trivy 0.77.0 (DB of 2026-12-25
19:14Z, `rootfs --scanners vuln --severity HIGH,CRITICAL --ignore-unfixed`)
over the four laid out at their image paths reports 17 findings, exactly the
list above: CVE-2026-97044 twice in kubectl, terraform and trivy (stdlib and
golang.org/x/net) and once in the plugin (x/net; its go1.27.5 already fixes
the stdlib one). `.trivyignore.yaml` carries one entry per id and binary path
(14), `paths` exactly the binary as the scan reports it, which is the same in
every agent image and in workspace-apply (kubectl at `usr/local/bin`, the
plugin from the same `.deb`), expiring 2026-12-31; the plugin's entry also
carries the purl `pkg:golang/golang.org/x/net@v0.63.0`, because trivy matches
`paths` and `purls` together and the owner accepted only that finding there.
With the file as committed, the same scan reports zero findings and exits 0.
No other finding was reported in these four binaries.

### Speech image (`apps/swarm-speech`)

The speech server's closure is its own lock, `apps/swarm-speech/uv.lock`
(Linux x86_64, Python 3.11; `apps/swarm-speech/Dockerfile` installs it by
hash). vLLM is an exact pin in `apps/swarm-speech/pyproject.toml`, whose
comment says why each move was made; transformers is not pinned there: it
moves only within the range the locked vLLM allows.

| Package | Locked | Why this version |
|---|---|---|
| `vllm` | **0.35.0** | the smallest step that admits a fixed transformers (2026-12-26): 0.33.0 caps transformers below 5.21.0, 0.34.0 below 5.23.0, 0.35.0 below 5.26.0; torch stays 2.14.0 (CUDA 13, NVIDIA driver 580 or later); 0.36.0 (2026-12-25) is inside the 14-day release-age quarantine. Before that 0.33.0 (2026-11-06), which fixed CVE-2026-22778 and CVE-2026-114053 of 0.14.0 |
| `transformers` | **5.25.1** | the newest release vLLM 0.35.0 allows; fixes CVE-2026-145808 (HIGH, fixed in 5.25.0), on which the release's scan refused the image at 5.20.2 (2026-12-26) |

**2026-12-26.** The release's image scan refused swarm-speech on one finding,
CVE-2026-145808 in transformers 5.20.2. Raising vLLM to 0.35.0 and re-locking
with `uv lock --upgrade-package transformers` moved transformers to 5.25.1,
and with them only what vLLM 0.35.0's exact pins and raised floors require:
compressed-tensors, flashinfer-python, humming-kernels, huggingface-hub (2.x;
vLLM now needs 2.0.0 or later), nvidia-cudnn-frontend, pynvvideocodec,
torchaudio, torchvision and xgrammar; the nvidia-cuda-nvcc, -cccl, -crt and
nvvm wheels now follow torch's `cuda-toolkit` 13.0 pins (13.0.x, from 13.5.37
for nvcc, crt and nvvm and 13.3.5.0.6 for cccl, under humming-kernels
0.1.19); interegular and lm-format-enforcer left,
kernels (transformers), tomlkit (kernels) and portalocker (flashinfer) came in.
trivy 0.77.0 (DB of 2026-12-26 01:21Z, `rootfs --scanners vuln --severity
HIGH,CRITICAL --ignore-unfixed --ignorefile .trivyignore.yaml`) over the
locked closure installed as the Dockerfile installs it reports zero findings
(257 Python packages read); over the previous lock the same filter reports
exactly the one finding. `.trivyignore.yaml` gained no entry.

---

## 1. Node: 24, not 20 — a deliberate departure

The original build brief specified **Node LTS 20**. The images pin **Node 24
LTS**, because Node 20 reached end of life in April 2026 and 24 is the current
LTS line. Pinning an EOL runtime would mean shipping an agent runtime that
receives no security updates — in an image that runs other people's code.

**The exact version is 24.22.3, and 24.22.1 is the floor.** Every coding
runner image (agent-runtime-base, and agent-runtime-browser, -lightpanda and
-indexer built FROM it) takes Node from one `NODE_IMAGE` digest in
`images/agent-runtime-base/Dockerfile`. Beside it, `ARG NODE_VERSION` states
the version that digest carries, and the build fails unless `node --version`
prints exactly `v${NODE_VERSION}`, so the stated version and the shipped one
cannot drift. The floor is 24.22.1 because ContextOS's CLI startup guard exits
78 on any older Node; the previous digest (`sha256:2fe369e9...`) was 24.21.0
and failed that guard (archived issue 3929). Re-resolved 2026-11-12: `node:24-bookworm-slim`
and `node:24.22.3-bookworm-slim` returned the same index digest, whose amd64
and arm64 configs carry `NODE_VERSION=24.22.3`.
`tests/unit/scripts/test_runner_node_version.py` holds `NODE_VERSION` at or
above the floor and below 25. plugin-bundler and swarm-voice share the same
digest (their tests hold them equal to the base); swarm-ui keeps its own
`NODE_IMAGE` line, held only to the major, because it is not a runner.

If a runner genuinely requires Node 20, change `NODE_IMAGE` (and `NODE_VERSION`) in
`images/agent-runtime-base/Dockerfile` to a Node 20 digest and record why here.
Do not silently downgrade: the CLIs the `claude-code` and `codex` profiles run
are pinned against the Node in this image and are tested there.

Note that the Node on an operator's workstation is **not** the Node that runs
agents — the reference machine has v20.10.0 and the image has 24. Nothing in the
platform executes the workstation's Node, so `prerequisites.sh` reports it for
information rather than treating drift as a problem.

---

## 2. kubectl: why it is resolved explicitly

Three `kubectl` binaries exist on the reference workstation, and the two that win
`$PATH` lookup are **1.22 (EKS)** and **1.25 (Docker Desktop)** — both far outside
the supported skew for a modern control plane.

A 1.22 client against a 1.3x server does not fail loudly. It **silently drops
fields it does not understand** from manifests it applies. A pod security context
or an extended-run-time annotation that vanishes on apply is a platform promise
that quietly stops being true.

So `scripts/lib/common.sh` resolves kubectl by checking, in order:
`$SWARM_KUBECTL`, `/opt/homebrew/bin/kubectl`,
`/usr/local/opt/kubernetes-cli/bin/kubectl`, and only then `$PATH` — accepting
the first that reports **>= 1.30**. `$PATH` is consulted last, on purpose.

---

## 3. checkov: why `~/.local/bin` wins

Homebrew's checkov 3.3.10 on this machine **raises on import** and shadows the
working 3.3.17 in `~/.local/bin`. `prefer_local_bin()` therefore prefers
`~/.local/bin/<tool>` over `$PATH` for terraform, tflint, checkov and trivy, with
`SWARM_<TOOL>` environment overrides for anyone whose layout differs.

---

## 4. bash 3.2, not 4+

macOS ships **bash 3.2.57** and Apple will not ship a newer one. Every script in
`scripts/` is written for it:

* no associative arrays;
* no `mapfile` / `readarray`;
* no `${var,,}` / `${var^^}`;
* empty arrays always expanded as `${arr[@]+"${arr[@]}"}` — plain `"${arr[@]}"`
  on an empty array is an unbound-variable error under `set -u` in 3.2.

Note also that the interactive shell on this machine is **zsh**, which does not
word-split unquoted variables the way bash does. Scripts declare
`#!/usr/bin/env bash`; anything typed at a zsh prompt needs explicit quoting or
arrays.

---

## 5. Python 3.11

`.python-version` and `requires-python = ">=3.11"` in every package. 3.11 is
chosen for `datetime.UTC`-era typing ergonomics and for matching the runtime base
image exactly — the container and the developer machine run the same minor
version, so a syntax or stdlib difference cannot appear only in production.

Dependencies are resolved by `uv` and locked in `uv.lock`, which is committed.

---

## 6. The Firestore emulator needs a JRE

`gcloud emulators firestore` is a **Java** program. On the reference workstation
`/usr/bin/java` is Apple's stub that only offers to install a JRE, so
`command -v java` succeeds while `java -version` fails. `dev.sh` checks the
latter and says exactly what to install:

```bash
brew install --cask temurin
# or, if Docker works on your machine:
docker compose up firestore
```

`gcloud components install cloud-firestore-emulator` is also required; the local
SDK has `cloud-firestore-emulator 1.19.7`.

---

## 7. Upgrading

**Terraform / providers.** Bump the constraint in `versions.tf`, run
`terraform init -upgrade`, commit the changed `.terraform.lock.hcl`, and run
`make tf-plan` for **every** environment. A provider minor bump can rewrite an
attribute default; in a shared project that is a plan to read carefully.

**kubectl.** Must stay within one minor of the GKE control plane. Autopilot
follows its release channel (`RAPID` in dev, `STABLE` in prod), so check the
cluster version before bumping the client.

**Minimum control plane: 1.36.** The images' and the installer's kubectl is
1.37.2 (2026-11-24, for CVE-2026-39821), so a deployment needs a GKE control
plane of 1.36 or newer; on 1.35 or older the client would be two or more
minors ahead, outside kubectl's supported skew. Nothing checks this yet: read
`gcloud container clusters describe ... --format='value(currentMasterVersion)'`
before rolling an image out to a deployment on a slower channel.

**Container bases.** Change the digest, not the tag, and rebuild:

```bash
docker buildx imagetools inspect python:3.11-slim-bookworm   # get the new digest
# edit images/agent-runtime-base/Dockerfile, then:
make build push
```

**Agent CLIs.** `CLAUDE_CODE_VERSION` and `CODEX_VERSION` are build args pinned
in the Dockerfile. Bump deliberately and run `make smoke` plus one real agent per
affected profile — a CLI's output format changes more often than its flags.

**Scanners.** checkov and trivy update their rule sets constantly; a green build
today can fail tomorrow on a newly published CVE. That is the point, and it is
why `security.yml` also runs on a weekly schedule rather than only on PRs.

### Re-pinning a model class

A new model for a class is an edit to `runner_models` in
`terraform/infra/locals.tf` and a release, never a contract request: the
frozen `ModelClass.admits` already takes any later ID of the class's family
(generation 5 or later). The order is merge, then canary, revert on failure
(owner, 2026-11-23); the map is never applied to dev from a branch:

1. **Add the new ID's price to the live price setting on the dev
   deployment, first.** The seed in `apps/swarm-api/swarm_api/modelprices.py`
   is read only while the `model_prices` setting has never been written; once
   it has, a new ID is priced only when the setting holds it. Write it with
   `PUT /v1/admin/settings` (admin only), body
   `{"model_prices": {"<id>": {"input": …, "output": …, "cache_read": …,
   "cache_write": …, "as_of": "YYYY-MM-DD", "source": "…"}}}` (only the rows
   named change), or in the console at **Admin › Limits**
   (`#admin/limits`), the **Model prices** card, which lists a pinned model
   with no price as an unpriced row once the release serves the pin.
   Without it, every attempt on the class reads "cost not reported".
2. **Merge the map change** (with the seed entry and any restated literal
   `test_model_pins.py` names) and let the ordinary dev release apply it.
3. **At once, run one task on the class on dev** (`model_class` in the
   submission) and read its attempt's `model` (the new ID) and its cost (a
   figure, not "cost not reported"). The model-class canary does the same for
   every class: the `claude-code` acceptance group,
   `scripts/acceptance/groups/claude-code.sh`
   (`tests/unit/scripts/test_model_class_canary.py` pins it offline), run
   inside the VPC with
   `ENVIRONMENT=dev ./scripts/verify-remote.sh acceptance/claude-code` (or
   `scripts/acceptance/run.sh --only claude-code` from anywhere that reaches
   the API).
4. **If the runtime's command-line tool answers that the model is not
   recognised** (`[claude-code:unrecognized_model]` in the attempt's
   `runner_error`), the pinned Claude Code does not know the ID yet: revert
   the map commit and release, keeping the old ID's price so tasks recorded on
   it stay priced. Then raise `CLAUDE_CODE_VERSION` in
   `images/agent-runtime-base/Dockerfile` as its own change. That rebuilds the
   worker images (`agent-runtime-browser` and `agent-runtime-indexer` are
   built `FROM` the base) and the swarm-voice image, which reads the same
   version from that file. Release it, and only then merge the map change
   again.

---

## 8. Re-verifying every pin

```bash
make prerequisites          # checks everything below and reports drift
```

or individually:

```bash
~/.local/bin/terraform version
tofu version
~/.local/bin/tflint --version
~/.local/bin/checkov --version
trivy --version
/opt/homebrew/bin/kubectl version --client
python3 --version && uv --version
gcloud version
shellcheck --version && jq --version && bash --version
terraform providers -chdir=terraform/infra
```

`prerequisites.sh` treats version drift as a **warning**, not a failure — except
for kubectl, where an old client is worse than a missing one because it fails
silently.

## node-tar bundled in npm (accepted 2026-12-06, extended to 2027-01-03)

npm bundles its own `tar` (`node_modules/npm/node_modules/tar`, 7.5.22 in npm
11.19.1 on Node 24.22.3), which the image scan refuses in every runtime image
built from `agent-runtime-base`. Measured 2026-12-06: 21 advisories for npm
package tar (CVE-2026-140229 to CVE-2026-140252 except 140232, 140233 and
140243); 20 are HIGH and 140237 is MEDIUM. 18 are fixed only in tar 8.0.0,
CVE-2026-140240 in 8.0.2 and CVE-2026-140242 in 7.5.24, the last 7.x release.
For the 20 fixed in tar 8 no fix can be pinned: tar 8 is a rewrite, npm 11.19.1
fails `npm pack` and `npm install` of a local tarball with it, and npm 11.19.1
and the newest npm, 12.2.3, still depend on tar ^7.5.22 (corrected 2026-12-18:
not every npm release was measured). CVE-2026-140242 can be pinned (corrected
2026-12-24): tar 7.5.24 fits npm's ^7.5.22 with the same dependencies, and the
image replaces npm's bundled tar with it (`TAR_VERSION`, checksummed); its
entry was deleted on 2026-12-24. The owner accepted the 20 HIGH ids on 2026-12-06 for one
week (`.trivyignore.yaml`, scoped to npm's own `package.json` path, expiring
2026-12-13, a re-measure planned for 2026-12-11) with a forced security
review; they are removed when an npm release bundles tar 8.0.2 or newer.

Measured 2026-12-08: two further HIGH advisories for the same bundled copy,
CVE-2026-140118 and CVE-2026-140119 (both tar < 8.0.0, fixed only in 8.0.0,
published 2026-12-07), refused the runtime images. The newest npm, 12.2.3, and
the newest npm 11, 11.21.3, both depend on tar ^7.5.22 and bundle tar 7.5.22;
tar 7.5.24 fixes neither. Their entries in `.trivyignore.yaml` carry the same
path scope and the same 2026-12-13 expiry, and the owner accepted
both advisories on 2026-12-09, until 2026-12-13 with the others and never
later. A re-measure was planned for 2026-12-11; none of that day is recorded.
They were re-measured on 2026-12-18, on 2026-12-24 and on 2026-12-25, below.

Re-measured 2026-12-18, at expiry, under the owner's standing rule of
2026-11-25. `npm view npm version` is still 12.2.3 (published 2026-11-18;
`next-11` is 11.21.3). `npm view npm@'>=11.19.1' dependencies.tar` gives
^7.5.22 or ^7.5.19 for all 14 releases from 11.19.1 to 12.2.3. `npm pack` of
npm 12.2.3, 11.21.3 and 11.19.1 (the image's) each bundles tar 7.5.22. The
newest tar is 8.1.10 and the newest 7.x is still 7.5.24. No npm release
measured bundles tar 8, so nothing can be pinned: all 22 entries (the 20 of
2026-12-06, and CVE-2026-140118 and CVE-2026-140119, which the owner accepted
on 2026-12-09) are extended one week from their 2026-12-13 expiry, to
2026-12-20.

Re-measured 2026-12-24, at expiry, under the owner's standing rule of
2026-11-25. `npm view npm version` is still 12.2.3 (`npm view npm time`:
published 2026-11-18, nothing newer; `next-11` is 11.21.3).
`npm view npm@'>=11.19.1' dependencies.tar` gives ^7.5.22 or ^7.5.19 for all
14 releases from 11.19.1 to 12.2.3. `npm pack` of npm 12.2.3, 11.21.3 and
11.19.1 (the image's) each bundles tar 7.5.22. The newest Node 24 is 24.24.0
(`nodejs.org/dist/index.json`: npm 11.21.3), and the newest
`node:24-bookworm-slim` (linux/amd64, `NODE_VERSION=24.24.0`) carries npm
11.21.3 with tar 7.5.22. The newest tar is 8.2.0 and the newest 7.x is still
7.5.24. No npm release measured, nor the npm in the newest Node 24 image,
bundles tar 8, so for the 21 advisories fixed only in tar 8 nothing can be
pinned and the Node pin does not move: their entries (CVE-2026-140118 and
CVE-2026-140119, accepted by the owner on 2026-12-09, among them) are extended
one week from their 2026-12-20 expiry, to 2026-12-27. CVE-2026-140242 is
instead pinned (tar 7.5.24, above) and its entry deleted. The claim about
npm 11.21.3 in the newest `node:24-bookworm-slim` rests on nodejs.org's index
and Docker Hub's push date; the image itself was not pulled.

Re-measured 2026-12-25, two days before the 2026-12-27 expiry, under the
owner's standing rule of 2026-11-25. `npm view npm version` is still 12.2.3
(`npm view npm time`: published 2026-11-18, nothing newer; `modified`
2026-11-18). `npm view npm@'>=11.19.1' dependencies.tar` gives ^7.5.22 or
^7.5.19 for all 14 releases from 11.19.1 to 12.2.3. `npm pack` of npm 12.2.3,
11.21.3 and 11.19.1 (the image's) each bundles tar 7.5.22. The newest Node 24
is still 24.24.0 (`nodejs.org/dist/index.json`: npm 11.21.3), and this time the
newest `node:24-bookworm-slim` itself was read, by `trivy image --image-src
remote --platform linux/amd64 --list-all-pkgs` (digest `sha256:57701ab7...`,
`NODE_VERSION=24.24.0`): npm 11.21.3 with tar 7.5.22 at this path. The newest
tar is 8.2.1 and the newest 7.x is still 7.5.24. trivy 0.77.0 (DB of
2026-12-25 19:14Z, `--scanners vuln --severity HIGH,CRITICAL
--ignore-unfixed`) over tar 7.5.24 at this path (the registry tarball, sha512
matching `TAR_SHA512`) reports exactly the 21 accepted ids and nothing else.
No npm release, nor the npm in the newest Node 24 image, bundles tar 8, so
nothing can be pinned: all 21 entries are extended one week from their
2026-12-27 expiry, to 2027-01-03, and no path or statement scope changes.

## Packages transitive under the agent CLIs (deleted 2026-12-18)

The four acceptances CVE-2026-14257 and CVE-2026-69152 (brace-expansion),
CVE-2026-73566 (tar) and CVE-2026-69192 (ip-address), expiring 2026-12-17, were
deleted on 2026-12-18. Measured that day with `npm install --ignore-scripts
--os=linux --cpu=x64` into a scratch package: the pinned
`@anthropic-ai/claude-code` 2.1.330 and `@openai/codex` 0.154.0, and the
newest 2.1.353 and 0.179.0, install four packages each (the two CLIs and their
linux-x64 binary packages) and no brace-expansion, tar or ip-address at all.
`CLAUDE_CODE_VERSION` and `CODEX_VERSION` do not move.
