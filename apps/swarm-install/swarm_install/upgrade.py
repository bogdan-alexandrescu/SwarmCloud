"""`swarm upgrade --to V`: plan, IAM gate, ordered apply, platform checks,
roll back (docs/design/day-one-plan.md §9.3, lane DAYONE-UPGRADE-1, part of
archived issue 2688).

1. **Refuse a downgrade** (exit 5) unless `--allow-downgrade`.
2. **Fetch and verify release V**: its `images.json` read through the
   release's `SHA256SUMS`, which cosign verifies with the key pinned in this
   wheel (as stage 4 does, `steps/images.py`).
3. **Plan everything and show it**: both roots' Terraform plans, the image
   digests that change, the Firestore migrations still to run, the cluster
   policy diff, and the GitHub App permissions release V adds.
4. **IAM gate** (lesson 26): an IAM resource created, changed or deleted in
   either plan is shown row by row and waits for the project id TYPED;
   anything else refuses (exit 5) and nothing is applied. The prompt says what
   it blocks. A destroy-first IAM swap or a condition the linter refuses is
   refused outright (lesson 10). With `confirm_plan` (an upgrade to the
   channel's release, chosen without `--to`) the plan waits for the typed
   project id even with no IAM change.
5. **GitHub App permissions** (lesson 44): a permission release V adds is
   first added to the App's definition by its owner, then accepted on the
   installation; it is not in force before both. The engine opens the App's
   permissions page and polls `GET /app` until the definition holds V's
   permissions, then opens the installation's page and polls the installation
   until it does too. Both come before the drain, so dispatch is never paused
   while a person works on GitHub, and before the new code runs.
6. **Drain**: dispatch paused (the platform's own switch,
   `POST /v1/admin/dispatch/pause`), running work left to checkpoint and park
   (invariant 4), bounded at 30 min with a countdown.
7. **Apply in this order** (`ORDER`; lesson 33): copy images, `additive`
   migrations, bootstrap, the policies that admit more, infra, the policies
   that tighten, `needs-new-code` migrations, the namespaces and verify keys
   of EVERY tenant (lesson 31). Infra's plan replacing a log-based metric (a
   new label forces it, and GCP will not delete a metric an alert uses) is
   split: the label is added to the live metric first, then infra applies in
   place (lesson 14).
8. **Verify**: the platform checks (stage 14's quick checks), then
   `removes-data` migrations, then dispatch resumed.
   **The plugin bundles** (managed-plugins.md sections 1.4.4 and 15.2): one
   step, `rebuild-bundles`, sits between the image copy and infra, because
   infra writes the new base's digests into `WORKER_IMAGE_REFS` and a queued
   step must find its pins on that base. The plan shows "bundles to rebuild:
   N", N the bundle records (`plugin_bundles`) retention keeps. With N above
   0 the step first applies the job `swarm-plugin-bundle` alone (a targeted
   infra apply, so the job runs the new release's bundler image and nothing
   else moves), then asks swarm-api's rebuild route, which starts one build of
   a kept key on the new base per call, waits for that build, bounded, and
   asks again until the route has nothing left to start; a build that
   fails refuses the upgrade (`bundle_build_failed`, naming the bundle) before
   anything past the step is applied. With N at 0 the step does nothing.
   Kept bundles with the switch off (no job exists to build them) are refused
   at the plan, before anything is applied.
   With the built-ins switch on (`tfvars.builtins_managed`), a release whose
   images carry no bundle manifests (it ships no `swarm-plugin-bundler`, the
   image lane 14 ships with them) is refused too (section 1.4.7).
9. **Roll back** a failed image roll (infra or the checks): the previous
   release's digests and generated inputs are applied again and the install
   state records the previous release. Data-removing migrations never ran.

**Resume.** Progress is in the install state (`outputs["upgrade"]`): the
target, the release it started from, the steps done and the one that
failed. `swarm upgrade --to V` again resumes at the failed step; a roll back
drops the drain, infra and every step after it from `done`, so they run again.

**The policy diff.** Each release's rendered policies are compared by
`(kind, name)`: a policy only the previous release has is deleted, and one
whose content changed is applied, in the admit slot (before the new code); a
policy only V has is applied in the tighten slot, after the new code is in.

Everything outside this module goes through `UpgradeWorld`, so the tests run
with no credentials; `verbs/upgrade.py` builds the real one from the
install's own steps.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import yaml
from swarm_common.profiles import RUNNER_PROFILES

from . import migrations as mig
from . import planguard, tfvars
from .exitcodes import ExitCode
from .terraform import _IAM_TYPE, review_plan
from .events import Events
from .waits import Clock, WaitGaveUp, WaitSpec, wait_until

#: §9.3 step 6, then 7: the order the upgrade applies in, after the App's
#: permissions (step 5 above), which come first so no person works on GitHub
#: while dispatch is paused.
APP_PERMISSIONS = "app-permissions"
DRAIN = "drain"
COPY_IMAGES = "copy-images"
REBUILD_BUNDLES = "rebuild-bundles"
MIGRATIONS_ADDITIVE = "migrations-additive"
BOOTSTRAP = "bootstrap"
POLICIES_ADMIT = "policies-admit"
INFRA = "infra"
POLICIES_TIGHTEN = "policies-tighten"
MIGRATIONS_NEW_CODE = "migrations-new-code"
NAMESPACES = "namespaces"
VERIFY = "verify"
MIGRATIONS_CLEANUP = "migrations-cleanup"
RESUME = "resume-dispatch"
ORDER = (APP_PERMISSIONS, DRAIN, COPY_IMAGES, REBUILD_BUNDLES, MIGRATIONS_ADDITIVE, BOOTSTRAP, POLICIES_ADMIT, INFRA,
         POLICIES_TIGHTEN, MIGRATIONS_NEW_CODE, NAMESPACES, VERIFY, MIGRATIONS_CLEANUP, RESUME)

#: A failure of these is a failed image roll, and is rolled back (§9.3 step 8).
ROLLED_BACK = (INFRA, VERIFY)

#: What the upgrade records in `InstallState.outputs`.
UPGRADE_KEY = "upgrade"

DRAIN_WAIT = WaitSpec(
    reason="running work to checkpoint and park before the new release rolls out",
    expected="a few minutes",
    expected_s=5 * 60,
    bound_s=30 * 60,
    look_at="the console's Tasks page: a task still RUNNING past 30 min is not checkpointing",
    interval_s=15,
)

#: The owner adds V's permissions to the App's definition: a person's click,
#: GitHub has no API for it.
APP_DEFINITION_WAIT = WaitSpec(
    reason="the GitHub App's owner adding the permissions this release needs to the App",
    expected="a few minutes",
    expected_s=5 * 60,
    bound_s=30 * 60,
    look_at="the App's Permissions & events page on GitHub: save the permissions listed above",
    interval_s=10,
)
#: The organisation (or account) owner accepts them on the installation.
APP_INSTALLATION_WAIT = WaitSpec(
    reason="the installation's owner accepting the GitHub App's new permissions",
    expected="a few minutes",
    expected_s=5 * 60,
    bound_s=30 * 60,
    look_at="the App installation's page on GitHub: review the request and accept the new permissions",
    interval_s=10,
)
#: GitHub's permission levels, weakest first: a stronger one holds a weaker.
_LEVELS = {"read": 1, "write": 2, "admin": 3}

#: swarm-api's bundle records (managed-plugins.md section 1.4.3), and the
#: states retention keeps (section 1.4.4): a failed or retired record serves
#: no step, so it needs no build on a new base.
BUNDLES_COLLECTION = "plugin_bundles"
RETAINED_BUNDLE_STATES = frozenset({"building", "ready"})
#: The image a release carrying `.swarm-bundle.json` ships beside its runner
#: images (images/plugin-bundler, lane 14 of table 17.1 built both together).
BUNDLER_IMAGE = "swarm-plugin-bundler"
#: The bundle job (terraform/infra/plugin-bundles.tf), applied alone before
#: the rebuilds so they run the new release's bundler image (section 1.4.4).
BUNDLE_JOB_ADDRESS = "google_cloud_run_v2_job.plugin_bundle"
#: The runner images a bundle is built on: the claude-code profiles' images,
#: the set swarm-api's rebuild route checks (`pluginbundle.RUNNER_IMAGES`).
BUNDLE_RUNNER_IMAGES: tuple[str, ...] = tuple(sorted({
    p.image for name, p in RUNNER_PROFILES.items() if name == "claude-code" or name.startswith("claude-code-")}))
#: The refusal of a build that did not end ready (section 1.4.4).
BUNDLE_BUILD_FAILED = "bundle_build_failed"
#: One bundle build, waited for after the one before it. The job's own
#: timeout is 3600 seconds and swarm-api fails a record still building an
#: hour after it started, so the bound waits that hour out with a margin.
BUNDLE_WAIT = WaitSpec(
    reason="a plugin bundle being built again on the new release's images",
    expected="about ten minutes",
    expected_s=10 * 60,
    bound_s=70 * 60,
    look_at="the console's Admin > Plugins page (the bundle's build) and the swarm-plugin-bundle job's executions",
    interval_s=15,
)

_LOG_METRIC = "google_logging_metric"
_CUSTOM_ROLE = re.compile(r"^google_.*_iam_custom_role$")


class UpgradeRefused(RuntimeError):
    """Exit 5: a downgrade, an unapproved IAM change, a plan that cannot be applied safely."""


class UpgradeFailed(RuntimeError):
    """Exit 1: a step failed; the state names it and the next run resumes there."""


# -- versions -------------------------------------------------------------------


def version_key(version: str) -> tuple[Any, ...]:
    """Order releases: `2026.11.1` > `2026.11.1-rc.2` > `2026.11.1-rc.1` > `2026.10.3`."""
    main, _, pre = str(version).lstrip("v").partition("-")
    numbers = tuple(int(part) if part.isdigit() else 0 for part in main.split("."))
    if not pre:
        return (numbers, 1, ())
    return (numbers, 0, tuple(int(p) if p.isdigit() else 0 for p in re.split(r"[.-]", pre)))


# -- the GitHub App -----------------------------------------------------------------


@dataclass(frozen=True)
class GithubApp:
    """The App's definition as `GET /app` answers it."""

    slug: str
    owner: str
    owner_is_org: bool
    permissions: dict[str, str]


