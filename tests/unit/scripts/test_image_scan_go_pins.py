# source-text: contract - swarm_install/tools.py's KUBECTL_VERSION must equal the base image's pinned kubectl
"""Every image passes the release's image scan on the pins that can pass it.

WHY THIS EXISTS. On 2026-10-31 the acceptances for CVE-2026-78667,
CVE-2026-78669 and CVE-2026-97031 in .trivyignore.yaml expired, and pull
request 2877's build (job 124436228578) refused agent-runtime-browser on them,
in the vendor-built Go binaries docker, gh, kubectl, terraform, trivy and
Google's gcloud-crc32c and gke-gcloud-auth-plugin. The same pull request had
locked pyasn1 0.6.5 in the root uv.lock only, which left apps/swarm-live's lock
behind it. Lane IMAGE-SCAN-NOV (part of archived issue 2688) pinned every binary whose vendor
had shipped a fixed build, and accepted, for one week, only what no vendor had.

WHAT IS ASSERTED. No pin is at a release measured to carry a finding a newer
release fixes: each set below is a release read on 2026-10-31 (`go version -m`
on the vendor's own download, checked against its published checksum, and
`trivy rootfs --scanners vuln --severity HIGH,CRITICAL --ignore-unfixed` over
it). The Dockerfiles record which version fixes what beside each pin.

WHAT IS ACCEPTED, AND UNTIL WHEN (.trivyignore.yaml). What no vendor has
fixed is the owner's to accept, never a lane's. On 2026-12-25 the owner
accepted, until 2026-12-31, Go CVE-2026-97044, -97048, -97049 and -97053 in
kubectl 1.37.4 and terraform 1.17.3, those and -97050 in trivy 0.77.0, and
CVE-2026-97044 in gke-gcloud-auth-plugin 596.0.2 for its golang.org/x/net
finding only; each entry is scoped to exactly that binary's path. npm's bundled
tar (replaced with 7.5.24) carries 21 advisories fixed only in tar 8, accepted
by the owner on 2026-12-06 and 2026-12-09 and extended a week at a time under
the standing rule of 2026-11-25, last on 2026-12-25 to 2027-01-03.

NOT asserted: that a pin is free of advisories. That is a fact about a
vulnerability database on a date; the release's trivy step decides it.
"""

from __future__ import annotations

import datetime as dt
import re
import tomllib
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[3]
BASE = REPO / "images" / "agent-runtime-base" / "Dockerfile"
WORKSPACE_APPLY = REPO / "images" / "workspace-apply" / "Dockerfile"
INDEXER = REPO / "images" / "agent-runtime-indexer" / "Dockerfile"

