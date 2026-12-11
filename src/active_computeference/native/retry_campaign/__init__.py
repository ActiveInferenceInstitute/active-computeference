"""Bounded native retry composition, with observations and references separate."""


def run_composition(*, group="fit", output_dir=None, cohort_intent_id=None):
    from active_computeference.lab import is_guest

    from .collector import collect, protocol

    plan = protocol(group)
    if group == "heldout" and cohort_intent_id is None:
        raise ValueError("reserved final retry composition heldout requires original cohort admission")
    admission = None
    if is_guest():
        # Fail closed with a typed result before the collector creates any run directory.
        from active_computeference.native.composition_admission import (
            BootIdentityUnavailable,
            admit_original_intent,
            boot_identity_failure,
            read_boot_id,
        )
        from active_computeference.paths import state_root
        from active_computeference.provenance import source_identity
        from active_computeference.store import Store

        try:
            boot = read_boot_id()
        except BootIdentityUnavailable as error:
            return boot_identity_failure(error, campaign="retry", group=group)
        if cohort_intent_id is not None:
            admission = admit_original_intent(
                Store(state_root()),
                cohort_intent_id,
                campaign="retry",
                group=group,
                protocol=plan,
                source_sha256=source_identity()["sha256"],
                boot_id=boot,
            )
    result = collect(group=group, output_dir=output_dir, cohort_admitted=admission is not None)
    return result if admission is None else {**result, "cohort_admission": admission}
