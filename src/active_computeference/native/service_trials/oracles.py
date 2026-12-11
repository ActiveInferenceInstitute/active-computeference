"""Independent finite application/identity predicates, without network execution."""

from __future__ import annotations


def authorization(subject: str, action: str, nonce: str, consumed: set[str]) -> tuple[int, bool]:
    """The declared one-use test authorization policy, separate from TLS."""
    if subject != "writer" or action != "increment":
        return 403, False
    if nonce in consumed:
        return 409, False
    return 200, True


def history_reference(operations: list[dict]) -> dict:
    """Sequential request contract; the concurrent history checker is separate."""
    ledger, state, results = {}, 0, []
    for operation in operations:
        key, amount = operation["key"], operation["amount"]
        if (
            not isinstance(key, str)
            or not 1 <= len(key) <= 64
            or type(amount) is not int
            or not -1000 <= amount <= 1000
        ):
            raise ValueError("bounded declared idempotent operation required")
        if key in ledger and ledger[key][0] != amount:
            status, result = 409, None
        elif key in ledger:
            status, result = 200, ledger[key][1]
        else:
            state += amount
            ledger[key] = (amount, state)
            status, result = 200, state
        results.append({"status": status, "result": result})
    return {"state": state, "results": results, "commits": len(ledger)}


def tls_verification_class(error: dict | None) -> str:
    if error is None:
        return "accepted"
    code = error.get("verify_code")
    if code == 10:
        return "expired"
    if code == 62:
        return "hostname"
    if code in (18, 19, 20, 21):
        return "untrusted"
    return "unclassified"
