# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only restore preview for positively observed synthetic resources.

Incomplete collection observations never establish resource absence. These
previews are not write authorization, and no DAV mutation is implemented.
"""
from dataclasses import dataclass
from .dav_observation import Observation, _NAME
from .observation_history import _validate, verify_observation_receipt


@dataclass(frozen=True)
class ObservedRestorePreview:
    account: str
    collection: str
    resource: str
    receipt_id: str
    observed_generation: str
    expected_current: str
    current_size: int
    target_revision: str
    target_size: int
    status: str


def preview_observed_restore(journal, current: Observation, *, account, collection,
                             resource, receipt_id):
    """Bind an existing resource to a verified historical capture receipt.

    Deliberately reject unobserved resources rather than infer deletion.
    The trusted caller supplies the current observation. No payload bytes
    are returned and the journal is not changed.
    """
    if type(resource) is not str or not _NAME.fullmatch(resource):
        raise ValueError("invalid fixture resource")
    _validate(journal, current, account, collection)
    current_revision = next((r for r in current.revisions
                             if r.resource == resource), None)
    if current_revision is None:
        raise ValueError("current resource not positively observed")
    receipt = verify_observation_receipt(
        journal, account=account, collection=collection, receipt_id=receipt_id)
    target = next((r for r in receipt["resources"]
                   if r["resource"] == resource), None)
    if target is None:
        raise ValueError("resource not in historical receipt")
    return ObservedRestorePreview(
        account, collection, resource, receipt_id, current.generation,
        current_revision.revision, len(current_revision.payload),
        target["revision"], target["size"],
        "already_current" if current_revision.revision == target["revision"]
        else "preview_only")


def revalidate_observed_restore(journal, preview, current: Observation):
    """Recheck the exact preview against a newly captured observation.

    This is not an atomic remote check or a lease. A future executor needs
    fresh authenticated authorization, preservation of the current version,
    and a conditional DAV operation with verified readback.
    """
    if type(preview) is not ObservedRestorePreview:
        raise ValueError("invalid fixture preview")
    rebuilt = preview_observed_restore(
        journal, current, account=preview.account, collection=preview.collection,
        resource=preview.resource, receipt_id=preview.receipt_id)
    if rebuilt != preview:
        raise ValueError("stale or invalid fixture preview")
    return rebuilt