#: Releases measured on 2026-10-31 to carry a HIGH a newer vendor release fixes.
REFUSED = {
    # go1.27.1, x/net v0.58.0 (CVE-2026-78667, -78669); 2.103.3 is go1.27.3, x/net v0.60.0,
    # but CVE-2026-97054 (net/http MaxBytesReader); 2.105.0 is go1.27.4 (measured 2026-11-20),
    # x/net v0.62.0, CVE-2026-97044, -97048, -97049, -97050, -97053; 2.108.0 is go1.27.5,
    # x/net v0.64.0 (measured 2026-12-24).
    "GH_VERSION": {"2.102.0", "2.103.3", "2.105.0"},
    # go1.26.8 (CVE-2026-78667, -78669 in the stdlib); 29.9.2 is go1.26.10, but
    # CVE-2026-97054; 29.10.0 is go1.27.4 (measured 2026-11-20), CVE-2026-97044, -97048,
    # -97049, -97050, -97053; 29.10.2 is go1.27.5 (measured 2026-12-24).
    "DOCKER_CLI_VERSION": {"29.8.2", "29.9.2", "29.10.0"},
    # 1.16.4: go1.26.8, x/net v0.58.0; 1.16.7: go-jose 4.1.4 (CVE-2026-116587);
    # 1.17.1 and 1.17.2: go1.26.10, CVE-2026-97054 (HIGH when accepted 2026-11-20);
    # 1.17.3 is go1.26.11, x/net v0.62.0 (measured 2026-12-06).
    "TERRAFORM_VERSION": {"1.16.4", "1.16.7", "1.17.1", "1.17.2"},
    # 0.75.0: go1.27.1, x/net v0.59.0 (0.74.0 failed earlier, archived issue 442); 0.76.1 is go1.27.3, x/net v0.60.0
    # but go-jose 4.1.5 (CVE-2026-116587, refused once its acceptance expired 2026-11-11);
    # 0.76.2 is go1.27.3 (CVE-2026-97054); 0.77.0 is go1.27.4, x/net v0.62.0 (measured 2026-12-06).
    "TRIVY_VERSION": {"0.74.0", "0.75.0", "0.76.1", "0.76.2"},
    # gcloud-crc32c on go1.26.6 in 587.0.0; on go1.27.2 in 591.0.0 (CVE-2026-111943,
    # -97054); 595.0.0 is go1.27.4 (measured 2026-12-10), CVE-2026-97044, -97048, -97049,
    # -97050, -97053; 596.0.2 is go1.27.5 (measured 2026-12-24).
    "GCLOUD_VERSION": {"587.0.0", "591.0.0", "595.0.0"},
    # gke-gcloud-auth-plugin 591.0.0: go1.27.1, x/net v0.59.0 (CVE-2026-78667,
    # -78669, -97031); 592.0.0 is go1.27.3, x/net v0.61.0 (measured 2026-11-06),
    # CVE-2026-78661 and -97054; 595.0.0 is go1.27.4, x/net v0.62.0 (measured 2026-12-10),
    # Go CVE-2026-97044, -97048, -97049, -97050, -97053; 596.0.2 is go1.27.5 with x/net
    # v0.63.0 (measured 2026-12-24), which still carries x/net CVE-2026-97044 (fixed in 0.64.0).
    "GKE_PLUGIN_VERSION": {"591.0.0", "592.0.0", "595.0.0"},
    # kubectl 1.36.6 (and 1.35.10, 1.34.13): x/net v0.56.0, CVE-2026-39821 (x/net/idna,
    # fixed in 0.57.0), refused from 2026-11-24 01:45Z; 1.37.2 is go1.26.10 with
    # x/net v0.57.0 (measured 2026-11-24), CVE-2026-97054; 1.37.3 is go1.26.11 (2026-12-06)
    # with x/net v0.57.0 (CVE-2026-78669, -78661) and x/text v0.40.0 (CVE-2026-56851);
    # 1.37.4 links x/net v0.62.0 and x/text v0.43.0 (measured 2026-12-10).
    "KUBECTL_VERSION": {"1.34.13", "1.35.10", "1.36.6", "1.37.2", "1.37.3"},
}

#: The Go that links the indexer's gopls and terraform-ls, and ships as its
#: toolchain: CVE-2026-78667, -78669 and -97031 are fixed in 1.27.2,
#: CVE-2026-111943 in 1.27.3, CVE-2026-97054 in 1.27.4, and CVE-2026-97044,
#: -97048, -97049, -97050 and -97053 in 1.27.5 (1.27.4's ten toolchain binaries
#: carried all five, measured 2026-12-24).
MIN_GO = (1, 27, 5)

#: The x/net the indexer's terraform-ls is raised to: v0.62.0 carries
#: CVE-2026-97044, fixed in 0.64.0 (measured 2026-12-24).
MIN_INDEXER_X_NET = (0, 64, 0)

#: pyasn1 0.6.4 carries the findings 0.6.5 fixes on the swarm-api image.
MIN_PYASN1 = (0, 6, 5)


def _args(path: Path) -> dict[str, str]:
    return dict(re.findall(r"^ARG ([A-Z0-9_]+)=(\S+)$", path.read_text(), re.M))


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", text)[:3])