@dataclass(frozen=True)
class AppInstallation:
    """The installation the deployment uses, as `GET /app/installations/{id}` answers it."""

    id: int
    account: str
    account_is_org: bool
    permissions: dict[str, str]


def missing_permissions(have: Mapping[str, str], wanted: Mapping[str, str]) -> dict[str, str]:
    """The permissions in `wanted` that `have` does not hold at that level or a stronger one."""
    return {name: level for name, level in sorted(wanted.items())
            if _LEVELS.get(str(have.get(name)), 0) < _LEVELS.get(str(level), 1)}


def app_permissions_url(app: GithubApp) -> str:
    """The App definition's permissions page: under the organisation that owns it, or the account's settings."""
    if app.owner_is_org:
        return f"https://github.com/organizations/{app.owner}/settings/apps/{app.slug}/permissions"
    return f"https://github.com/settings/apps/{app.slug}/permissions"


def installation_url(installation: AppInstallation) -> str:
    """The installation's page, where its owner reviews and accepts a permission request."""
    if installation.account_is_org:
        return f"https://github.com/organizations/{installation.account}/settings/installations/{installation.id}"
    return f"https://github.com/settings/installations/{installation.id}"


def _open_page(url: str, *, why: str, say: Callable[[str], None] = print) -> None:
    from .steps import open_page

    open_page(url, why=why, say=say)