def test_no_agent_runtime_pin_is_at_a_release_the_scan_refuses() -> None:
    args = _args(BASE)
    checked = 0
    for var, refused in sorted(REFUSED.items()):
        assert var in args, f"{var} is not pinned in {BASE.relative_to(REPO)}"
        assert args[var] not in refused, (
            f"{var}={args[var]} carries a HIGH a newer vendor release fixes (measured 2026-10-31)"
        )
        checked += 1
    assert checked == len(REFUSED)


def test_workspace_apply_takes_agent_runtime_bases_gcloud_and_its_image() -> None:
    base, apply = _args(BASE), _args(WORKSPACE_APPLY)
    for var in ("GCLOUD_VERSION", "GKE_PLUGIN_VERSION", "GKE_PLUGIN_POOL_ID", "GKE_PLUGIN_SHA256",
                "KUBECTL_VERSION", "KUBECTL_SHA256"):
        assert apply[var] == base[var], f"workspace-apply's {var} is not agent-runtime-base's"
    image = apply["GCLOUD_IMAGE"]
    assert f"google-cloud-cli:{base['GCLOUD_VERSION']}-stable@sha256:" in image, image


def test_the_installers_kubectl_is_the_images_kubectl() -> None:
    """swarm-install fetches the kubectl an operator's engine runs; it must not
    lag the release the images were moved to for the scan."""
    text = (REPO / "apps" / "swarm-install" / "swarm_install" / "tools.py").read_text()
    pinned = re.search(r'^KUBECTL_VERSION = "([0-9.]+)"$', text, re.M)
    assert pinned is not None
    assert pinned.group(1) == _args(BASE)["KUBECTL_VERSION"]
    assert pinned.group(1) not in REFUSED["KUBECTL_VERSION"]


def test_the_indexers_go_carries_the_fixed_standard_library() -> None:
    go = _args(INDEXER)["GO_VERSION"]
    assert _version(go) >= MIN_GO, f"GO_VERSION={go} is below {'.'.join(map(str, MIN_GO))}"


def test_the_indexers_terraform_ls_links_the_fixed_x_net() -> None:
    net = _args(INDEXER)["X_NET_VERSION"]
    assert _version(net) >= MIN_INDEXER_X_NET, (
        f"X_NET_VERSION={net} is below {'.'.join(map(str, MIN_INDEXER_X_NET))}"
    )


def test_every_lock_that_carries_pyasn1_locks_the_fixed_release() -> None:
    locks = sorted(p for p in REPO.glob("**/uv.lock") if "node_modules" not in p.parts and ".venv" not in p.parts)
    carrying = {}
    for lock in locks:
        for pkg in tomllib.loads(lock.read_text())["package"]:
            if pkg["name"] == "pyasn1":
                carrying[str(lock.relative_to(REPO))] = pkg["version"]
    assert "uv.lock" in carrying and "apps/swarm-live/uv.lock" in carrying, carrying
    stale = {path: v for path, v in carrying.items() if _version(v) < MIN_PYASN1}
    assert stale == {}, f"pyasn1 below 0.6.5 in {stale}"



ACCEPTANCES = REPO / ".trivyignore.yaml"

#: The owner's acceptance of 2026-12-25 (Go advisories published after the
#: scan of 2026-12-09, unfixed in every vendor release measured on 2026-12-24
#: and 2026-12-25): Dockerfile ARG -> (the pinned release, the binary's path
#: as the scan reports it, the ids accepted for it, the purls the entry is
#: narrowed to). trivy reports CVE-2026-97044 for the standard library AND for
#: golang.org/x/net; in the plugin only the x/net finding exists and only it
#: was accepted, so that entry also matches by purl.
GO_ACCEPTED_UNTIL = dt.date(2026, 12, 31)
GO_ACCEPTED = {
    "KUBECTL_VERSION": ("1.37.4", "usr/local/bin/kubectl",
                        {"CVE-2026-97044", "CVE-2026-97048", "CVE-2026-97049", "CVE-2026-97053"}, ()),
    "TERRAFORM_VERSION": ("1.17.3", "usr/local/bin/terraform",
                          {"CVE-2026-97044", "CVE-2026-97048", "CVE-2026-97049", "CVE-2026-97053"}, ()),
    "TRIVY_VERSION": ("0.77.0", "usr/local/bin/trivy",
                      {"CVE-2026-97044", "CVE-2026-97048", "CVE-2026-97049", "CVE-2026-97050", "CVE-2026-97053"}, ()),
    "GKE_PLUGIN_VERSION": ("596.0.2", "usr/lib/google-cloud-sdk/bin/gke-gcloud-auth-plugin",
                           {"CVE-2026-97044"}, ("pkg:golang/golang.org/x/net@v0.63.0",)),
}
GO_IDS = {"CVE-2026-97044", "CVE-2026-97048", "CVE-2026-97049", "CVE-2026-97050", "CVE-2026-97053"}

#: npm's bundled tar: the 21 advisories fixed only in tar 8 (CVE-2026-140242,
#: fixed in 7.5.24, is pinned instead), extended on 2026-12-25 from their
#: 2026-12-27 expiry by exactly one week.
TAR_PATH = "usr/local/lib/node_modules/npm/node_modules/tar/package.json"
TAR_ACCEPTED_UNTIL = dt.date(2027, 1, 3)
TAR_IDS = {"CVE-2026-140118", "CVE-2026-140119"} | {
    f"CVE-2026-{n}" for n in range(140229, 140253) if n not in (140232, 140233, 140237, 140242, 140243)}


def _entries() -> list[dict]:
    return yaml.safe_load(ACCEPTANCES.read_text())["vulnerabilities"]


def test_the_go_acceptances_are_exactly_the_owners_of_2026_12_25() -> None:
    go = [e for e in _entries() if e["id"] in GO_IDS]
    got = {(e["id"], tuple(e["paths"]), tuple(e.get("purls") or ())) for e in go}
    want = {(cve, (path,), purls) for _, path, ids, purls in GO_ACCEPTED.values() for cve in ids}
    # One entry per id and binary, no other binary, no wider path.
    assert len(go) == len(want) == 14 and got == want, sorted(got ^ want)
    for e in go:
        assert e["expired_at"] == GO_ACCEPTED_UNTIL, (e["id"], e["paths"], e["expired_at"])
        assert "accepted by the owner on 2026-12-25 until 2026-12-31" in e["statement"], e["id"]


def test_each_go_acceptance_names_the_release_still_pinned() -> None:
    """An acceptance is for the release the owner was shown: once a pin moves,
    its entries are re-measured and deleted, never carried to the new build."""
    base, apply = _args(BASE), _args(WORKSPACE_APPLY)
    by_path = {}
    for e in _entries():
        if e["id"] in GO_IDS:
            by_path.setdefault(e["paths"][0], []).append(e["statement"])
    for var, (version, path, _ids, _purls) in GO_ACCEPTED.items():
        assert base[var] == version, f"{var} moved to {base[var]}: re-measure and delete its acceptances"
        if var in apply:
            assert apply[var] == version, f"workspace-apply's {var} is {apply[var]}"
        assert by_path[path] and all(f" {version} (" in s for s in by_path[path]), path
    # kubectl stays on the 1.37 line (the owner, 2026-12-25).
    assert base["KUBECTL_VERSION"].startswith("1.37.")


def test_npm_bundled_tar_acceptances_end_on_2027_01_03() -> None:
    tar = [e for e in _entries() if e.get("paths") == [TAR_PATH]]
    assert {e["id"] for e in tar} == TAR_IDS and len(tar) == len(TAR_IDS) == 21
    assert all(e["expired_at"] == TAR_ACCEPTED_UNTIL for e in tar), {e["id"]: e["expired_at"] for e in tar}
    assert all("re-measured 2026-12-25" in e["statement"] for e in tar)
    # CVE-2026-140242 is fixed by the pinned tar, not accepted.
    assert _args(BASE)["TAR_VERSION"] == "7.5.24"
    assert all(e["id"] != "CVE-2026-140242" for e in _entries())