# -- the world --------------------------------------------------------------------


class UpgradeWorld(Protocol):
    """Everything the upgrade does outside this module, each a fake in tests."""

    def fetch(self, version: str, name: str) -> bytes:
        """A file of release `version`, verified against its cosign-verified SHA256SUMS."""

    def plan_root(self, root: str, version: str) -> dict[str, Any]:
        """`terraform show -json` of the root's plan with `version`'s generated inputs."""

    def apply_root(self, root: str, version: str) -> None:
        """The root's latest install pass, with `version`'s generated inputs."""

    def patch_log_metric(self, address: str, after: Mapping[str, Any]) -> None:
        """Add the planned labels to the live log-based metric (lesson 14)."""

    def copy_images(self, version: str, images: Mapping[str, str]) -> None:
        """Verify every image with the pinned key and copy it by digest."""

    def policies(self, version: str) -> str:
        """`version`'s rendered cluster policies (multi-document YAML)."""

    def apply_policies(self, rendered: str) -> None: ...

    def delete_policies(self, documents: Sequence[tuple[str, str]]) -> None: ...

    def app(self) -> GithubApp | None:
        """The GitHub App's definition now (`GET /app`, as the App), or None with no App yet."""

    def installation(self) -> AppInstallation | None:
        """The App's installation for this deployment now, or None when it is not installed yet."""

    def release_app_permissions(self, version: str) -> dict[str, str] | None:
        """The permissions release `version` asks the App for, or None if it names none."""

    def tenants(self) -> list[str]: ...

    def apply_namespace(self, tenant: str) -> None:
        """The tenant's namespace objects and verify keys for the release now running (lesson 31)."""

    def pause_dispatch(self, reason: str) -> None: ...

    def resume_dispatch(self, reason: str) -> None: ...

    def running(self) -> int:
        """Tasks that hold infrastructure (`LEASED` .. `RUNNING`, invariant 1)."""

    def checks(self) -> list[tuple[str, str, str]]:
        """The platform checks: `(name, status, detail)`; only `met` is green."""

    def documents(self) -> mig.Documents: ...

    def apply_bundle_job(self, version: str) -> None:
        """Infra's latest pass with `version`'s inputs, targeted at `BUNDLE_JOB_ADDRESS` alone."""

    def rebuild_bundles(self, base: Mapping[str, str]) -> Mapping[str, Any]:
        """swarm-api's `POST /v1/admin/plugin-bundles/rebuild` on `base`: `started` and `building`."""

    def bundle_status(self, bundle_id: str) -> Mapping[str, Any]:
        """swarm-api's `GET /v1/admin/plugin-bundles/{bundle_id}`: the bundle's view."""


class StateAccess(Protocol):
    def load(self) -> Any: ...

    def update(self, change: Callable[[Any], None]) -> Any: ...


# -- the plan ---------------------------------------------------------------------


@dataclass(frozen=True)
class IamRow:
    root: str
    action: str
    address: str
    role: str
    member: str

    def line(self) -> str:
        who = f" {self.member}" if self.member else ""
        return f"  {self.action:<7} {self.root}: {self.address} ({self.role or 'role'}{who})"


@dataclass
class UpgradePlan:
    previous: str
    target: str
    terraform: dict[str, dict[str, Any]]
    images: dict[str, tuple[str | None, str]]
    migrations: list[str]
    policy_admit: list[tuple[str, str]]
    policy_delete: list[tuple[str, str]]
    policy_tighten: list[tuple[str, str]]
    iam: list[IamRow]
    app_added: dict[str, str]
    replaced_metrics: list[str] = field(default_factory=list)
    #: The App the permissions are added to, when there is one.
    app: GithubApp | None = None
    #: The bundle records to build again on the new base (section 1.4.4).
    bundles: list[str] = field(default_factory=list)
    #: False when the previous release's `images.json` could not be fetched or
    #: verified: `images` then lists every image of the target, and `show`
    #: says the previous digests are unknown rather than calling each new.
    previous_images_read: bool = True


def _actions(change: Mapping[str, Any]) -> list[str]:
    return list((change.get("change") or {}).get("actions") or ())


def _action_word(actions: Sequence[str]) -> str | None:
    if not actions or actions in (["no-op"], ["read"]):
        return None
    if "create" in actions and "delete" in actions:
        return "replace"
    return actions[0]


def iam_rows(root: str, plan: Mapping[str, Any]) -> list[IamRow]:
    """Every IAM grant, binding, policy or custom role the plan creates, changes or deletes."""
    rows = []
    for change in plan.get("resource_changes") or ():
        rtype = str(change.get("type", ""))
        if not (_IAM_TYPE.match(rtype) or _CUSTOM_ROLE.match(rtype)):
            continue
        word = _action_word(_actions(change))
        if word is None:
            continue
        body = (change.get("change") or {}).get("after") or (change.get("change") or {}).get("before") or {}
        member = body.get("member") or ", ".join(body.get("members") or ())
        rows.append(IamRow(root, word, str(change.get("address")), str(body.get("role") or body.get("role_id")
                                                                          or ""), str(member or "")))
    return rows


def replaced_metrics(plan: Mapping[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [(str(c.get("address")), dict((c.get("change") or {}).get("after") or {}))
            for c in plan.get("resource_changes") or ()
            if str(c.get("type")) == _LOG_METRIC and _action_word(_actions(c)) == "replace"]


def _documents(rendered: str) -> dict[tuple[str, str], Any]:
    found = {}
    for doc in yaml.safe_load_all(rendered or ""):
        if isinstance(doc, dict):
            found[(str(doc.get("kind")), str((doc.get("metadata") or {}).get("name")))] = doc
    return found


def policy_diff(previous: str, target: str) -> tuple[list[tuple[str, str]], list[tuple[str, str]],
                                                      list[tuple[str, str]]]:
    """(changed: admit slot, removed: deleted in the admit slot, added: tighten slot)."""
    old, new = _documents(previous), _documents(target)
    changed = sorted(k for k in new if k in old and new[k] != old[k])
    removed = sorted(k for k in old if k not in new)
    added = sorted(k for k in new if k not in old)
    return changed, removed, added


def _subset(rendered: str, wanted: Sequence[tuple[str, str]]) -> str:
    docs = _documents(rendered)
    return yaml.safe_dump_all([docs[k] for k in wanted], sort_keys=False)


def retained_bundles(documents: mig.Documents) -> list[str]:
    """The paths of the bundle records retention keeps, sorted: each needs a
    build on a new base before infra moves `WORKER_IMAGE_REFS` to it."""
    return sorted(path for path, data, _ in documents.list(BUNDLES_COLLECTION)
                  if isinstance(data, Mapping) and data.get("state") in RETAINED_BUNDLE_STATES)


def carries_bundle_manifests(images: Mapping[str, str]) -> bool:
    """Whether a release's `images.json` ships the bundler image, and with it
    the `.swarm-bundle.json` manifests the built-ins switch needs live
    (managed-plugins.md section 1.4.7): the one check both an upgrade and
    `swarm upgrade --builtins-managed on` refuse on."""
    return BUNDLER_IMAGE in images


def bundle_refusal(bundles: Sequence[str], target: str) -> str:
    """Kept bundles with the built-ins switch off: no bundle job exists to build them."""
    return (f"{len(bundles)} plugin bundle(s) must be built again on {target}'s images before infra switches to them "
            "(managed-plugins.md section 1.4.4), and the built-ins switch is off, so this deployment has no bundle "
            "job to build them; nothing was applied, and the running release keeps its bundles")


def bundle_base(project: str, region: str, images: Mapping[str, str]) -> dict[str, str]:
    """The new base a kept bundle is built on: each runner image of the
    release, this deployment's copy, by digest (`tfvars.image_refs`)."""
    missing = [name for name in BUNDLE_RUNNER_IMAGES if name not in images]
    if missing:
        raise UpgradeRefused(f"{BUNDLE_BUILD_FAILED}: the release's images.json has no {', '.join(missing)}, so no "
                             "bundle can be built on it; nothing past the image copy was applied")
    return tfvars.image_refs(project, region, {name: images[name] for name in BUNDLE_RUNNER_IMAGES})


def bundles_to_wait_for(answer: Mapping[str, Any], base: Mapping[str, str]) -> list[str]:
    """The builds on `base` the rebuild route reports, in its order: the ones
    it started, then any already building there (a run that stopped in this
    step started them)."""
    found: list[str] = []
    for bundle_id in answer.get("started") or ():
        if isinstance(bundle_id, str) and bundle_id not in found:
            found.append(bundle_id)
    for view in answer.get("building") or ():
        bundle_id = view.get("bundle_id") if isinstance(view, Mapping) else None
        if isinstance(bundle_id, str) and bundle_id not in found and view.get("base") == dict(base):
            found.append(bundle_id)
    return found


def bundle_failed(bundle_id: str, view: Mapping[str, Any]) -> str:
    refusal = view.get("refusal") if isinstance(view.get("refusal"), Mapping) else {}
    code = refusal.get("code") or view.get("state") or "unknown"
    return (f"{BUNDLE_BUILD_FAILED}: plugin bundle {bundle_id} did not build on the new release's images ({code}); "
            "infra was not applied, so the running release keeps its images and its bundles. See the bundle on the "
            "console's Admin > Plugins page, then run swarm upgrade again")


def parse_images_json(data: bytes) -> dict[str, str]:
    from .steps.images import parse_images

    return parse_images(data)


# -- the upgrade ------------------------------------------------------------------


@dataclass
class Upgrade:
    project: str
    world: UpgradeWorld
    store: StateAccess
    events: Events
    clock: Clock
    confirm: Callable[[str], str]
    out: Callable[[str], None] = print
    migrations: Sequence[mig.Migration] = field(default_factory=mig.discover)
    #: The plan waits for the typed project id even with no IAM change: the
    #: person did not name the release (`swarm upgrade` with no `--to`).
    confirm_plan: bool = False
    #: Prints `why` and the URL and opens it in the browser (`steps.open_page`).
    open_page: Callable[..., None] = _open_page
    #: Called on every poll of a wait: the verb renews its lease here.
    heartbeat: Callable[[], None] | None = None

    # -- state ----------------------------------------------------------------

    def _progress(self) -> dict[str, Any]:
        return dict(self.store.load().outputs.get(UPGRADE_KEY) or {})

    def _save_progress(self, **fields: Any) -> None:
        def change(state: Any) -> None:
            progress = dict(state.outputs.get(UPGRADE_KEY) or {})
            progress.update(fields)
            state.outputs[UPGRADE_KEY] = progress

        self.store.update(change)

    def running_release(self) -> str:
        state = self.store.load()
        progress = dict(state.outputs.get(UPGRADE_KEY) or {})
        if progress.get("to") and progress.get("to") != progress.get("finished"):
            return str(progress.get("from") or state.release or "")
        return str(state.release or "")

    # -- plan -----------------------------------------------------------------

    def plan(self, target: str, previous: str) -> UpgradePlan:
        images_new = parse_images_json(self.world.fetch(target, "images.json"))
        previous_read = True
        try:
            images_old = parse_images_json(self.world.fetch(previous, "images.json"))
        except Exception:  # noqa: BLE001 -- the previous release's files are informative only here
            # The plan goes on without them, and says so: `previous_images_read`
            # keeps a failed read from being shown as "every image is new".
            images_old = {}
            previous_read = False
        images = {name: (images_old.get(name), digest) for name, digest in sorted(images_new.items())
                  if images_old.get(name) != digest}
        if tfvars.builtins_managed(self.store.load()) == "on" and not carries_bundle_manifests(images_new):
            raise UpgradeRefused(
                f"{target} carries no plugin bundle manifests (its images have no {BUNDLER_IMAGE}) and the built-ins "
                "switch is on: workers of that release could not run a step that names gstack or security-audit. "
                "Turn builtins_managed off first (managed-plugins.md section 1.4.7); nothing was applied")
        bundles = retained_bundles(self.world.documents())
        if bundles and tfvars.builtins_managed(self.store.load()) != "on":
            raise UpgradeRefused(bundle_refusal(bundles, target))
        terraform = {root: self.world.plan_root(root, target) for root in ("bootstrap", "infra")}
        iam: list[IamRow] = []
        for root, found in terraform.items():
            wrong = planguard.refusal(found, self.project, f"{root}'s plan")
            if wrong:
                raise UpgradeRefused(wrong)
            review = review_plan(found)
            if review.iam_destroy_first:
                raise UpgradeRefused(
                    f"{root} would replace {', '.join(review.iam_destroy_first)} destroy-first; an IAM grant is "
                    "created before the old one is destroyed (lesson 10). Nothing was applied")
            if review.problems:
                raise UpgradeRefused(f"{root}'s plan cannot be applied: " + "; ".join(review.problems))
            iam.extend(iam_rows(root, found))
        changed, removed, added = policy_diff(self.world.policies(previous), self.world.policies(target))
        done = mig.applied(self.store.load().outputs)
        pending = [f"{mig.key(m.number)} {m.name} ({m.phase})" for m in self.migrations
                   if mig.key(m.number) not in done]
        wanted = self.world.release_app_permissions(target) or {}
        app = self.world.app() if wanted else None
        added_perms = missing_permissions(app.permissions, wanted) if app is not None else {}
        return UpgradePlan(previous=previous, target=target, terraform=terraform, images=images,
                           migrations=pending, policy_admit=changed, policy_delete=removed, policy_tighten=added,
                           iam=iam, app_added=added_perms,
                           replaced_metrics=[a for a, _ in replaced_metrics(terraform["infra"])], app=app,
                           bundles=bundles, previous_images_read=previous_read)

    def show(self, plan: UpgradePlan) -> None:
        say = self.out
        say(f"swarm upgrade: {plan.previous} -> {plan.target} in {self.project}")
        for root, found in plan.terraform.items():
            counts: dict[str, int] = {}
            for change in found.get("resource_changes") or ():
                word = _action_word(_actions(change))
                if word:
                    counts[word] = counts.get(word, 0) + 1
            summary = ", ".join(f"{n} to {w}" for w, n in sorted(counts.items())) or "no changes"
            say(f"  terraform {root}: {summary}")
        if plan.previous_images_read:
            say(f"  images: {len(plan.images)} change digest")
        else:
            say(f"  images: {len(plan.images)} listed; {plan.previous}'s images.json could not be read, so its "
                "digests are unknown and every image of the target is listed")
        for name, (old, new) in plan.images.items():
            was = old or ("(new)" if plan.previous_images_read else "(unknown)")
            say(f"    {name}: {was} -> {new}")
        say(f"  bundles to rebuild: {len(plan.bundles)}")
        say("  firestore migrations: " + (", ".join(plan.migrations) if plan.migrations else "none to run"))
        say(f"  cluster policies: {len(plan.policy_admit)} changed and {len(plan.policy_delete)} removed before "
            f"the new code, {len(plan.policy_tighten)} added after it")
        for address in plan.replaced_metrics:
            say(f"  {address}: a new label would replace it; the label is added to the live metric first (lesson 14)")
        if plan.app_added and plan.app is not None:
            say("  GitHub App permissions this release adds: "
                + ", ".join(f"{k}: {v}" for k, v in plan.app_added.items()))
            say("    Before anything is applied, the upgrade opens the App's permissions page for its owner to add "
                "them, then the installation's page to accept them, and waits for each (lesson 44): "
                f"{app_permissions_url(plan.app)}")
        if plan.iam:
            say(f"  IAM changes ({len(plan.iam)}):")
            for row in plan.iam:
                say(row.line())

    def gate(self, plan: UpgradePlan) -> None:
        if not plan.iam:
            if self.confirm_plan:
                prompt = (f"Upgrade {self.project} from {plan.previous} to {plan.target} as planned above? Type the "
                          f"project id ({self.project}) to approve, anything else refuses: ")
                if self.confirm(prompt).strip() != self.project:
                    raise UpgradeRefused(f"the upgrade to {plan.target} was not approved; nothing was applied and "
                                         f"{plan.previous} keeps running")
            return
        prompt = (f"These {len(plan.iam)} IAM changes block the upgrade to {plan.target}: nothing is applied, and "
                  f"the platform keeps running {plan.previous}, until they are approved. Type the project id "
                  f"({self.project}) to approve, anything else refuses: ")
        if self.confirm(prompt).strip() != self.project:
            raise UpgradeRefused(f"the IAM changes were not approved; nothing was applied and {plan.previous} "
                                 "keeps running")

    # -- apply ----------------------------------------------------------------

    def _record_migration(self, target: str) -> Callable[[mig.Migration, mig.Outcome], None]:
        def record(migration: mig.Migration, outcome: mig.Outcome) -> None:
            at = self.clock.now()
            self.store.update(lambda s: mig.record_into(s.outputs, migration, outcome, at=at, release=target))

        return record

    def _migrate(self, phase: str, target: str) -> None:
        mig.run_phase(self.world.documents(), self.migrations, phase, outputs=self.store.load().outputs,
                      record=self._record_migration(target), say=self.out)

    def _drain(self) -> None:
        self.world.pause_dispatch("swarm upgrade: draining before the new release rolls out")

        def check() -> str:
            return "met" if self.world.running() == 0 else "waiting"

        wait_until("upgrade.drain", DRAIN_WAIT, check, clock=self.clock, events=self.events,
                   on_poll=self.heartbeat, resume="swarm upgrade")

    def _app_permissions(self, target: str) -> None:
        """Release `target`'s App permissions in the definition, then accepted
        on the installation; each page opened and polled until GitHub shows it."""
        wanted = self.world.release_app_permissions(target) or {}
        app = self.world.app() if wanted else None
        if app is None:
            # No App yet: Admin › Setup creates it from this release's manifest.
            return
        lacking = missing_permissions(app.permissions, wanted)
        if lacking:
            self.open_page(app_permissions_url(app), say=self.out, why=(
                f"Release {target} needs these GitHub App permissions: "
                + ", ".join(f"{k}: {v}" for k, v in lacking.items())
                + f". On the App's permissions page, as its owner ({app.owner}), set them and save; the upgrade "
                "goes on when GitHub shows them on the App:"))

            def defined() -> str:
                now = self.world.app()
                return "met" if now is not None and not missing_permissions(now.permissions, wanted) else "waiting"

            wait_until("upgrade.app-definition", APP_DEFINITION_WAIT, defined, clock=self.clock,
                       events=self.events, on_poll=self.heartbeat, resume="swarm upgrade")
        installation = self.world.installation()
        if installation is None:
            # Not installed yet: an installation made now is granted the definition's permissions.
            return
        unaccepted = missing_permissions(installation.permissions, wanted)
        if not unaccepted:
            return
        self.open_page(installation_url(installation), say=self.out, why=(
            "GitHub asks the installation's owner "
            f"({installation.account}) to accept the App's new permissions ("
            + ", ".join(f"{k}: {v}" for k, v in unaccepted.items())
            + "): on the installation's page, review the request and accept it. The upgrade goes on when GitHub "
            "shows them accepted:"))

        def accepted() -> str:
            now = self.world.installation()
            return "met" if now is not None and not missing_permissions(now.permissions, wanted) else "waiting"

        wait_until("upgrade.app-installation", APP_INSTALLATION_WAIT, accepted, clock=self.clock,
                   events=self.events, on_poll=self.heartbeat, resume="swarm upgrade")

    def _infra(self, target: str) -> None:
        found = self.world.plan_root("infra", target)
        wrong = planguard.refusal(found, self.project, "infra's plan")
        if wrong:
            raise UpgradeRefused(wrong)
        metrics = replaced_metrics(found)
        if metrics:
            for address, after in metrics:
                self.world.patch_log_metric(address, after)
                self.out(f"  {address}: label added to the live metric first (lesson 14)")
            still = replaced_metrics(self.world.plan_root("infra", target))
            if still:
                raise UpgradeFailed(f"infra would still replace {', '.join(a for a, _ in still)} after the live "
                                    "label change; GCP refuses to delete a metric an alert uses")
        self.world.apply_root("infra", target)

    def _rebuild_bundles(self, target: str) -> None:
        """Section 1.4.4: the job alone on the new bundler image, then one
        build per kept key on the new base, each started by its own call to
        the rebuild route and waited for before the next."""
        # Read again: a platform admin may have applied an update since the plan.
        bundles = retained_bundles(self.world.documents())
        if not bundles:
            return
        if tfvars.builtins_managed(self.store.load()) != "on":
            raise UpgradeRefused(bundle_refusal(bundles, target))
        base = bundle_base(self.project, str(self.store.load().region or ""),
                           parse_images_json(self.world.fetch(target, "images.json")))
        self.world.apply_bundle_job(target)
        # The route starts at most one build per call (the owner's pick on
        # archived pull request 3873's question 1), so it is asked again after each build ends
        # ready, until it reports nothing new to wait for. Each ready build
        # takes its key off the route's list and a failed one refuses, so the
        # calls end; a build reported again is not waited for twice.
        waited: set[str] = set()
        while True:
            fresh = [b for b in bundles_to_wait_for(self.world.rebuild_bundles(base), base) if b not in waited]
            if not fresh:
                return
            for bundle_id in fresh:
                waited.add(bundle_id)
                self._wait_for_bundle(target, bundle_id)

    def _wait_for_bundle(self, target: str, bundle_id: str) -> None:
        self.out(f"  plugin bundle {bundle_id}: building on {target}'s images")

        def built() -> str:
            view = self.world.bundle_status(bundle_id)
            state = view.get("state")
            if state == "ready":
                return "met"
            if state == "building":
                return "waiting"
            raise UpgradeRefused(bundle_failed(bundle_id, view))

        wait_until(f"upgrade.{REBUILD_BUNDLES}", BUNDLE_WAIT, built, clock=self.clock, events=self.events,
                   on_poll=self.heartbeat, resume="swarm upgrade")

    def _verify(self) -> None:
        results = self.world.checks()
        bad = [f"{name}: {status} ({detail})" for name, status, detail in results if status != "met"]
        if not results or bad:
            raise UpgradeFailed("the platform checks are not green: " + ("; ".join(bad) or "none ran"))

    def _step(self, name: str, plan: UpgradePlan) -> None:
        target = plan.target
        if name == APP_PERMISSIONS:
            self._app_permissions(target)
        elif name == DRAIN:
            self._drain()
        elif name == COPY_IMAGES:
            self.world.copy_images(target, parse_images_json(self.world.fetch(target, "images.json")))
        elif name == REBUILD_BUNDLES:
            self._rebuild_bundles(target)
        elif name == MIGRATIONS_ADDITIVE:
            self._migrate(mig.ADDITIVE, target)
        elif name == BOOTSTRAP:
            self.world.apply_root("bootstrap", target)
        elif name == POLICIES_ADMIT:
            rendered = self.world.policies(target)
            if plan.policy_delete:
                self.world.delete_policies(plan.policy_delete)
            if plan.policy_admit:
                self.world.apply_policies(_subset(rendered, plan.policy_admit))
        elif name == INFRA:
            self._infra(target)
        elif name == POLICIES_TIGHTEN:
            self.world.apply_policies(self.world.policies(target))
        elif name == MIGRATIONS_NEW_CODE:
            self._migrate(mig.NEEDS_NEW_CODE, target)
        elif name == NAMESPACES:
            for tenant in self.world.tenants():
                self.world.apply_namespace(tenant)
        elif name == VERIFY:
            self._verify()
        elif name == MIGRATIONS_CLEANUP:
            self._migrate(mig.REMOVES_DATA, target)
        elif name == RESUME:
            self.world.resume_dispatch(f"swarm upgrade: {target} is verified")
        else:
            raise ValueError(f"no upgrade step {name!r}")

    def _rollback(self, plan: UpgradePlan, step: str, why: str) -> None:
        self.out(f"swarm upgrade: {step} failed ({why}); rolling back to {plan.previous}")
        self.world.copy_images(plan.previous, parse_images_json(self.world.fetch(plan.previous, "images.json")))
        self.world.apply_root("infra", plan.previous)
        progress = self._progress()
        # Dispatch resumes below, so the next run drains again, as after _stopped.
        done = [s for s in progress.get("done") or () if ORDER.index(s) < ORDER.index(INFRA) and s != DRAIN]

        def change(state: Any) -> None:
            state.release = plan.previous
            current = dict(state.outputs.get(UPGRADE_KEY) or {})
            current.update(done=done, failed=step, rolled_back_to=plan.previous)
            state.outputs[UPGRADE_KEY] = current

        self.store.update(change)
        self.world.resume_dispatch(f"swarm upgrade: rolled back to {plan.previous}")

    def _stopped(self, step: str, done: list[str]) -> None:
        """A stop that is not rolled back: dispatch resumes on what runs now, and
        the next run drains again before it goes on at `step`."""
        self._save_progress(failed=step, done=[s for s in done if s != DRAIN])
        if DRAIN in done or step == DRAIN:
            self.world.resume_dispatch(f"swarm upgrade stopped at {step}")

    def run(self, target: str, *, allow_downgrade: bool = False) -> ExitCode:
        previous = self.running_release()
        if not previous:
            raise UpgradeRefused("the install state records no running release: run swarm install first")
        progress = self._progress()
        resuming = progress.get("to") == target and progress.get("finished") != target
        if not resuming and target == previous:
            self.out(f"swarm upgrade: {self.project} already runs {target}; nothing to do")
            return ExitCode.OK
        if version_key(target) < version_key(previous) and not allow_downgrade:
            raise UpgradeRefused(f"{target} is older than the running {previous}; a downgrade needs "
                                 "--allow-downgrade")
        plan = self.plan(target, previous)
        self.show(plan)
        self.gate(plan)
        if not resuming:
            def start(state: Any) -> None:
                state.outputs[UPGRADE_KEY] = {"from": previous, "to": target, "done": [], "failed": None,
                                              "started_at": self.clock.now()}
                state.release = target

            self.store.update(start)
        else:
            self.store.update(lambda s: setattr(s, "release", target))
            self.out(f"swarm upgrade: resuming the upgrade to {target} at "
                     f"{progress.get('failed') or 'the next step'}")
        done = list(self._progress().get("done") or ())
        for name in ORDER:
            if name in done:
                continue
            self.events.emit("step_apply", step=f"upgrade.{name}", message=f"upgrade to {target}")
            try:
                self._step(name, plan)
            except (WaitGaveUp, UpgradeRefused, KeyboardInterrupt):
                self._stopped(name, done)
                raise
            except Exception as exc:  # every failure is recorded, then reported
                why = str(exc)[:500]
                if name in ROLLED_BACK:
                    self._rollback(plan, name, why)
                    raise UpgradeFailed(f"{name} failed and the deployment was rolled back to {previous}: {why}. "
                                        f"Run swarm upgrade --to {target} again once it is fixed") from exc
                self._stopped(name, done)
                raise UpgradeFailed(f"{name} failed: {why}. Run swarm upgrade --to {target} again to resume "
                                    "there") from exc
            done.append(name)
            self._save_progress(done=list(done), failed=None)
            self.events.emit("step_done", step=f"upgrade.{name}", state="met")
        self._save_progress(finished=target, finished_at=self.clock.now())
        self.out(f"swarm upgrade: {self.project} runs {target}")
        return ExitCode.OK


__all__ = [
    "APP_DEFINITION_WAIT", "APP_INSTALLATION_WAIT", "AppInstallation", "BUNDLE_BUILD_FAILED", "BUNDLE_JOB_ADDRESS",
    "BUNDLE_RUNNER_IMAGES", "BUNDLE_WAIT", "BUNDLER_IMAGE", "DRAIN_WAIT", "GithubApp", "IamRow", "ORDER",
    "ROLLED_BACK", "Upgrade", "UpgradeFailed", "UpgradePlan", "UpgradeRefused", "UpgradeWorld",
    "app_permissions_url", "bundle_base", "bundle_failed", "bundle_refusal", "bundles_to_wait_for", "carries_bundle_manifests", "iam_rows", "installation_url",
    "missing_permissions", "policy_diff", "replaced_metrics", "retained_bundles", "version_key",
]
